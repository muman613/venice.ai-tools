"""Manage a resumable queue of local documents and render colorized HTML reports."""

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QIODevice, QSaveFile

from modules import document_queue
from modules.colorizer import colorize_text
from modules.dictionary_library import SAMPLE_UUID
from modules.document_queue import (
    SOURCE_SUFFIXES, add_documents, create_project, read_directories, read_path, scan_directory, stored_path,
)
from modules.html_text_extractor import extract_text, extract_text_from_html
from modules.markdown_converter import markdown_to_html


PROJECT_FILE = "project.venice-colorizer-project.json"


def _write(path, text):
    file = QSaveFile(str(path))
    data = text.encode("utf-8")
    if not file.open(QIODevice.WriteOnly) or file.write(data) != len(data) or not file.commit():
        raise OSError(file.errorString())


def save_draft(path, text, *, overwrite=False):
    """Save the original UTF-8 passage as plain text or Markdown, replacing only on request."""
    path = Path(path)
    if path.suffix.lower() not in (".txt", ".md"):
        raise ValueError("Choose a filename ending in .txt or .md.")
    if path.is_symlink():
        raise ValueError("Choose a regular file instead of a symbolic link.")
    if overwrite:
        _write(path, text)
    else:
        document_queue.write_new_file(path, text.encode("utf-8"))


@dataclass(frozen=True)
class ReportStyle:
    """Project typography in points and the background used by both HTML render paths."""

    font_family: str | None = None
    font_size: int | None = None
    background: str = "light"

    def __post_init__(self):
        family = self.font_family
        if family is not None and (not isinstance(family, str) or not family.strip()
                                   or not family.isprintable() or "<" in family or ">" in family):
            raise ValueError("Invalid report font family.")
        if self.font_size is not None and (type(self.font_size) is not int or not 1 <= self.font_size <= 144):
            raise ValueError("Invalid report font size.")
        if self.background not in ("light", "dark"):
            raise ValueError("Invalid report background.")


def colorize_document(title, text, groups, *, markdown=False, include_frequencies=True, style=ReportStyle()):
    """Return the highlighted HTML for plain text or the visible body of a Markdown document."""
    if markdown:
        text = extract_text_from_html(markdown_to_html(text), body_only=True)
    return colorize_text(
        title, text, groups, style.font_family, style.font_size,
        include_frequencies=include_frequencies, background=style.background,
    )["html"]


@dataclass
class ColorizerJob:
    """A source document, its assigned HTML file and the latest conversion state."""

    source: Path
    output: Path
    status: str = "queued"
    error: str = ""
    origin: Path | None = None

    def requeue(self):
        """Schedule a fresh conversion using the same output name."""
        self.status = "queued"
        self.error = ""

    def render(self, groups, *, include_frequencies=True, style=ReportStyle()):
        """Extract readable text and atomically publish a standalone HTML report."""
        if self.source.suffix.lower() in {".html", ".htm"}:
            text = extract_text(self.source, body_only=True)
        else:
            text = self.source.read_text(encoding="utf-8-sig")
        report = colorize_document(
            self.source.name, text, groups, markdown=self.source.suffix.lower() == ".md",
            include_frequencies=include_frequencies, style=style,
        )
        if self.output.parent.is_symlink() or self.output.is_symlink():
            raise ValueError("The output directory and file must be local to the project.")
        self.output.parent.mkdir(exist_ok=True)
        _write(self.output, report)


