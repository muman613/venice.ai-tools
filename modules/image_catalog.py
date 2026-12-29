"""Generate, save, and read directory catalogs of local image descriptions."""

from contextlib import closing
import ctypes
from dataclasses import dataclass, replace
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

from modules.image_edit import IMAGE_FORMATS, MAX_IMAGE_BYTES
from modules.image_to_text import (
    DEFAULT_MAX_TOKENS, DEFAULT_MODEL, DEFAULT_PROMPT, ImageToTextError, describe_image, load_image,
)
from modules.image_to_text_project import PROJECT_FILE, ImageToTextProject
from modules import shared_project as shared


DATABASE_NAME = "image-descriptions.sqlite3"
CATALOG_PROMPT = (
    'Describe the visible contents of this image and suggest a short, descriptive filename. '
    'Return only a JSON object with two string fields: "filename" (a lowercase, '
    'hyphen-separated filename stem without a directory or extension) and "description". '
    f'For the "description" field, use the following instructions: {DEFAULT_PROMPT} '
    'Format the description string as Markdown without raw HTML. '
    'Return only the JSON object without a code fence or additional keys.'
)


@dataclass(frozen=True)
class CatalogSuggestion:
    """A proposed filename and description tied to the bytes submitted to Venice."""

    source: Path
    filename: str
    description: str
    sha256: str
    model: str


@dataclass(frozen=True)
class CatalogRecord:
    """A saved description and metadata for an image in the catalog tree."""

    image_path: str
    original_name: str
    description: str
    model: str
    sha256: str
    updated_at: str

    def image_file(self, directory):
        """Resolve an existing regular image within the catalog tree."""
        return catalog_image_file(directory, self.image_path)


def catalog_image_file(directory, image_path):
    """Validate a catalog-relative image path and reject traversal and symbolic links."""
    relative = Path(image_path)
    if (relative.anchor or ".." in relative.parts or relative.suffix.lower() not in IMAGE_FORMATS
            or "\\" in str(image_path) or "\0" in str(image_path)):
        raise ValueError(f"Invalid image filename in catalog: {image_path}")
    root = Path(directory).absolute()
    path = root / relative
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise ValueError(f"Catalog image or parent is a symbolic link: {image_path}")
    if not path.is_file():
        raise FileNotFoundError(f"Image file is missing: {image_path}")
    return path


def read_production_catalog(file):
    """Project registered images and their latest descriptions into read-only browser records."""
    file = shared.manifest_path(file)
    project = ImageToTextProject.load_production(file)
    sources = {image.number: image for image in project.images}
    resources = shared.available_resources(file)
    descriptions = {}
    for item in sorted(project.descriptions, key=lambda entry: entry.number):
        image = sources[item.image_number]
        key = image.source_id
        if key not in resources:
            key = (project.root / image.path).relative_to(file.parent).as_posix()
        descriptions[key] = (image, item)
    records = []
    for key, resource in resources.items():
        if resource["type"] != "image":
            continue
        if key in descriptions:
            image, item = descriptions[key]
            records.append(CatalogRecord(key, image.original_name, item.result.text, item.model, image.sha256, ""))
        else:
            records.append(CatalogRecord(key, Path(key).name, "", "", "", ""))
    return file, tuple(records)


def read_catalog(database):
    """Read a catalog in read-only mode and return its resolved path and records.

    Accept a database file or a directory containing the default database.
    Records are sorted by relative image path and include links to missing images.
    """
    path = Path(database).expanduser().resolve(strict=True)
    if path.is_dir():
        path = (path / DATABASE_NAME).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Choose an existing image descriptions database.")
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        records = connection.execute("""SELECT image_path, original_name, description, model, sha256, updated_at
            FROM image_descriptions ORDER BY image_path COLLATE NOCASE, image_path""")
        result = []
        for record in records:
            if not all(isinstance(value, str) for value in record):
                raise ValueError("The image catalog contains a record with invalid fields.")
            result.append(CatalogRecord(*record))
    return path, tuple(result)


