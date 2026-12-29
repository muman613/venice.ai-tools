"""Share a production manifest across applications without losing concurrent edits."""

from contextlib import contextmanager
import json
from pathlib import Path

from PySide6.QtCore import QIODevice, QLockFile, QSaveFile


PROJECT_FILE = "project.venice-suite.json"
PROJECT_TYPE = "venice-production"
STORY = "story_writer"
SPEECH = "text_to_speech"
GENERATOR = "image_generator"
EDITOR = "image_editor"
DESCRIBER = "image_to_text"
CHARACTERS = "character_editor"
VIDEO_GENERATOR = "video_generator"
VIDEO_BUILDER = "video_project_builder"
OUTPUTS = {
    STORY: "story/output", SPEECH: "tts/audio",
    GENERATOR: "image-generator/images", EDITOR: "image-editor/images",
    DESCRIBER: "image-to-text/descriptions", CHARACTERS: "characters/images",
    VIDEO_GENERATOR: "video-generator/output", VIDEO_BUILDER: "video-builder/video/output",
}
IMAGE_TYPES = {suffix: "image" for suffix in (".png", ".jpg", ".jpeg", ".webp")}
TYPES = {
    STORY: {".md": "markdown", ".html": "html"}, SPEECH: {".mp3": "mp3"},
    GENERATOR: IMAGE_TYPES, EDITOR: IMAGE_TYPES,
    DESCRIBER: {".html": "html", **IMAGE_TYPES}, CHARACTERS: IMAGE_TYPES,
    VIDEO_GENERATOR: {".mp4": "video"}, VIDEO_BUILDER: {".mp4": "video"},
}


def manifest_path(file):
    """Normalize the parent without following a symbolic link at the manifest itself."""
    path = Path(file).expanduser()
    return path.parent.resolve() / path.name


def read_manifest(file):
    """Read a production, including older files without application sections."""
    file = manifest_path(file)
    if file.is_symlink():
        raise ValueError("The production manifest cannot be a symbolic link.")
    data = json.loads(file.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("project_type") != PROJECT_TYPE
            or data.get("version") != 1 or not isinstance(data.get("name"), str)
            or not data["name"].strip() or not isinstance(data.get("takes"), list)
            or not isinstance(data.get("mixes"), list)):
        raise ValueError("Choose a version 1 Venice production project.")
    for key in ("apps", "resources"):
        records = data.setdefault(key, {})
        if not isinstance(records, dict) or not all(isinstance(row, dict) for row in records.values()):
            raise ValueError(f"Invalid production {key}.")
    return data


def save_manifest(file, data):
    """Replace the production manifest without exposing a partially written file."""
    encoded = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    target = QSaveFile(str(file))
    if not target.open(QIODevice.WriteOnly) or target.write(encoded) != len(encoded) or not target.commit():
        raise OSError(target.errorString())


@contextmanager
def manifest_lock(file):
    """Serialize changes to the manifest and any associated media files."""
    file = manifest_path(file)
    lock = QLockFile(str(file.parent / ".production.lock"))
    if not lock.tryLock(3000):
        raise OSError("Another window is updating this production. Try again.")
    try:
        yield
    finally:
        lock.unlock()


@contextmanager
def locked_manifest(file):
    """Reload the latest data under the lock and commit successful changes atomically."""
    with manifest_lock(file):
        data = read_manifest(file)
        before = json.dumps(data)
        yield data
        if json.dumps(data) != before:
            save_manifest(file, data)


def output_directory(file, app):
    """Resolve the app's fixed output folder, rejecting linked directories."""
    root = manifest_path(file).parent
    folder = root / OUTPUTS[app]
    if folder.resolve() != folder:
        raise ValueError("The application output folder must be inside the production.")
    return folder


def update_section(data, app, snapshot, payload):
    """Replace just one application section if its original contents still match."""
    if data["apps"].get(app) != snapshot:
        raise OSError("This application changed in another window. Reopen the project before saving.")
    # Normalize tuples to JSON arrays so a later save compares like values.
    data["apps"][app] = json.loads(json.dumps(payload))
    return data["apps"][app]


def _resource_directory(file, app, kind):
    folder = output_directory(file, app)
    if app == DESCRIBER and kind == "image":
        folder = folder.parent / "images"
        if folder.resolve() != folder:
            raise ValueError("The archived image directory cannot be a symbolic link.")
    return folder


def register_output(data, file, app, path, source=None):
    """Index a completed local output by its stable project-relative path."""
    path = Path(path)
    kind = TYPES[app].get(path.suffix.lower())
    if kind is None or path.parent != _resource_directory(file, app, kind) or path.is_symlink():
        raise ValueError("Invalid production output path.")
    if path.is_file():
        key = path.relative_to(manifest_path(file).parent).as_posix()
        record = {"app": app, "type": kind}
        if source in data["resources"]:
            record["source"] = source
        data["resources"][key] = record


def available_resources(file):
    """List existing outputs with their producing app and resource type."""
    file = manifest_path(file)
    data = read_manifest(file)
    resources = {}
    for key, record in data["resources"].items():
        app = record.get("app")
        if not isinstance(app, str) or app not in OUTPUTS:
            continue
        path = file.parent / key
        kind = TYPES[app].get(path.suffix.lower())
        if (path.parent != _resource_directory(file, app, kind) or path.is_symlink()
                or path.relative_to(file.parent).as_posix() != key
                or kind is None or record.get("type") != kind):
            raise ValueError("Invalid production resource path.")
        if path.is_file():
            resources[key] = record
    return resources


def resource_path(file, key, kinds):
    """Resolve a registered resource of one of the requested types."""
    if available_resources(file).get(key, {}).get("type") not in kinds:
        raise ValueError("Refresh Resources and choose a compatible production file.")
    return manifest_path(file).parent / key


def image_resource(file, key):
    """Resolve a registered image for an application handoff."""
    return resource_path(file, key, ("image",))
