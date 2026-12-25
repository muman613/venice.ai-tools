"""Manage a persistent, ordered narration queue for the Text to Speech app."""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile


PROJECT_FILE = "project.venice-tts-project.json"
SOURCE_SUFFIXES = {".txt", ".md", ".html", ".htm"}


@dataclass
class SpeechJob:
    """One source document, its narration settings, and its assigned MP3."""

    source: Path
    output: Path
    model: str
    voice: str
    response_format: str
    review_html: bool
    status: str = "queued"
    error: str = ""


def scan_directory(directory):
    """Return supported documents in relative path order without following links."""
    root = Path(directory).resolve(strict=True)
    files = []

    def report_error(error):
        raise error

    for folder, _, names in os.walk(root, onerror=report_error):
        for name in names:
            path = Path(folder) / name
            if path.suffix.lower() in SOURCE_SUFFIXES and not path.is_symlink() and path.is_file():
                files.append(path)
    return sorted(files, key=lambda path: (str(path).casefold(), str(path)))


def _stored_path(path, root):
    # Paths inside the project move with it. External documents keep their original locations.
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def _read_path(value, root):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError("Invalid project path.")
    path = Path(value)
    if not path.is_absolute() and ".." in path.parts:
        raise ValueError("Relative paths must stay inside the project folder.")
    return root / path


@dataclass
class TtsProject:
    """A queue with one output directory and a stable MP3 filename for each document."""

    output_dir: Path | None = None
    jobs: list[SpeechJob] = field(default_factory=list)

    @classmethod
    def create(cls, parent, name):
        """Create a named folder and empty manifest, returning the project and JSON path."""
        name = name.strip()
        if not name or not name.isprintable() or name in (".", "..") or "/" in name or "\\" in name:
            raise ValueError("Enter a project name without directory separators.")
        root = Path(parent).resolve(strict=True) / name
        root.mkdir()
        project = cls(root / "audio")
        try:
            project.output_dir.mkdir()
            project.save(root / PROJECT_FILE)
        except (OSError, ValueError):
            if project.output_dir.is_dir():
                project.output_dir.rmdir()
            root.rmdir()
            raise
        return project, root / PROJECT_FILE

    def add_files(self, files, *, model, voice, response_format, review_html):
        """Append new documents once, reserving unique output names across the queue."""
        sources = {job.source for job in self.jobs}
        added = []
        for filename in files:
            source = Path(filename).resolve(strict=True)
            if source in sources or not source.is_file() or source.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            sources.add(source)
            added.append(source)
        if not added:
            return 0
        if self.output_dir is None:
            self.output_dir = added[0].parent
        reserved = {job.output.name.casefold() for job in self.jobs}
        if self.output_dir.is_dir():
            reserved.update(path.name.casefold() for path in self.output_dir.iterdir())
        for source in added:
            name = f"{source.stem}.mp3"
            number = 2
            while name.casefold() in reserved:
                name = f"{source.stem}-{number}.mp3"
                number += 1
            reserved.add(name.casefold())
            self.jobs.append(SpeechJob(source, self.output_dir / name, model, voice,
                                       response_format, review_html))
        return len(added)

    def save(self, filename):
        """Atomically replace the versioned JSON manifest without embedding source text."""
        path = Path(filename).absolute()
        root = path.parent
        data = {
            "project_type": "venice-tts",
            "version": 1,
            "output_dir": _stored_path(self.output_dir, root) if self.output_dir else None,
            "files": [
                {
                    "source": _stored_path(job.source, root),
                    "output": job.output.name,
                    "model": job.model,
                    "voice": job.voice,
                    "response_format": job.response_format,
                    "review_html": job.review_html,
                    "status": job.status,
                    "error": job.error,
                }
                for job in self.jobs
            ],
        }
        encoded = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        file = QSaveFile(str(path))
        if not file.open(QIODevice.WriteOnly) or file.write(encoded) != len(encoded) or not file.commit():
            raise OSError(file.errorString())

    @classmethod
    def load(cls, filename):
        """Validate a manifest before returning its queue, retaining missing source entries."""
        path = Path(filename).absolute()
        data = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("project_type") != "venice-tts"
                or type(data.get("version")) is not int or data["version"] != 1
                or not isinstance(data.get("files"), list)):
            raise ValueError("Choose a version 1 Text to Speech project JSON file.")
        directory = data.get("output_dir")
        project = cls(_read_path(directory, path.parent) if directory is not None else None)
        sources = set()
        outputs = set()
        for index, row in enumerate(data["files"], 1):
            if (not project.output_dir or not isinstance(row, dict)
                    or any(not isinstance(row.get(key), str) or not row[key].strip()
                           for key in ("source", "output", "model", "voice"))
                    or row.get("response_format") not in ("mp3", "wav")
                    or type(row.get("review_html")) is not bool
                    or row.get("status") not in ("queued", "running", "done", "failed")
                    or not isinstance(row.get("error", ""), str)):
                raise ValueError(f"Invalid narration settings for file {index}.")
            source = _read_path(row["source"], path.parent)
            name = row["output"]
            if (source.suffix.lower() not in SOURCE_SUFFIXES or source in sources
                    or Path(name).name != name or not name.lower().endswith(".mp3")
                    or "\\" in name or "\0" in name or name.casefold() in outputs):
                raise ValueError(f"Invalid or duplicate input or output for file {index}.")
            sources.add(source)
            outputs.add(name.casefold())
            output = project.output_dir / name
            status = row["status"]
            if status == "running" or (status == "done" and not output.is_file()):
                status = "queued"
            project.jobs.append(SpeechJob(source, output, row["model"], row["voice"],
                                          row["response_format"], row["review_html"],
                                          status, row.get("error", "")))
        return project
