"""Portable Reference to Image projects and ordered character-based generation."""

from dataclasses import dataclass, field
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QIODevice, QLockFile, QSaveFile

from modules import mediaman
from modules.document_queue import create_project, read_path, stored_path, write_new_file
from modules.image_edit import DEFAULT_MODEL, edit_images
from modules.music_video import ProjectPaths
from modules.venice_budget import ProjectBudget
from modules.video_project import load_project_characters, publish_new_file


PROJECT_FILE = "project.venice-reference-to-image-project.json"
PROJECT_TYPE = "venice-reference-to-image"


@dataclass(frozen=True)
class Reference:
    """A character selection key, local image path or MediaMan reference, in request order."""

    kind: str
    value: str

    def __post_init__(self):
        if (self.kind not in ("character", "image") or not isinstance(self.value, str)
                or not self.value.strip() or "\0" in self.value):
            raise ValueError("Invalid image reference.")
        if self.kind == "image" and mediaman.remote(self.value):
            mediaman.parse(self.value)


@dataclass
class ReferenceProject:
    """A project with an independent destination, prompt and ordered references."""

    output_dir: Path
    prompt: str = ""
    model_id: str = DEFAULT_MODEL
    references: list[Reference] = field(default_factory=list)
    outputs: list[Path] = field(default_factory=list)
    _root: Path = field(init=False, repr=False)
    _snapshot: bytes | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        self._root = self.output_dir.parent

    @property
    def root(self):
        """Return the project directory, independent of the destination."""
        return self._root

    @property
    def file(self):
        """Return the project JSON path."""
        return self.root / PROJECT_FILE

    @classmethod
    def create(cls, parent, name):
        """Create a named project with its own default output folder."""
        project, _ = create_project(cls, parent, name, "images", PROJECT_FILE)
        return project

    @classmethod
    def load(cls, directory):
        """Restore settings and references without contacting Venice."""
        root = Path(directory).resolve(strict=True)
        path = root / PROJECT_FILE
        if path.is_symlink():
            raise ValueError("Choose a local project file.")
        snapshot = path.read_bytes()
        data = json.loads(snapshot)
        if (not isinstance(data, dict) or data.get("project_type") != PROJECT_TYPE
                or data.get("version") != 1):
            raise ValueError("Choose a Reference to Image project directory.")
        try:
            if (not isinstance(data["prompt"], str) or not isinstance(data["model_id"], str)
                    or not data["model_id"].strip()):
                raise ValueError("Invalid project prompt or model.")
            if not isinstance(data["references"], list) or not isinstance(data["outputs"], list):
                raise ValueError("Invalid project resources.")
            project = cls(root / "images", data["prompt"], data["model_id"])
            project.output_dir = read_path(data["output_dir"], root)
            for item in data["references"]:
                reference = Reference(**item)
                if reference.kind == "image" and not mediaman.remote(reference.value):
                    reference = Reference("image", str(read_path(reference.value, root)))
                project.references.append(reference)
            project.outputs = [read_path(value, root) for value in data["outputs"]]
        except (KeyError, TypeError) as exc:
            raise ValueError("Invalid Reference to Image project.") from exc
        project._snapshot = snapshot
        return project

    def save(self, filename=None, *, new=False):
        """Atomically save the project, rejecting changes made by another window."""
        if filename is not None and Path(filename) != self.file:
            raise ValueError("Invalid project file path.")
        if not self.model_id.strip():
            raise ValueError("Choose an image model.")
        references = [
            {"kind": ref.kind, "value": stored_path(Path(ref.value), self.root)
             if ref.kind == "image" and not mediaman.remote(ref.value) else ref.value}
            for ref in self.references
        ]
        data = json.dumps({
            "project_type": PROJECT_TYPE, "version": 1, "prompt": self.prompt,
            "model_id": self.model_id, "output_dir": stored_path(self.output_dir, self.root),
            "references": references, "outputs": [stored_path(path, self.root) for path in self.outputs],
        }, indent=2, ensure_ascii=False).encode("utf-8")
        lock = QLockFile(str(self.root / ".reference-to-image.lock"))
        if not lock.tryLock(3000):
            raise OSError("Another window is saving this project.")
        try:
            if self.file.is_symlink() or (self.file.exists() and self.file.read_bytes() != self._snapshot):
                raise OSError("The project changed on disk. Reopen it before saving.")
            if new:
                write_new_file(self.file, data)
                self._snapshot = data
                return
            output = QSaveFile(str(self.file))
            if not output.open(QIODevice.WriteOnly) or output.write(data) != len(data) or not output.commit():
                raise OSError(output.errorString())
            self._snapshot = data
        finally:
            lock.unlock()

    def request_inputs(self, directory=None):
        """Resolve ordered references, staging MediaMan downloads in the supplied job directory."""
        if directory is not None:
            directory = Path(directory)
        prompt = self.prompt.strip()
        if not prompt:
            raise ValueError("Enter a prompt.")
        characters = load_project_characters(ProjectPaths(self.root))
        library = {character.selection_key: character for character in characters}
        paths = []
        notes = []
        for reference in self.references:
            if reference.kind == "image":
                value = reference.value
                if mediaman.remote(value):
                    if directory is None:
                        raise ValueError("A temporary workspace is required for MediaMan references.")
                    value = mediaman.download(None, value, directory)
                paths.append(Path(value))
                continue
            character = library.get(reference.value)
            if character is None:
                raise ValueError(f"Character is missing from the library: {reference.value}")
            image = character.reference_image(directory)
            if image is None:
                raise ValueError(f"Add a reference view for {character.display_name} in Character Editor.")
            paths.append(image)
            note = f"{character.name} (reference image {len(paths)})"
            if character.description:
                note += f": {character.description}"
            notes.append(note + character.reference_sheet_instruction)
        if notes:
            prompt += "\n\nCharacters:\n" + "\n".join(f"- {note}" for note in notes)
        return prompt, paths

    def generate(self, model, *, api_key=None):
        """Generate a PNG and publish it under a new filename in the selected destination."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.output_dir) as directory:
            prompt, paths = self.request_inputs(directory)
            image = edit_images(paths, prompt, model=model, api_key=api_key,
                                budget=ProjectBudget(self.root, "Reference to Image"))
            if image.blurred:
                raise ValueError("Venice returned a blurred image.")
            staged = image.save(Path(directory) / "result.png")
            number = 1
            while True:
                output = self.output_dir / f"{self.root.name}-{number:03d}.png"
                try:
                    publish_new_file(staged, output)
                    return output
                except FileExistsError:
                    number += 1
