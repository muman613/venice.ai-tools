"""Portable Image to Text projects, archived originals, and description history."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QLockFile

from modules import shared_project as shared
from modules.colorizer import story_html
from modules.document_queue import project_creation
from modules.document_queue import write_new_file as _write_new_file
from modules.image_to_text import ImageDescription, load_image
from modules.video_project import save_project


PROJECT_FILE = "project.venice-image-to-text-project.json"
PROJECT_TYPE = "venice-image-to-text"
_IMAGE_SUFFIXES = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}


@dataclass(frozen=True)
class ProjectImage:
    """An archived image with its project-relative filename and original identity."""

    number: int
    path: str
    original_name: str
    sha256: str
    source_id: str = ""


@dataclass(frozen=True)
class ProjectDescription:
    """An image description, its available request settings, and optional story export."""

    number: int
    image_number: int
    prompt: str
    model: str
    max_tokens: int | None
    result: ImageDescription
    export_path: str = ""


@dataclass(frozen=True)
class ProjectSettings:
    """The project's editable generation settings for its next description."""

    model: str
    max_tokens: int
    prompt: str
    model_name: str = ""

    def __post_init__(self):
        if (not isinstance(self.model, str) or not self.model.strip()
                or type(self.max_tokens) is not int or self.max_tokens < 1
                or not isinstance(self.prompt, str) or not isinstance(self.model_name, str)):
            raise ValueError("Invalid project generation settings.")


def _source_matches(source, data):
    """Check that the source still contains the exact image sent to Venice."""
    try:
        if source.is_symlink() or not source.is_file():
            return False
        before = source.stat()
        with source.open("rb") as file:
            matches = file.read(len(data) + 1) == data
        after = source.stat()
        return matches and (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_size) == (
            after.st_dev, after.st_ino, after.st_mtime_ns, after.st_size)
    except OSError:
        return False


