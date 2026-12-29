"""Store image generation settings and editable image revisions in a production."""

from pathlib import Path
from uuid import uuid4

from modules import shared_project as shared
from modules.document_queue import write_new_file
from modules.image_edit import EditImage, EditSession


def generator_settings(file):
    """Return the production's generator section and its fixed output directory."""
    section = shared.read_manifest(file)["apps"].get(shared.GENERATOR)
    directory = shared.output_directory(file, shared.GENERATOR)
    if section is not None and section.get("version") != 1:
        raise ValueError("Unsupported image generator settings.")
    return section, directory


def save_generation(file, snapshot, prefix, paths=()):
    """Save the generator prefix and publish new image files with relative IDs."""
    if not isinstance(prefix, str) or not prefix.strip() or "/" in prefix or "\\" in prefix:
        raise ValueError("Enter a filename prefix without directory separators.")
    with shared.locked_manifest(file) as data:
        section = {"version": 1, "filename_prefix": prefix}
        if not paths or data["apps"].get(shared.GENERATOR) == snapshot:
            shared.update_section(data, shared.GENERATOR, snapshot, section)
        else:
            # Publish the returned images without replacing a newer prefix.
            section = snapshot
        for path in paths:
            shared.register_output(data, file, shared.GENERATOR, Path(path))
    return section


def save_revision(file, session, source, saved):
    """Save the selected edit and its unsaved ancestors, leaving other branches intact.

    The saved mapping associates session indices with registered image IDs.
    """
    file = shared.manifest_path(file)
    created = []
    ids = dict(saved)
    try:
        with shared.locked_manifest(file) as data:
            output = shared.output_directory(file, shared.EDITOR)
            output.mkdir(parents=True, exist_ok=True)
            edits = data["apps"].setdefault(shared.EDITOR, {"version": 1, "revisions": {}}).get("revisions")
            if not isinstance(edits, dict):
                raise ValueError("Invalid image revision history.")
            pending = []
            index = session.current_index
            while index is not None and index not in ids:
                pending.append(index)
                index = session.revisions[index].parent
            for index in reversed(pending):
                revision = session.revisions[index]
                parent = ids.get(revision.parent)
                suffix = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[revision.image.format]
                path = output / f"{Path(source).stem[:50]}-{uuid4().hex[:12]}{suffix}"
                write_new_file(path, revision.image.data)
                created.append(path)
                key = path.relative_to(file.parent).as_posix()
                ids[index] = key
                edits[key] = {"parent": parent, "prompt": revision.prompt, "model": revision.model,
                              "blurred": revision.image.blurred}
                shared.register_output(data, file, shared.EDITOR, path, parent)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return ids


def load_revision(file, key):
    """Restore an image and the chain of saved edits leading to it."""
    file = shared.manifest_path(file)
    data = shared.read_manifest(file)
    edits = data["apps"].get(shared.EDITOR, {}).get("revisions", {})
    if not isinstance(edits, dict):
        raise ValueError("Invalid image revision history.")
    resources = shared.available_resources(file)
    chain = []
    seen = set()
    while key is not None:
        if not isinstance(key, str) or key in seen:
            raise ValueError("Invalid image revision parent.")
        seen.add(key)
        if resources.get(key, {}).get("type") != "image":
            raise ValueError("The production image or one of its parent revisions is missing.")
        path = file.parent / key
        record = edits.get(key, {})
        if not isinstance(record, dict) or any(not isinstance(record.get(field, ""), str)
                                               for field in ("prompt", "model")):
            raise ValueError("Invalid image revision settings.")
        chain.append((key, path, record))
        key = record.get("parent")
    chain.reverse()
    original = chain[0][1]
    session = EditSession(EditImage.from_file(original))
    for _, path, record in chain[1:]:
        image = EditImage.from_bytes(path.read_bytes(), blurred=record.get("blurred", False))
        session.add(image, record.get("prompt", ""), record.get("model", ""))
    return original, session, {index: row[0] for index, row in enumerate(chain)}
