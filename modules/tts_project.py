"""Manage a persistent, ordered narration queue for the Text to Speech app."""

from dataclasses import dataclass, field
import json
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile

from modules import document_queue
from modules import shared_project as shared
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
    _production: Path | None = field(default=None, init=False, repr=False)
    _section: dict | None = field(default=None, init=False, repr=False)

    @property
    def in_production(self):
        """Return whether this queue uses a production's fixed output directory."""
        return self._production is not None

    @classmethod
    def create(cls, parent, name, *, copy_sources=False):
        """Create a named folder and empty manifest, returning the project and JSON path."""
        return create_project(cls, parent, name, "audio", PROJECT_FILE, copy_sources=copy_sources)

    def add_files(self, files, *, model, voice, response_format, review_html):
        """Reuse production resources and copy external inputs into the production."""
        def import_source(source):
            from modules.video_project import import_project_asset

            folder = shared.output_directory(self._production, shared.SPEECH).parent / "documents"
            if folder.resolve() != folder:
                raise ValueError("The production's documents folder must be local.")
            return import_project_asset(source, folder, reuse=False)

        def make_job(source, output):
            if self._production and not source.is_relative_to(self._production.parent):
                return SpeechJob(import_source(source), output, model, voice, response_format,
                                 review_html, origin=source)
            return SpeechJob(source, output, model, voice, response_format, review_html)

        return add_documents(self, files, ".mp3", make_job, exclude_output=self.in_production)

    def add_directory(self, directory, *, model, voice, response_format, review_html):
        """Remember a recursive scan root and assign the supplied settings to new documents."""
        def add_files(files):
            return self.add_files(files, model=model, voice=voice,
                                  response_format=response_format, review_html=review_html)

        return document_queue.add_directory(self, directory, add_files,
                                            exclude=self.output_dir if self.in_production or self.source_root else None)

    def save(self, filename, *, new=False):
        """Atomically replace the versioned JSON manifest without embedding source text."""
        path = shared.manifest_path(filename)
        root = path.parent
        data = {
            "project_type": "venice-tts",
            "version": 1,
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
        if self._production and path == self._production:
            with shared.locked_manifest(path) as manifest:
                if self.output_dir != shared.output_directory(path, shared.SPEECH):
                    raise ValueError("Use the production's tts/audio directory.")
                section = shared.update_section(manifest, shared.SPEECH, self._section, data)
                for job in self.jobs:
                    if job.output.is_symlink():
                        raise ValueError("The narration output cannot be a symbolic link.")
                    if job.status == "done":
                        shared.register_output(manifest, path, shared.SPEECH, job.output,
                                               stored_path(job.source, root))
            self._section = section
            return
        if path.name == shared.PROJECT_FILE:
            raise ValueError("Open the production before saving its narration queue.")
        encoded = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if new:
            document_queue.write_new_file(path, encoded)
            return
        file = QSaveFile(str(path))
        if not file.open(QIODevice.WriteOnly) or file.write(encoded) != len(encoded) or not file.commit():
            raise OSError(file.errorString())
        self._production = None
        self._section = None

    @classmethod
    def load(cls, filename):
        """Validate a manifest before returning its queue, retaining missing source entries."""
        path = shared.manifest_path(filename)
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("project_type") == shared.PROJECT_TYPE:
            manifest = shared.read_manifest(path)
            section = manifest["apps"].get(shared.SPEECH)
            output = shared.output_directory(path, shared.SPEECH)
            project = cls._restore(path, section) if section is not None else cls(output)
            if project.output_dir != output or any(job.output.is_symlink() for job in project.jobs):
                raise ValueError("Invalid production narration directory.")
            project._production = path
            project._section = section
            return project
        return cls._restore(path, data)

    @classmethod
    def _restore(cls, path, data):
        if (not isinstance(data, dict) or data.get("project_type") != "venice-tts"
                or type(data.get("version")) is not int or data["version"] != 1
                or not isinstance(data.get("files"), list)):
            raise ValueError("Choose a version 1 Text to Speech project JSON file.")
        directory = data.get("output_dir")
        project = cls(read_path(directory, path.parent) if directory is not None else None,
                      directories=read_directories(data, path.parent))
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