class ImageToTextProject:
    """Manage a directory of archived images, generated descriptions, and named exports."""

    def __init__(self, root, name, images=(), descriptions=(), settings=None, *, description_dir="html"):
        self.root = Path(root)
        self.name = name
        self.images = tuple(images)
        self.descriptions = tuple(descriptions)
        self.settings = settings
        if description_dir not in ("html", "descriptions"):
            raise ValueError("Invalid description directory.")
        self.description_dir = description_dir
        self.production = None
        self._snapshot = None

    @property
    def file(self):
        """Return the project's JSON manifest."""
        return self.production or self.root / PROJECT_FILE

    def _directory(self, name):
        directory = self.root / name
        if directory.resolve() != directory or (directory.exists() and not directory.is_dir()):
            raise ValueError(f"The project directory cannot be used: {directory}")
        return directory

    def _asset(self, relative, directory):
        path = Path(relative)
        if path.is_absolute() or len(path.parts) != 2 or path.parts[0] != directory or path.name == "..":
            raise ValueError(f"Invalid project {directory} path: {relative}")
        target = self._directory(directory) / path.name
        if target.is_symlink():
            raise ValueError(f"Project assets cannot be symbolic links: {target}")
        return target

    @classmethod
    def create(cls, directory, name=None, *, settings=None):
        """Create a named project or initialize the supplied existing directory."""
        if name is None:
            root = Path(directory).expanduser().resolve(strict=True)
            if not root.is_dir():
                raise ValueError("Choose an existing project directory.")
            directory, name = root.parent, root.name
        with project_creation(directory, name, filename=PROJECT_FILE) as root:
            project = cls(root, root.name, settings=settings)
            _write_new_file(project.file, json.dumps(project._payload(), indent=2).encode("utf-8"))
            return project

    @classmethod
    def load(cls, directory):
        """Read a project directory and validate the manifest's internal references."""
        root = Path(directory).expanduser().resolve(strict=True)
        file = root / PROJECT_FILE
        if not file.exists() and not file.is_symlink() and (root / shared.PROJECT_FILE).exists():
            return cls.load_production(root / shared.PROJECT_FILE)
        if file.is_symlink():
            raise ValueError("The project manifest cannot be a symbolic link.")
        return cls._restore(root, json.loads(file.read_text(encoding="utf-8")))

    @classmethod
    def load_production(cls, file):
        """Open the description history and settings inside a production."""
        file = shared.manifest_path(file)
        manifest = shared.read_manifest(file)
        root = shared.output_directory(file, shared.DESCRIBER).parent
        if Path(manifest["name"]).name != manifest["name"] or manifest["name"] in (".", ".."):
            raise ValueError("Invalid production name.")
        section = manifest["apps"].get(shared.DESCRIBER)
        project = cls._restore(root, section) if section is not None else cls(root, manifest["name"], description_dir="descriptions")
        project.production = file
        project._snapshot = section
        return project

    @classmethod
    def _restore(cls, root, data):
        if (not isinstance(data, dict) or data.get("project_type") != PROJECT_TYPE or data.get("version") != 1
                or not isinstance(data.get("name"), str) or not data["name"]
                or Path(data["name"]).name != data["name"] or data["name"] in (".", "..")):
            raise ValueError("Choose an Image to Text project directory.")
        try:
            images = [ProjectImage(**item) for item in data["images"]]
            descriptions = [ProjectDescription(**{**item, "result": ImageDescription(**item["result"])})
                            for item in data["descriptions"]]
            settings = ProjectSettings(**data["settings"]) if data.get("settings") is not None else None
            if settings is None:
                # Older manifests derive settings from the last generated story.
                generated = [item for item in descriptions if item.max_tokens is not None]
                if generated:
                    latest = max(generated, key=lambda item: item.number)
                    settings = ProjectSettings(latest.model, latest.max_tokens, latest.prompt)
            project = cls(root, data["name"], images, descriptions, settings,
                          description_dir=data.get("description_dir", "descriptions"))
            image_numbers = {image.number for image in images}
            exports = [item.export_path for item in descriptions if item.export_path]
            if (len(image_numbers) != len(images) or len({item.path for item in images}) != len(images)
                    or len({item.number for item in descriptions}) != len(descriptions)
                    or len(set(exports)) != len(exports)):
                raise ValueError("Duplicate project image or description numbers.")
            for image in images:
                if (type(image.number) is not int or image.number < 1 or not isinstance(image.original_name, str)
                        or not isinstance(image.sha256, str) or not isinstance(image.source_id, str)):
                    raise ValueError("Invalid project image number.")
                project.image_path(image)
            for item in descriptions:
                if (type(item.number) is not int or item.number < 1 or item.image_number not in image_numbers
                        or not isinstance(item.prompt, str) or not isinstance(item.model, str)
                        or not isinstance(item.result.text, str) or not isinstance(item.export_path, str)):
                    raise ValueError("Invalid project description reference.")
                if item.export_path:
                    project._asset(item.export_path, project.description_dir)
        except (KeyError, TypeError) as exc:
            raise ValueError("Invalid Image to Text project records.") from exc
        return project

    def _payload(self):
        images = [asdict(image) for image in self.images]
        for image in images:
            if not image["source_id"]:
                del image["source_id"]
        return {"project_type": PROJECT_TYPE, "version": 1, "name": self.name,
                "description_dir": self.description_dir,
                "settings": asdict(self.settings) if self.settings is not None else None,
                "images": images,
                "descriptions": [asdict(item) for item in self.descriptions]}

    @contextmanager
    def _locked(self):
        if self.production:
            with shared.manifest_lock(self.file):
                current = self.load_production(self.file)
                if current._snapshot != self._snapshot:
                    raise OSError("Image to Text changed in another window. Reopen the project before saving.")
                yield current
                self.images, self.descriptions, self.settings = current.images, current.descriptions, current.settings
                self._snapshot = current._snapshot
            return
        lock = QLockFile(str(self.root / ".image-to-text.lock"))
        if not lock.tryLock(3000):
            raise RuntimeError("Another window is updating this project. Try again.")
        try:
            current = self.load(self.root)
            yield current
            self.images, self.descriptions, self.settings = current.images, current.descriptions, current.settings
        finally:
            lock.unlock()

    def _commit(self):
        if not self.production:
            save_project(self.file, self._payload())
            return
        data = shared.read_manifest(self.file)
        section = shared.update_section(data, shared.DESCRIBER, self._snapshot, self._payload())
        sources = {}
        for image in self.images:
            source = image.source_id
            if source not in data["resources"]:
                archived = self.image_path(image)
                shared.register_output(data, self.file, shared.DESCRIBER, archived)
                source = archived.relative_to(self.file.parent).as_posix()
            sources[image.number] = source
        for item in self.descriptions:
            if item.export_path and item.export_path.endswith(".html"):
                shared.register_output(data, self.file, shared.DESCRIBER,
                                       self.root / item.export_path, sources[item.image_number])
        shared.save_manifest(self.file, data)
        self._snapshot = section

    def save(self, settings=None, *, render_story=story_html):
        """Atomically save settings and restore any missing HTML stories."""
        with self._locked() as current:
            if settings is not None:
                current.settings = settings
            current._save_missing_exports(force=True, render_story=render_story)

    def restore_missing_descriptions(self, *, render_story=story_html):
        """Write missing story files from saved history and return the number restored."""
        if not any(self._needs_export(item) for item in self.descriptions):
            return 0
        with self._locked() as current:
            return current._save_missing_exports(render_story=render_story)

    def save_as(self, directory, name, *, settings=None, render_story=story_html):
        """Create an independently named project copy, retaining all recorded images and stories."""
        if name is None:
            raise ValueError("Enter a name for the project copy.")
        with self._locked() as current, project_creation(directory, name, filename=PROJECT_FILE) as root:
            project_name = root.name
            duplicate = ImageToTextProject(root, project_name, settings=settings or current.settings)
            created_files = []
            try:
                for image in current.images:
                    source = current.image_path(image)
                    prefix = f"{current.name}-{image.number:03d}"
                    revision = source.stem[len(prefix):] if source.stem.startswith(prefix) else ""
                    if not (revision.startswith("-r") and revision[2:].isdigit()):
                        revision = "-r01"
                    target = root / "images" / f"{project_name}-{image.number:03d}{revision}{source.suffix}"
                    _write_new_file(target, source.read_bytes())
                    created_files.append(target)
                    duplicate.images += (replace(image, path=target.relative_to(root).as_posix(), source_id=""),)
                for description in current.descriptions:
                    number = description.number
                    data = None
                    if description.export_path:
                        source = current._asset(description.export_path, current.description_dir)
                        number_text = source.stem.removeprefix(f"{current.name}-")
                        number = int(number_text) if number_text.isdecimal() and int(number_text) > 0 else description.number
                        if source.suffix.lower() == ".html" and source.is_file():
                            data = source.read_bytes()
                    if data is None:
                        data = render_story(description.result.text).encode("utf-8")
                    _, target = duplicate._next_file(duplicate.description_dir, number, ".html")
                    _write_new_file(target, data)
                    created_files.append(target)
                    duplicate.descriptions += (replace(description, export_path=target.relative_to(root).as_posix()),)
                # Publish the manifest only after the referenced files have been copied.
                _write_new_file(duplicate.file, json.dumps(duplicate._payload(), indent=2).encode("utf-8"))
            except BaseException:
                for path in reversed(created_files):
                    path.unlink(missing_ok=True)
                raise
            return duplicate

    def image_path(self, image):
        """Resolve an archived image without allowing paths outside the project."""
        return self._asset(image.path, "images")

    def story_name(self, description):
        """Return the numbered project story name, including any allocated export name."""
        return Path(description.export_path).stem if description.export_path else f"{self.name}-{description.number:03d}"

    def _next_file(self, directory, number, suffix, reserved=()):
        folder = self._directory(directory)
        folder.mkdir(parents=True, exist_ok=True)
        while True:
            path = folder / f"{self.name}-{number:03d}{suffix}"
            if not path.exists() and not path.is_symlink() and path.name not in reserved:
                return number, path
            number += 1

    def copy_catalog_entry(self, suggestion, *, render_story=story_html):
        """Copy a catalog image and description into the project without changing its source.

        The suggestion must point to the current image file. Return the project image,
        description and loaded image snapshot. The catalog does not retain the original
        prompt or token limit, so the imported history entry leaves those fields empty.
        """
        if not suggestion.description.strip():
            raise ValueError("Select an image with a description.")
        image = load_image(suggestion.source)
        digest = hashlib.sha256(image.data).hexdigest()
        if digest != suggestion.sha256:
            raise ValueError("The image changed since it was described. Check the source before copying it.")
        result = ImageDescription(suggestion.description, False)
        with self._locked() as current:
            archived, description = current._store_description(
                suggestion.source, image, digest, result, prompt="", model=suggestion.model, max_tokens=None,
                render_story=render_story)
        return archived, description, image

    def _store_description(self, source, image, digest, result, *, prompt, model, max_tokens, render_story, archived=None):
        """Write the assets and manifest together while holding the project lock."""
        description_number = max((item.number for item in self.descriptions), default=0) + 1
        reserved = {Path(item.export_path).name for item in self.descriptions if item.export_path}
        description_number, export_path = self._next_file(self.description_dir, description_number, ".html", reserved)
        data = render_story(result.text).encode("utf-8")
        created_files = []
        try:
            if archived is None:
                number = max((item.number for item in self.images), default=0) + 1
                number, new_path = self._next_file("images", number, f"-r01{_IMAGE_SUFFIXES[image.format]}")
                _write_new_file(new_path, image.data)
                created_files.append(new_path)
                source_id = ""
                if self.production and source.is_relative_to(self.file.parent):
                    key = source.relative_to(self.file.parent).as_posix()
                    if shared.available_resources(self.file).get(key, {}).get("type") == "image":
                        source_id = key
                archived = ProjectImage(number, new_path.relative_to(self.root).as_posix(), source.name,
                                        digest, source_id)
                self.images += (archived,)
            _write_new_file(export_path, data)
            created_files.append(export_path)
            description = ProjectDescription(description_number, archived.number, prompt, model, max_tokens,
                                             result, export_path.relative_to(self.root).as_posix())
            self.descriptions += (description,)
            self._commit()
        except BaseException:
            for path in reversed(created_files):
                path.unlink(missing_ok=True)
            raise
        return archived, description

    def record_description(self, source, image, result, *, prompt, model, max_tokens, model_name="",
                           render_story=story_html):
        """Save a project copy of the described image and its numbered HTML story.

        Return the image record, description record, and a warning if the source
        changed. An existing archived image can have many descriptions.
        """
        source = Path(source).absolute()
        digest = hashlib.sha256(image.data).hexdigest()
        settings = ProjectSettings(model, max_tokens, prompt, model_name)
        warning = ""
        with self._locked() as current:
            source_path = source.resolve()
            existing = next((item for item in current.images if current.image_path(item) == source_path), None)
            matches = _source_matches(source, image.data)
            archived = existing if existing and existing.sha256 == digest and matches else None
            current.settings = settings
            archived, description = current._store_description(
                source, image, digest, result, prompt=prompt, model=model, max_tokens=max_tokens,
                render_story=render_story, archived=archived)
            if existing is None:
                if not matches and (source.exists() or source.is_symlink()):
                    warning = "Original image changed or is a symbolic link; its described snapshot was archived and the source was kept."
            elif existing is not None and archived != existing:
                warning = "The archived image changed; a new image snapshot was saved and the existing file was kept."
        return archived, description, warning

    def _needs_export(self, description):
        return not description.export_path or not self._asset(description.export_path, self.description_dir).is_file()

    def _write_description_file(self, description, render_story=story_html):
        data = render_story(description.result.text).encode("utf-8")
        if description.export_path and Path(description.export_path).suffix.lower() == ".html":
            path = self._asset(description.export_path, self.description_dir)
            if path.is_file() and path.read_bytes() == data:
                return path, description, False
        else:
            # Leave legacy text files on disk and create a separate HTML export.
            path = self._directory(self.description_dir) / f"{self.name}-{description.number:03d}.html"
        self._directory(self.description_dir).mkdir(exist_ok=True)
        reserved = {Path(item.export_path).name for item in self.descriptions
                    if item.export_path and item.number != description.number}
        if path.exists() or path.is_symlink() or path.name in reserved:
            next_number = max(item.number for item in self.descriptions) + 1
            _, path = self._next_file(self.description_dir, next_number, ".html", reserved)
        _write_new_file(path, data)
        return path, replace(description, export_path=path.relative_to(self.root).as_posix()), True

    def _save_missing_exports(self, *, force=False, render_story):
        created_files = []
        descriptions = []
        try:
            for description in self.descriptions:
                if self._needs_export(description):
                    path, description, created = self._write_description_file(description, render_story)
                    if created:
                        created_files.append(path)
                descriptions.append(description)
            self.descriptions = tuple(descriptions)
            if created_files or force:
                self._commit()
        except BaseException:
            for path in reversed(created_files):
                path.unlink(missing_ok=True)
            raise
        return len(created_files)

    def export_description(self, number, *, render_story=story_html):
        """Save a numbered HTML story, preserving existing files and the original Markdown."""
        with self._locked() as current:
            description = next((item for item in current.descriptions if item.number == number), None)
            if description is None:
                raise ValueError("This description no longer exists in the project.")
            path, updated, created = current._write_description_file(description, render_story)
            if not created:
                return path
            current.descriptions = tuple(updated if item.number == number else item for item in current.descriptions)
            try:
                current._commit()
            except BaseException:
                path.unlink(missing_ok=True)
                raise
        return path
