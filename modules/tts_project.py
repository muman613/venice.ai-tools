"""Manage a persistent, ordered narration queue for the Text to Speech app."""

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile

from modules import document_queue
from modules.report_style import ReportStyle
from modules.document_queue import (
    SOURCE_SUFFIXES, add_documents, create_project, read_directories, read_path, scan_directory, stored_path,
)


PROJECT_FILE = "project.venice-tts-project.json"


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
    origin: Path | None = None


@dataclass
class TtsProject:
    """A queue with one output directory and a stable MP3 filename for each document."""

    output_dir: Path | None = None
    jobs: list[SpeechJob] = field(default_factory=list)
    directories: list[Path] = field(default_factory=list)
    source_root: Path | None = None
    preview_style: ReportStyle = field(default_factory=ReportStyle)

    @classmethod
    def create(cls, parent, name, *, copy_sources=False):
        """Create a named folder and empty manifest, returning the project and JSON path."""
        return create_project(cls, parent, name, "audio", PROJECT_FILE, copy_sources=copy_sources)

    def add_files(self, files, *, model, voice, response_format, review_html):
        """Append new documents once, reserving unique output names across the queue."""
        def make_job(source, output):
            return SpeechJob(source, output, model, voice, response_format, review_html)

        return add_documents(self, files, ".mp3", make_job)

    def add_directory(self, directory, *, model, voice, response_format, review_html):
        """Import the folder's current documents recursively and remember the selected root."""
        def add_files(files):
            return self.add_files(files, model=model, voice=voice,
                                  response_format=response_format, review_html=review_html)

        return document_queue.add_directory(self, directory, add_files, exclude=self.output_dir if self.source_root else None)

    def save(self, filename, *, new=False):
        """Atomically replace the versioned JSON manifest without embedding source text."""
        path = Path(filename).absolute()
        root = path.parent
        data = {
            "project_type": "venice-tts",
            "version": 1,
            "preview_style": asdict(self.preview_style),
            "output_dir": stored_path(self.output_dir, root) if self.output_dir else None,
            "copy_sources": self.source_root is not None,
            "directories": [stored_path(folder, root) for folder in self.directories],
            "files": [
                {
                    "source": stored_path(job.source, root),
                    "origin": stored_path(job.origin, root) if job.origin else None,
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
        if new:
            document_queue.write_new_file(path, encoded)
            return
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
        project = cls(read_path(directory, path.parent) if directory is not None else None,
                      directories=read_directories(data, path.parent),
                      preview_style=ReportStyle.from_dict(data.get("preview_style", {})))
        if data.get("copy_sources") is True:
            project.source_root = path.parent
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
            source = read_path(row["source"], path.parent)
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
                                          status, row.get("error", ""),
                                          read_path(row["origin"], path.parent) if row.get("origin") else None))
        return project
