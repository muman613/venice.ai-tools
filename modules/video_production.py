"""Adapt the two native video project formats to a shared production manifest."""

from copy import deepcopy
from pathlib import Path

from modules import mediaman, shared_project as shared
from modules.music_video import ProjectPaths
from modules.video_project import import_project_asset


class VideoSection:
    """Keep a video app's saved snapshot and translate media paths at the JSON boundary."""

    def __init__(self, file, app):
        self.file = shared.manifest_path(file)
        if app not in (shared.VIDEO_GENERATOR, shared.VIDEO_BUILDER):
            raise ValueError("Choose a video application.")
        self.app = app
        manifest = shared.read_manifest(self.file)
        self.name = manifest["name"]
        self.snapshot = manifest["apps"].get(app)
        self.output = shared.output_directory(self.file, app)
        self.root = self.output if app == shared.VIDEO_GENERATOR else self.output.parents[1]

    def load(self):
        """Return a native project with absolute paths, or None for a new section."""
        if self.snapshot is None:
            return None
        data = deepcopy(self.snapshot)
        if data.get("output_directory") != self.root.relative_to(self.file.parent).as_posix():
            raise ValueError("Invalid production video directory.")
        data["output_directory"] = str(self.root)
        try:
            self._paths(data, self._resolve)
        except (AttributeError, TypeError) as exc:
            raise ValueError("Invalid production video settings.") from exc
        return data

    def save(self, payload, outputs=()):
        """Save a native project and register completed videos in one locked update."""
        if (Path(payload["output_directory"]) != self.root
                or shared.output_directory(self.file, self.app) != self.output):
            raise ValueError("Use the production's video directory.")
        data = deepcopy(payload)
        data["output_directory"] = self.root.relative_to(self.file.parent).as_posix()
        self._paths(data, self._store)
        with shared.locked_manifest(self.file) as manifest:
            section = shared.update_section(manifest, self.app, self.snapshot, data)
            source = data.get("starting_image") or data.get("starting_image_path") or data.get("audio_path")
            if not source and data.get("reference_images"):
                source = data["reference_images"][0]
            if not source and data.get("scenes"):
                source = data["scenes"][0].get("clip_path")
            for output in outputs:
                path = Path(output)
                key = path.relative_to(self.file.parent).as_posix()
                if self.app == shared.VIDEO_GENERATOR and key in manifest["resources"]:
                    continue
                shared.register_output(manifest, self.file, self.app, path, source)
        self.snapshot = section

    def _resolve(self, value):
        if not isinstance(value, str) or not value:
            raise ValueError("Invalid production video path.")
        relative = Path(value)
        path = self.file.parent / relative
        if relative.is_absolute() or ".." in relative.parts or path.resolve() != path:
            raise ValueError("Video paths must stay inside the production.")
        return str(path)

    def _store(self, value):
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = self.root / path
        if path.resolve() != path or not path.is_relative_to(self.file.parent):
            raise ValueError("Video paths must stay inside the production.")
        return path.relative_to(self.file.parent).as_posix()

    def _paths(self, data, convert):
        if self.app == shared.VIDEO_GENERATOR:
            def image_path(value):
                if mediaman.remote(value):
                    mediaman.parse(value)
                    return value
                return convert(value)

            if data.get("starting_image"):
                data["starting_image"] = image_path(data["starting_image"])
            data["reference_images"] = [image_path(path) for path in data.get("reference_images", [])]
            settings = data.get("model_settings", {})
            end = settings.get("end_image_url")
            if end and not end.startswith(("http://", "https://", "data:image/")):
                settings["end_image_url"] = image_path(end)
            for render in data.get("renders", []):
                for key in ("output", "parts_directory", "scene_directory"):
                    if render.get(key):
                        render[key] = convert(render[key])
                if "scene_files" in render:
                    render["scene_files"] = [convert(path) for path in render["scene_files"]]
        else:
            for scene in data.get("scenes", []):
                if scene.get("clip_path"):
                    scene["clip_path"] = convert(scene["clip_path"])
                    path = self.file.parent / scene["clip_path"]
                    if path.parent != shared.output_directory(self.file, shared.VIDEO_GENERATOR) or path.suffix != ".mp4":
                        raise ValueError("Choose a Video Generator render for a linked scene.")
            for key in ("audio_path", "starting_image_path"):
                if data.get(key):
                    data[key] = convert(data[key])
            music = data.get("music_video", {})
            for key in ("lyrics_path", "vocals_path", "srt_path", "title_image_path", "title_video_path"):
                if music.get(key):
                    music[key] = convert(music[key])

    def import_input(self, value, directory):
        """Reuse production media and copy external inputs to the app's own folder."""
        source = Path(value).expanduser().resolve(strict=True)
        if source.is_relative_to(self.file.parent):
            return source
        if directory.resolve() != directory or not directory.is_relative_to(self.file.parent):
            raise ValueError("Invalid video input directory.")
        return import_project_asset(source, directory)

    def prepare_generator(self, project):
        """Copy external local inputs and preserve MediaMan references."""
        images = self.output.parent / "images"

        def install(value):
            return value if mediaman.remote(value) else str(self.import_input(value, images))

        if project.starting_image:
            project.starting_image = install(project.starting_image)
        project.reference_images = [install(path) for path in project.reference_images]
        end = project.model_settings.get("end_image_url")
        if end and not end.startswith(("http://", "https://", "data:image/")):
            project.model_settings["end_image_url"] = install(end)

    def builder_paths(self):
        """Validate the builder's private media layout before writing or clearing temporary files."""
        paths = ProjectPaths(self.root)
        for directory in (*paths.resource_directories, paths.temporary):
            if directory.resolve() != directory:
                raise ValueError("The production video directories must be local.")
        return paths
