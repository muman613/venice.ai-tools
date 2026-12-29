"""Check offline recovery and file allocation for Story Writer projects."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from modules.document_queue import write_new_file
from modules.story_project import ChatEntry, StoryProject


class StoryProjectTests(unittest.TestCase):
    """Exercise project saves independently of the Venice service."""

    def test_retry_preserves_existing_files_and_original_format_choices(self):
        """Recover a missing HTML file after a partial save without repeating a request."""
        with tempfile.TemporaryDirectory() as directory:
            project = StoryProject.create(directory, "Harbor")
            output = project.output_dir
            html = project.root / "html"
            (html / "Harbor-1.html").write_text("Existing file")
            self.assertEqual(project.formats, ("md", "html"))
            project.entries.append(ChatEntry("10:00", "Unanswered"))
            project.save()
            project.entries.append(ChatEntry("10:01", "Begin", "First draft"))

            def fail_html(path, data):
                if path.suffix == ".html":
                    raise OSError("disk full")
                write_new_file(path, data)

            with patch("modules.story_project.write_new_file", side_effect=fail_html):
                with self.assertRaisesRegex(OSError, "disk full"):
                    project.save(render_html=str)
            restored = StoryProject.load(project.root)
            self.assertEqual(restored.entries[0].prompt, "Unanswered")
            self.assertEqual(len(restored.history), 1)
            self.assertEqual(restored.history[0].number, 2)
            self.assertTrue((output / "Harbor-2.md").is_file())
            restored.formats = ("md",)
            restored.save(render_html=lambda text: f"<p>{text}</p>")
            self.assertEqual((html / "Harbor-1.html").read_text(), "Existing file")
            self.assertEqual((output / "Harbor-2.md").read_text(), "First draft")
            self.assertEqual((html / "Harbor-2.html").read_text(), "<p>First draft</p>")

    def test_relocated_project_and_concurrent_edits(self):
        """Keep the default export folder portable and reject stale manifest writes."""
        with tempfile.TemporaryDirectory() as directory:
            project = StoryProject.create(directory, "Harbor")
            moved = project.root.rename(Path(directory) / "Moved")
            first = StoryProject.load(moved)
            second = StoryProject.load(moved)
            self.assertEqual(first.export_directory, moved / "markdown")
            first.draft = "New draft"
            first.save()
            second.draft = "Old draft"
            with self.assertRaisesRegex(OSError, "another window"):
                second.save()
            self.assertEqual(StoryProject.load(moved).draft, "New draft")
