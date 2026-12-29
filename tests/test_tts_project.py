"""Verify persistent narration queues with local documents and no service calls."""

import json
from pathlib import Path
import tempfile
import unittest

from modules.tts_project import TtsProject, scan_directory


class TtsProjectTests(unittest.TestCase):
    """Exercise directory imports, project relocation and manifest validation."""

    def setUp(self):
        """Create a project and a nested source tree with colliding stems."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project, self.path = TtsProject.create(self.root, "Narration")
        self.source = self.path.parent / "text"
        (self.source / "sub").mkdir(parents=True)
        for name in ("chapter.md", "sub/chapter.TXT", "sub/notes.htm", "skip.png"):
            (self.source / name).write_text("A document", encoding="utf-8")
        self.settings = dict(model="tts-kokoro", voice="af_sky", response_format="mp3", review_html=False)

    def test_imported_documents_survive_a_move_and_do_not_duplicate_on_rescan(self):
        """Keep independent copies of same-named documents while deduplicating scan roots."""
        project, manifest = TtsProject.create(self.root, "Portable", copy_sources=True)
        source = self.root / "sources"
        for folder in ("first", "second"):
            document = source / folder / "chapter.md"
            document.parent.mkdir(parents=True)
            document.write_text("Same text", encoding="utf-8")
        self.assertEqual(project.add_directory(source, **self.settings), 2)
        project.save(manifest)
        saved = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(saved["output_dir"], "audio")
        self.assertEqual(saved["files"][0]["source"], "documents/chapter.md")
        self.assertEqual(saved["files"][0]["output"], "chapter.mp3")
        moved = self.root / "moved"
        manifest.parent.rename(moved)
        restored = TtsProject.load(moved / manifest.name)
        self.assertEqual(restored.add_directory(source, **self.settings), 0)
        self.assertEqual([job.source.name for job in restored.jobs], ["chapter.md", "chapter-2.md"])
        for job in restored.jobs:
            self.assertEqual(job.source.parent, moved / "documents")
            job.origin.unlink()
            self.assertEqual(job.source.read_text(), "Same text")

    def test_recursive_import_and_round_trip(self):
        """Keep file order, unique destinations and per-file settings across a move."""
        files = scan_directory(self.source)
        self.assertEqual(len(files), 3)
        self.assertEqual(self.project.add_directory(self.source, **self.settings), 3)
        self.assertEqual(self.project.add_files(files[:1], **self.settings), 0)
        first, second, third = self.project.jobs
        self.assertEqual(first.output.name, "chapter.mp3")
        self.assertEqual(second.output.name, "chapter-2.mp3")
        second.model = "tts-chatterbox-hd"
        second.voice = "Vicky"
        second.response_format = "wav"
        first.status = "done"
        first.output.write_bytes(b"fixture")
        second.status = "running"
        third.status = "failed"
        third.error = "Retry"
        self.project.save(self.path)
        moved = self.path.parent.rename(self.root / "Renamed")
        restored = TtsProject.load(moved / self.path.name)
        self.assertEqual(restored.directories, [moved / "text"])
        a, b, c = restored.jobs
        self.assertEqual(a.status, "done")
        self.assertEqual(a.output, moved / "audio/chapter.mp3")
        self.assertEqual(b.source, moved / "text/sub/chapter.TXT")
        self.assertEqual((b.status, b.model, b.voice, b.response_format),
                         ("queued", "tts-chatterbox-hd", "Vicky", "wav"))
        self.assertEqual((c.status, c.error), ("failed", "Retry"))

    def test_missing_sources_and_existing_outputs(self):
        """Retain missing documents and reserve existing output names."""
        (self.project.output_dir / "chapter.mp3").write_bytes(b"previous")
        source = self.source / "chapter.md"
        self.project.add_files([source], **self.settings)
        self.project.save(self.path)
        source.unlink()
        job = TtsProject.load(self.path).jobs[0]
        self.assertEqual(job.source, source)
        self.assertEqual(job.output.name, "chapter-2.mp3")

    def test_invalid_manifest(self):
        """Reject foreign projects, duplicate outputs and paths outside the output folder."""
        self.project.add_files(scan_directory(self.source), **self.settings)
        self.project.save(self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        for name in ("../outside.mp3", data["files"][1]["output"]):
            data["files"][0]["output"] = name
            self.path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                TtsProject.load(self.path)
        self.path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            TtsProject.load(self.path)