def _directory(directory):
    root = Path(directory).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Choose an existing image directory.")
    if any((parent / PROJECT_FILE).is_file() for parent in (root, *root.parents)):
        raise ValueError("Choose a directory outside Image to Text projects to protect their archived image links.")
    if any((parent / shared.PROJECT_FILE).is_file() for parent in (root, *root.parents)):
        raise ValueError("Open the production in Image Browser to preserve its image links.")
    return root


def scan_directory(directory):
    """Recursively list supported images by relative path, skipping links and project trees."""
    root = _directory(directory)
    pending = [root]
    images = []
    while pending:
        folder = pending.pop()
        if (folder / PROJECT_FILE).is_file() or (folder / shared.PROJECT_FILE).is_file():
            continue
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False) and Path(entry.name).suffix.lower() in IMAGE_FORMATS:
                    images.append(Path(entry.path))

    def sort_key(path):
        relative = path.relative_to(root).as_posix()
        return relative.casefold(), relative

    return tuple(sorted(images, key=sort_key))


def suggest_image(source, *, model=DEFAULT_MODEL, api_key=None, max_tokens=DEFAULT_MAX_TOKENS,
                  additional_instructions=""):
    """Request a JSON suggestion and append any additional instructions to the catalog prompt."""
    source = Path(source).absolute()
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"Source image is missing or is a symbolic link: {source.name}")
    image = load_image(source)
    prompt = CATALOG_PROMPT
    if additional_instructions := additional_instructions.strip():
        prompt += f"\n\nAdditional instructions (follow the JSON format above):\n{additional_instructions}"
    result = describe_image(image, prompt, model=model, api_key=api_key, max_tokens=max_tokens, markdown=False)
    if result.truncated:
        raise ImageToTextError("Venice reached the token limit. Increase Max tokens and retry.")
    content = result.text.strip()
    # Some models wrap JSON in a Markdown code block despite the instruction.
    fence = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\s*```", content, re.IGNORECASE | re.DOTALL)
    if fence:
        content = fence[1]
    try:
        data = json.loads(content)
        filename, description = data["filename"], data["description"]
        if (not isinstance(filename, str) or not filename.strip()
                or not isinstance(description, str) or not description.strip()):
            raise ValueError("Empty or non-text fields")
    except (ValueError, KeyError, TypeError) as exc:
        raise ImageToTextError("Venice returned an invalid filename or description. Retry the image.") from exc
    # Treat all model output as untrusted text and preserve the original extension.
    if Path(filename).suffix.lower() in IMAGE_FORMATS:
        filename = Path(filename).stem
    stem = re.sub(r"[^a-z0-9]+", "-", filename.lower()).strip("-")[:120].rstrip("-") or "image"
    return CatalogSuggestion(source, stem + source.suffix, description.strip(),
                             hashlib.sha256(image.data).hexdigest(), model)


def unique_suggestion(suggestion, occupied):
    """Return a suggestion with a numbered suffix if its filename is already reserved."""
    used = {name.casefold() for name in occupied if name != suggestion.source.name}
    proposed = Path(suggestion.filename)
    name = proposed.name
    number = 2
    while name.casefold() in used:
        name = f"{proposed.stem}-{number}{proposed.suffix}"
        number += 1
    return replace(suggestion, filename=name)


def _validate_filename(source, filename):
    if (not filename or filename != filename.strip() or not filename.isprintable()
            or filename.startswith(".") or "/" in filename or "\\" in filename
            or len(os.fsencode(filename)) > 255 or Path(filename).suffix != source.suffix
            or not Path(filename).stem):
        raise ValueError(f"Invalid suggested filename for {source.name}. Use a filename ending in {source.suffix}.")


def _verify_source(source, digest):
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"Source image is missing or is a symbolic link: {source.name}")
    # Check the exact bytes again before any filename is changed.
    with source.open("rb") as image:
        contents = image.read(MAX_IMAGE_BYTES + 1)
    if hashlib.sha256(contents).hexdigest() != digest:
        raise ValueError(f"Source image changed since generation: {source.name}. Scan again to refresh the queue.")


def _rename_exclusive(source, target):
    """Move a regular file within its directory without replacing any existing path."""
    if sys.platform.startswith("linux"):
        rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
        if rename is not None:
            rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            # AT_FDCWD resolves absolute paths; RENAME_NOREPLACE makes the move exclusive.
            if rename(-100, os.fsencode(source), -100, os.fsencode(target), 1) == 0:
                return
            error = ctypes.get_errno()
            if error not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
                raise OSError(error, os.strerror(error), target)
    elif os.name == "nt":
        # Windows os.rename already fails when the destination exists.
        os.rename(source, target)
        return
    # On systems without an exclusive rename, a hard link reserves the new name
    # while keeping the image bytes available until the old name is removed.
    os.link(source, target, follow_symlinks=False)
    try:
        source.unlink()
    except BaseException:
        target.unlink()
        raise


def apply_catalog(directory, suggestions):
    """Apply reviewed suggestions and return the database path.

    Store a single record per current path with a directory-relative image
    link. Validate the entire batch first; rollback renamed files and database
    changes on failure. Existing files are never intentionally replaced.
    """
    root = _directory(directory)
    suggestions = tuple(suggestions)
    if not suggestions:
        raise ValueError("Select at least one reviewed suggestion.")
    database = root / DATABASE_NAME
    if database.is_symlink() or (database.exists() and not database.is_file()):
        raise ValueError(f"Cannot use database path: {database}")
    connection = sqlite3.connect(database)
    moved = []
    try:
        # Serialize catalog writers, including other instances of the application.
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""CREATE TABLE IF NOT EXISTS image_descriptions (
            image_path TEXT PRIMARY KEY NOT NULL,
            original_name TEXT NOT NULL,
            description TEXT NOT NULL,
            model TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        occupied = {}
        sources = set()
        destinations = set()
        for suggestion in suggestions:
            source = suggestion.source
            name = suggestion.filename
            if not source.is_relative_to(root) or source in sources:
                raise ValueError(f"Invalid or duplicate source: {source}")
            source_key = source.relative_to(root).as_posix()
            catalog_image_file(root, source_key)
            _validate_filename(source, name)
            if not suggestion.description.strip():
                raise ValueError(f"Enter a description for {source.name}.")
            folder = source.parent
            if folder not in occupied:
                _directory(folder)
                occupied[folder] = {path.name for path in folder.iterdir()}
            destination = (folder, name.casefold())
            if destination in destinations or any(
                    existing != source.name and existing.casefold() == name.casefold() for existing in occupied[folder]):
                raise FileExistsError(f"The suggested filename {name} is already in use. Choose another name.")
            target_key = source.with_name(name).relative_to(root).as_posix()
            prefix = target_key[:-len(name)]
            if name != source.name and connection.execute(
                    "SELECT 1 FROM image_descriptions WHERE image_path = ? COLLATE NOCASE AND image_path != ? "
                    "AND substr(image_path, 1, ?) = ?",
                    (target_key, source_key, len(prefix), prefix)).fetchone():
                raise FileExistsError(f"A catalog record already uses {target_key}. Choose another name.")
            _verify_source(source, suggestion.sha256)
            sources.add(source)
            destinations.add(destination)
        for suggestion in suggestions:
            source = suggestion.source
            target = source.with_name(suggestion.filename)
            target_key = target.relative_to(root).as_posix()
            _verify_source(source, suggestion.sha256)
            if target != source:
                _rename_exclusive(source, target)
                moved.append((source, target))
                _verify_source(target, suggestion.sha256)
            connection.execute("""INSERT INTO image_descriptions
                (image_path, original_name, description, model, sha256)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(image_path) DO UPDATE SET description=excluded.description,
                original_name=excluded.original_name, model=excluded.model, sha256=excluded.sha256,
                updated_at=CURRENT_TIMESTAMP""",
                (target_key, source.name, suggestion.description.strip(), suggestion.model, suggestion.sha256))
            if target != source:
                connection.execute("DELETE FROM image_descriptions WHERE image_path = ?",
                                   (source.relative_to(root).as_posix(),))
        connection.commit()
    except BaseException as exc:
        rollback_errors = []
        for source, target in reversed(moved):
            try:
                _rename_exclusive(target, source)
            except OSError as error:
                rollback_errors.append(f"{target.name}: {error}")
        connection.rollback()
        if rollback_errors:
            raise RuntimeError(f"Catalog update failed: {exc}. Could not restore: {'; '.join(rollback_errors)}") from exc
        raise
    finally:
        connection.close()
    return database