@dataclass
class ColorizerProject:
    """An ordered document queue with project-specific dictionary and report settings."""

    output_dir: Path
    dictionary_uuid: str = SAMPLE_UUID
    include_frequencies: bool = True
    jobs: list[ColorizerJob] = field(default_factory=list)
    directories: list[Path] = field(default_factory=list)
    source_root: Path | None = None
    style: ReportStyle = field(default_factory=ReportStyle)

    @classmethod
    def create(cls, parent, name, *, copy_sources=False):
        """Create a named project with an output folder and return it and its manifest path."""
        return create_project(cls, parent, name, "html", PROJECT_FILE, copy_sources=copy_sources)

    def add_files(self, files):
        """Queue documents once, keeping shared HTML inputs separate from generated reports."""
        shared = self.output_dir.name == "html"
        if shared:
            reports = {job.output for job in self.jobs}
            files = [path for path in files if self._is_input(Path(path), reports)]
        return add_documents(self, files, ".html", ColorizerJob, exclude_output=True, copy_shared_html=shared)

    def _is_input(self, path, reports):
        path = path.resolve(strict=True)
        if not path.is_relative_to(self.output_dir):
            return True
        if path in reports or path.is_relative_to(self.output_dir / "sources"):
            return False
        if path.suffix.lower() not in {".html", ".htm"} or not path.is_file():
            return False
        # Removing a job leaves its report on disk. Do not feed it back into a saved scan.
        with path.open("rb") as stream:
            header = stream.read(65536)
        return not (b"</h1><h2>Highlighted Text</h2>" in header and b'<pre class="extracted-text">' in header)

    def _scan_exclusion(self, directory):
        # A project-wide scan still skips reports. An explicit scan of the shared HTML
        # folder can pick up exports from other tools, but never the managed input copies.
        if self.output_dir.name == "html" and Path(directory).resolve().is_relative_to(self.output_dir):
            return self.output_dir / "sources"
        return self.output_dir

    def add_directory(self, directory):
        """Remember a recursive scan root and return the number of new documents."""
        return document_queue.add_directory(self, directory, self.add_files, exclude=self._scan_exclusion(directory))

    def rescan_directories(self):
        """Queue new documents in the saved directories using the original scan rules."""
        files = [path for root in self.directories
                 for path in scan_directory(root, exclude=self._scan_exclusion(root))]
        return self.add_files(files)

    def configure(self, dictionary_uuid, include_frequencies, *, rules_changed=False, style=None):
        """Queue all documents again when the dictionary, its rules or report settings change."""
        if style is None:
            style = self.style
        if (rules_changed or dictionary_uuid != self.dictionary_uuid
                or include_frequencies != self.include_frequencies or style != self.style):
            self.dictionary_uuid = dictionary_uuid
            self.include_frequencies = include_frequencies
            self.style = style
            for job in self.jobs:
                job.requeue()

    def save(self, filename, *, new=False):
        """Atomically save the queue and options with their assigned source paths."""
        path = Path(filename).absolute()
        data = {
            "project_type": "venice-colorizer",
            "version": 1,
            "dictionary_uuid": self.dictionary_uuid,
            "include_frequencies": self.include_frequencies,
            "report_style": asdict(self.style),
            "output_dir": self.output_dir.name,
            "copy_sources": self.source_root is not None,
            "directories": [stored_path(folder, path.parent) for folder in self.directories],
            "files": [
                {"source": stored_path(job.source, path.parent), "output": job.output.name,
                 "origin": stored_path(job.origin, path.parent) if job.origin else None,
                 "status": job.status, "error": job.error}
                for job in self.jobs
            ],
        }
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        if new:
            document_queue.write_new_file(path, text.encode("utf-8"))
        else:
            _write(path, text)

    @classmethod
    def load(cls, filename):
        """Validate a project and restore interrupted jobs and missing results as queued."""
        path = Path(filename).resolve(strict=True)
        data = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("project_type") != "venice-colorizer"
                or type(data.get("version")) is not int or data["version"] != 1
                or not isinstance(data.get("files"), list)
                or type(data.get("include_frequencies")) is not bool
                or not isinstance(data.get("dictionary_uuid"), str)
                or str(UUID(data["dictionary_uuid"])) != data["dictionary_uuid"]):
            raise ValueError("Choose a version 1 Text Colorizer project.")
        folder = data.get("output_dir", "output")
        if folder not in ("html", "output"):
            raise ValueError("Invalid Text Colorizer output directory.")
        try:
            style = ReportStyle(**data.get("report_style", {}))
        except TypeError as exc:
            raise ValueError("Invalid report style.") from exc
        project = cls(path.parent / folder, data["dictionary_uuid"], data["include_frequencies"],
                      directories=read_directories(data, path.parent), style=style)
        if project.output_dir.is_symlink():
            raise ValueError("The output directory must be local to the project.")
        if data.get("copy_sources") is True:
            project.source_root = path.parent
        sources = set()
        outputs = set()
        for index, row in enumerate(data["files"], 1):
            if (not isinstance(row, dict) or row.get("status") not in ("queued", "running", "done", "failed")
                    or not isinstance(row.get("error"), str) or not isinstance(row.get("output"), str)):
                raise ValueError(f"Invalid queue entry {index}.")
            source = read_path(row.get("source"), path.parent)
            name = row["output"]
            output = project.output_dir / name
            source_path = source.resolve()
            in_reports = source_path.is_relative_to(project.output_dir) and not (
                folder == "html" and source_path.parent == project.output_dir / "sources"
            )
            if (source.suffix.lower() not in SOURCE_SUFFIXES or source in sources
                    or in_reports
                    or Path(name).name != name or not name.lower().endswith(".html")
                    or "\\" in name or "\0" in name or name.casefold() in outputs
                    or output.is_symlink()):
                raise ValueError(f"Invalid or duplicate input or output for file {index}.")
            sources.add(source)
            outputs.add(name.casefold())
            job = ColorizerJob(source, output, row["status"], row["error"],
                               read_path(row["origin"], path.parent) if row.get("origin") else None)
            if job.status == "running" or (job.status == "done" and not output.is_file()):
                job.requeue()
            project.jobs.append(job)
        return project
