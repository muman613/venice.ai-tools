"""Inspect saved suite projects without opening an editor or writing to disk."""

from dataclasses import dataclass, field
import json
from pathlib import Path

from modules.document_queue import read_path
from modules.image_catalog import DATABASE_NAME
from modules.music_video import resolve_project_path
from modules.production_project import PROJECT_FILE, ProductionProject, owned_path
from modules.slideshow_project import SlideshowProject
from modules.suite_storage import project_directory, project_folders
from modules.suno_music_project import MusicProject
from modules.video_editor import VideoEditorProject
from modules.video_project import CHARACTER_IMAGE_FIELDS, project_document_root


_READ_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError,
                OverflowError, RecursionError)


@dataclass(frozen=True)
class ProjectDocument:
    """An editor entry and its exact startup arguments."""

    name: str
    path: Path
    command: str
    arguments: tuple


@dataclass(frozen=True)
class ProjectFile:
    """A referenced input or output and its status at scan time."""

    path: Path
    status: str
    modified: float


@dataclass
class ProjectFolder:
    """A folder's available editors, local files and independent scan errors."""

    root: Path
    documents: list[ProjectDocument] = field(default_factory=list)
    inputs: dict[Path, ProjectFile] = field(default_factory=dict)
    outputs: dict[Path, ProjectFile] = field(default_factory=dict)
    errors: dict[Path, str] = field(default_factory=dict)

    def add_document(self, name, path, command, *options, flagged=False):
        """Register a native document or an editor supporting the --project switch."""
        arguments = ("--project", path) if flagged else (path, *options)
        self.documents.append(ProjectDocument(name, path, command, arguments))

    def add_file(self, path, *, output=False):
        """Check a local file and distinguish missing and external references."""
        if not path:
            return
        path = Path(path).expanduser().resolve()
        if path in self.outputs or (path in self.inputs and not output):
            return
        self.inputs.pop(path, None)
        external = not path.is_relative_to(self.root)
        status = "External" if external else "Local"
        try:
            modified = path.stat().st_mtime
        except FileNotFoundError:
            status = "Missing external" if external else "Missing"
            modified = 0
        except OSError:
            status = "Unavailable"
            modified = 0
        entries = self.outputs if output else self.inputs
        entries[path] = ProjectFile(path, status, modified)

    def check(self, value, *, output=False, base=None):
        """Check a saved path, skipping remote references and inline data."""
        if value and not value.startswith(("mediaman:", "https://", "http://", "data:")):
            self.add_file(read_path(value, base or self.root), output=output)

    @property
    def problems(self):
        """Count invalid documents and references requiring attention."""
        return len(self.errors) + sum(item.status != "Local"
                                      for item in (*self.inputs.values(), *self.outputs.values()))


def _production(folder, file):
    project = ProductionProject.load(file)
    folder.add_document("Production Project", file, "venice-ai-production")
    for take in project.takes:
        audio_file = project.audio_document(take)
        folder.add_file(audio_file)
        folder.check(take.lyrics)
        if not audio_file.is_file():
            continue
        try:
            _audio(folder, audio_file, json.loads(audio_file.read_text(encoding="utf-8")),
                   f"Audio · {take.title} · Take {take.number}")
        except _READ_ERRORS as exc:
            folder.errors[audio_file] = str(exc)
    for mix in project.mixes:
        folder.add_file(owned_path(project.root, mix.audio), output=True)
        cut = project.timeline_path(mix)
        if not cut.is_file():
            continue
        try:
            take = next(take for take in project.takes if take.id == mix.take_id)
            label = f"NLVE · {take.title} · Take {take.number} · Mix {mix.revision}"
            _timeline(folder, cut, label, *project.timeline_options(mix))
        except _READ_ERRORS as exc:
            folder.errors[cut] = str(exc)


def _timeline(folder, file, name, *options):
    timeline = VideoEditorProject.load(file)
    for asset in timeline.assets:
        folder.add_file(asset.path)
    folder.add_document(name, file, "venice-ai-nlve", *options)


def _audio(folder, file, data, label):
    folder.check(data["source"], base=file.parent)
    for track in data["tracks"]:
        folder.check(track["path"], base=file.parent)
    for recording in data.get("recordings", []):
        folder.check(recording.get("original_path"), base=file.parent)
    folder.add_document(label, file, "venice-ai-audio-post-processing")


def _music(folder, file):
    project = MusicProject.read(file)
    folder.check((project.data.get("lyrics_export") or {}).get("path"), output=True)
    for generation in project.data["generations"]:
        folder.check(generation.get("lyrics_path"), output=True)
        for clip in generation["clips"]:
            folder.check(clip.get("lyrics_path"), output=True)
            for result in clip.get("outputs", {}).values():
                folder.check(result.get("path"), output=True)
    folder.add_document("Suno Music Project", file, "suno-ai-music-project")


def _slideshow(folder, file):
    project = SlideshowProject.read(file)
    for key in ("audio_path", "vocal_path", "title_image_path"):
        folder.check(project.settings[key])
    for slide in project.slides:
        folder.check(slide.image_path)
        folder.check(slide.generated_path, output=True)
    folder.add_document("Music Slideshow", file, "venice-ai-slideshow-project")


def _video(folder, file, data):
    root = project_document_root(file, data)
    music = data.get("music_video", {})
    for key in ("audio_path", "starting_image_path", "lyrics_path", "vocals_path",
                "srt_path", "title_image_path", "title_video_path"):
        value = data.get(key) or music.get(key)
        if value:
            folder.add_file(resolve_project_path(value, root, file, data.get("version", 1)))
    folder.add_document("Video Project Builder", file, "venice-ai-video-project")


