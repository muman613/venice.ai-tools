"""Store Story Writer requests, conversation context and numbered response files."""

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path

from PySide6.QtCore import QLockFile

from modules.document_queue import create_project, read_path, stored_path, write_new_file
from modules.video_project import save_project
from modules import shared_project as shared


PROJECT_FILE = "project.venice-story-writer-project.json"
PROJECT_TYPE = "venice-story-writer"
FORMATS = ("md", "html")


def _formats(values):
    if not isinstance(values, (list, tuple)) or not values or any(value not in FORMATS for value in values):
        raise ValueError("Select Markdown, HTML or both.")
    return tuple(value for value in FORMATS if value in values)


@dataclass
class ChatEntry:
    """A submitted prompt and its optional response, with the original export choices."""

    timestamp: str
    prompt: str
    response: str | None = None
    number: int = 0
    formats: tuple[str, ...] = ()


@dataclass
class StoryProject:
    """A named story folder with a portable manifest and a local output directory."""

    output_dir: Path
    name: str = ""
    export_directory: Path | None = None
    formats: tuple[str, ...] = FORMATS
    draft: str = ""
    entries: list[ChatEntry] = field(default_factory=list)
    context_start: int = 0
    _snapshot: bytes | None = field(default=None, init=False, repr=False)
    _production: Path | None = field(default=None, init=False, repr=False)
    _section: dict | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        self.name = self.name or self.root.name
        self.export_directory = self.export_directory or self.output_dir
        if (not self.name.strip() or not self.name.isprintable() or self.name in (".", "..")
                or "/" in self.name or "\\" in self.name):
            raise ValueError("Invalid story project name.")
        self.formats = _formats(self.formats)

    @property
    def root(self):
        """Return the project folder."""
        return self._production.parent if self._production else self.output_dir.parent

    @property
    def file(self):
        """Return the manifest path."""
        return self._production or self.root / PROJECT_FILE

    @property
    def history(self):
        """Return the completed turns since the last context reset."""
        return [entry for entry in self.entries[self.context_start:] if entry.response is not None]

    @classmethod
    def create(cls, parent, name):
        """Create a named folder under parent with an empty manifest and output folder."""
        project, _ = create_project(cls, parent, name, "markdown", PROJECT_FILE)
        return project

    @classmethod
    def load(cls, directory):
        """Read and validate a story project directory without changing its files."""
        root = Path(directory).resolve(strict=True)
        path = root / PROJECT_FILE
        if not path.exists() and not path.is_symlink() and (root / shared.PROJECT_FILE).exists():
            return cls.load_production(root / shared.PROJECT_FILE)
        if path.is_symlink():
            raise ValueError("The project manifest cannot be a symbolic link.")
        snapshot = path.read_bytes()
        data = json.loads(snapshot)
        project = cls._restore(root, None, data)
        project._snapshot = snapshot
        return project

    @classmethod
    def load_production(cls, file):
        """Open the story section of a production or start a blank story in it."""
        file = shared.manifest_path(file)
        manifest = shared.read_manifest(file)
        output = shared.output_directory(file, shared.STORY)
        section = manifest["apps"].get(shared.STORY)
        project = cls._restore(file.parent, output, section) if section is not None else cls(
            output, name=manifest["name"])
        project._production = file
        project._section = section
        return project

    @classmethod
    def _restore(cls, root, output, data):
        if (not isinstance(data, dict) or data.get("project_type") != PROJECT_TYPE
                or data.get("version") != 1):
            raise ValueError("Choose a Story Writer project directory.")
        try:
            folder = data.get("output_dir", "output")
            if folder not in ("output", "markdown"):
                raise ValueError("Invalid story output folder.")
            project = cls(
                output or root / folder, name=data["name"], export_directory=read_path(data["export_directory"], root),
                formats=data["formats"], draft=data["draft"], context_start=data["context_start"],
            )
            for record in data["entries"]:
                entry = ChatEntry(**record)
                if not isinstance(entry.timestamp, str) or not isinstance(entry.prompt, str):
                    raise ValueError("Invalid story prompt.")
                if entry.response is not None:
                    if not isinstance(entry.response, str) or type(entry.number) is not int or entry.number < 1:
                        raise ValueError("Invalid story response.")
                    entry.formats = _formats(entry.formats)
                else:
                    if entry.number != 0 or entry.formats:
                        raise ValueError("Invalid unanswered prompt.")
                    entry.formats = ()
                project.entries.append(entry)
            numbers = [entry.number for entry in project.entries if entry.number]
            if (len(set(numbers)) != len(numbers) or not isinstance(project.draft, str)
                    or type(project.context_start) is not int or not 0 <= project.context_start <= len(project.entries)):
                raise ValueError("Invalid story project history.")
        except (KeyError, TypeError) as exc:
            raise ValueError("Invalid story project records.") from exc
        return project

    def _output_path(self, number, suffix):
        folder = self.root / "html" if self.output_dir.name == "markdown" and suffix == "html" else self.output_dir
        return folder / f"{self.name}-{number}.{suffix}"

    def _allocate_number(self, number):
        while True:
            number += 1
            paths = (self._output_path(number, suffix) for suffix in FORMATS)
            if not any(path.exists() or path.is_symlink() for path in paths):
                return number

    def save(self, filename=None, *, render_html=None, new=False):
        """Save the manifest and, with a renderer, publish missing response files.

        A completed entry receives its number and format selection once. The
        manifest is committed first so an export failure can be retried offline.
        """
        if filename is not None and Path(filename) != self.file:
            raise ValueError("Invalid story project manifest path.")
        if self._production:
            with shared.locked_manifest(self.file) as data:
                shared.output_directory(self.file, shared.STORY)
                section = shared.update_section(data, shared.STORY, self._section, self._payload())
            self._section = section
            if render_html is not None:
                self._publish_production(render_html)
            return
        lock = QLockFile(str(self.root / ".story-writer.lock"))
        if not lock.tryLock(3000):
            raise OSError("Another window is updating this project.")
        try:
            if self.file.is_symlink() or self.output_dir.is_symlink():
                raise ValueError("The project manifest and output folder must be local files.")
            payload = self._payload()
            changed = self._snapshot != json.dumps(payload, indent=2).encode("utf-8")
            if self._snapshot is not None and (changed or render_html is not None):
                if self.file.read_bytes() != self._snapshot:
                    raise OSError("This project changed in another window. Reopen it before saving.")
            if changed:
                if new:
                    write_new_file(self.file, json.dumps(payload, indent=2).encode("utf-8"))
                else:
                    save_project(self.file, payload)
                self._snapshot = self.file.read_bytes()
            if render_html is not None:
                self._export_responses(render_html)
        finally:
            lock.unlock()

    def _payload(self):
        self.formats = _formats(self.formats)
        number = max((entry.number for entry in self.entries), default=0)
        for entry in self.entries:
            if entry.response is None or entry.number:
                continue
            number = self._allocate_number(number)
            entry.number = number
            entry.formats = self.formats
        return {
            "project_type": PROJECT_TYPE, "version": 1, "name": self.name,
            "output_dir": self.output_dir.name,
            "export_directory": stored_path(self.export_directory, self.root),
            "formats": self.formats, "draft": self.draft, "context_start": self.context_start,
            "entries": [asdict(entry) for entry in self.entries],
        }

    def _publish_production(self, render_html):
        # Keep the saved conversation even if a renderer or a file write fails.
        with shared.locked_manifest(self.file) as data:
            if data["apps"].get(shared.STORY) != self._section:
                raise OSError("The story changed in another window. Reopen the project before exporting.")
            shared.output_directory(self.file, shared.STORY)
            self._export_responses(render_html)
            for entry in self.entries:
                for suffix in entry.formats:
                    path = self._output_path(entry.number, suffix)
                    shared.register_output(data, self.file, shared.STORY, path)

    def _export_responses(self, render_html):
        for entry in self.entries:
            for suffix in entry.formats:
                path = self._output_path(entry.number, suffix)
                if path.parent.is_symlink() or path.is_symlink():
                    raise ValueError(f"Cannot export to a symbolic link: {path}")
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.is_file():
                    continue
                content = entry.response if suffix == "md" else render_html(entry.response)
                write_new_file(path, content.encode("utf-8"))