def _generator(folder, file, data):
    for value in (data.get("starting_image"), *data.get("reference_images", []),
                  data.get("model_settings", {}).get("end_image_url")):
        folder.check(value)
    for render in data["renders"]:
        folder.check(render["output"], output=True)
        for scene in render.get("scene_files", []):
            folder.check(scene)
    folder.add_document("Video Generator", file, "venice-ai-video", flagged=True)


def _documents(folder, file, data):
    kind = data.get("project_type")
    if kind == "venice-illustrated-story":
        folder.check(data["draft"])
        for value in (*data["inputs"], *data["images"]):
            folder.check(value)
        folder.add_document("Illustrated Story", file, "venice-ai-illustrated-story", flagged=True)
    elif kind == "venice-story-writer":
        for entry in data["entries"]:
            for extension in entry.get("formats", []):
                directory = data.get("output_dir", "output")
                if extension == "html" and directory == "markdown":
                    directory = "html"
                folder.check(f"{directory}/{data['name']}-{entry['number']}.{extension}", output=True)
        folder.add_document("Story Writer", file, "venice-ai-story-writer", flagged=True)
    elif kind in ("venice-colorizer", "venice-tts"):
        for row in data["files"]:
            folder.check(row["source"])
            if row.get("status") == "done":
                folder.check(row["output"], output=True, base=read_path(data["output_dir"], folder.root))
        if kind == "venice-tts":
            folder.add_document("Text to Speech", file, "venice-ai-tts", flagged=True)
        else:
            folder.add_document("Text Colorizer", file, "venice-ai-colorizer", flagged=True)
    elif kind == "venice-image-to-text":
        for image in data["images"]:
            folder.check(image["path"])
        for description in data["descriptions"]:
            folder.check(description.get("export_path"), output=True)
        folder.add_document("Image to Text", file, "venice-ai-image-to-text", flagged=True)
    elif kind == "venice-reference-to-image":
        for reference in data["references"]:
            if reference["kind"] == "image":
                folder.check(reference["value"])
        for value in data["outputs"]:
            folder.check(value, output=True)
        folder.add_document("Reference to Image", file, "venice-ai-reference-to-image", flagged=True)
    elif "filename_prefix" in data and "output_dir" in data:
        folder.add_document("Image Generator", file, "venice-ai-image", flagged=True)
        directory = read_path(data["output_dir"], folder.root)
        if directory.is_dir() and directory.resolve().is_relative_to(folder.root):
            for image in directory.iterdir():
                if (image.name.startswith(data["filename_prefix"] + "-")
                        and image.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                        and image.is_file() and not image.is_symlink()):
                    folder.add_file(image, output=True)


def _inspect(folder, file):
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        if file.name.endswith(("-project.json", ".nlve.json", ".venice-suite.json", ".venice-render.json")):
            raise ValueError("Expected a project JSON object.")
        return
    kind = data.get("project_type")
    if kind == "venice-production":
        _production(folder, file)
    elif kind == "suno-music":
        _music(folder, file)
    elif kind == "venice-slideshow":
        _slideshow(folder, file)
    elif data.get("format") == "venice-nlve":
        _timeline(folder, file, f"NLVE · {file.name.removesuffix('.nlve.json')}")
    elif "scenes" in data and ("project_name" in data or "video_model" in data):
        _video(folder, file, data)
    elif "renders" in data and "model" in data and "output_directory" in data:
        _generator(folder, file, data)
    elif "tracks" in data and "source" in data and "model" in data:
        _audio(folder, file, data, "Audio Post-Processing")
    else:
        _documents(folder, file, data)


def _exports(folder):
    """Include local exports that the originating editor does not track in JSON."""
    for name in ("exports", "video/output", "video", "text", "output"):
        directory = folder.root / name
        if not directory.is_dir() or directory.resolve() != directory:
            continue
        for path in directory.iterdir():
            if (path.suffix.lower() in (".mp4", ".pdf", ".wav", ".mp3", ".srt")
                    and not path.is_symlink() and path.is_file()):
                folder.add_file(path, output=True)


def _characters(folder):
    # Opening a library through the editor can migrate legacy references.
    library = folder.root / "characters/characters.json"
    if not library.is_file() or library.resolve() != library:
        return
    for character in json.loads(library.read_text(encoding="utf-8")):
        for key in CHARACTER_IMAGE_FIELDS:
            folder.check(character.get(key), base=library.parent)


def inspect_project(root):
    """Inspect one folder independently of its name, including renamed manifests."""
    root = Path(root).resolve(strict=True)
    folder = ProjectFolder(root)
    files = sorted(path for path in root.glob("*.json") if path.is_file() and not path.is_symlink())
    # Resolve production cuts before considering standalone timelines.
    files.sort(key=lambda path: path.name != PROJECT_FILE)
    for path in files:
        if path in folder.errors or any(document.path == path for document in folder.documents):
            continue
        try:
            _inspect(folder, path)
        except _READ_ERRORS as exc:
            folder.errors[path] = str(exc)
    catalog = root / DATABASE_NAME
    if catalog.is_file() and not catalog.is_symlink():
        folder.add_document("Image Browser", catalog, "venice-ai-image-browser")
    try:
        _characters(folder)
    except _READ_ERRORS as exc:
        folder.errors[root / "characters/characters.json"] = str(exc)
    try:
        _exports(folder)
    except OSError as exc:
        folder.errors[root] = str(exc)
    folder.documents.sort(key=lambda document: document.name.casefold())
    return folder


def scan_projects(parent=None):
    """Return immediate project folders in name order without creating the parent."""
    parent = project_directory() if parent is None else Path(parent).expanduser().resolve()
    folders = []
    for root in project_folders(parent):
        try:
            folders.append(inspect_project(root))
        except OSError as exc:
            folders.append(ProjectFolder(root, errors={root: str(exc)}))
    return folders
