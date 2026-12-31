"""Exercise the offline Text Colorizer queue with local documents and dictionaries."""

import json
from pathlib import Path
import tempfile
import unittest

from modules.colorizer import DEFAULT_DICTIONARY, load_config
from modules.colorizer_project import ColorizerProject, ReportStyle


class ColorizerProjectTests(unittest.TestCase):
    """Verify document discovery, HTML rendering and queue recovery."""

    def setUp(self):
        """Create a project with nested sources and a pre-existing output."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project, self.path = ColorizerProject.create(directory.name, "Reports")
        self.root = self.path.parent
        self.groups = load_config(DEFAULT_DICTIONARY)
        (self.root / "notes").mkdir()
        (self.root / "chapter.md").write_text("# Ready\n\n**Color**", encoding="utf-8")
        (self.root / "notes/chapter.TXT").write_text("Ready <style> & color", encoding="utf-8")
        (self.root / "notes/summary.html").write_text(
            "<title>Missing</title><h1>Ready</h1><script>error</script><p>Color</p>", encoding="utf-8")
        (self.root / "ignore.json").write_text("{}")
        (self.project.output_dir / "chapter.html").write_text("Existing")

    def test_html_source_copy_is_separate_from_report(self):
        """Keep the HTML input readable after a save and reopen."""
        project, path = ColorizerProject.create(self.root, "Portable", copy_sources=True)
        source = self.root / "notes/summary.html"
        self.assertEqual(project.add_files([source]), 1)
        project.save(path)
        restored = ColorizerProject.load(path)
        job = restored.jobs[0]
        self.assertEqual(job.source, path.parent / "html/sources/summary.html")
        self.assertEqual(job.source.read_bytes(), source.read_bytes())
        self.assertEqual(job.output, path.parent / "html/summary.html")

    def test_mixed_documents_and_rescan(self):
        """Keep sources and prior results safe when scanning a project more than once."""
        self.assertEqual(self.project.add_directory(self.root), 3)
        self.assertEqual([job.output.name for job in self.project.jobs],
                         ["chapter-2.html", "chapter-3.html", "summary.html"])
        for job in self.project.jobs:
            job.render(self.groups)
            result = job.output.read_text(encoding="utf-8")
            self.assertIn('class="match-positive-0">Ready</span>', result)
            self.assertIn("Matched Word Frequencies", result)
            self.assertNotIn("**Color**", result)
            self.assertNotIn("<script>", result)
            self.assertNotIn("Missing", result)
        self.assertIn("&lt;", self.project.jobs[1].output.read_text())
        self.assertEqual(self.project.add_directory(self.root), 0)
        self.assertEqual(self.project.add_files([self.project.jobs[0].output]), 0)
        self.assertEqual((self.project.output_dir / "chapter.html").read_text(), "Existing")

    def test_explicit_shared_html_directory_keeps_sources_and_reports_separate(self):
        """Import shared HTML exports once, including nested files, and rescan after reopening."""
        project, path = ColorizerProject.create(self.root, "Shared", copy_sources=True)
        html = project.output_dir
        (html / "nested").mkdir()
        first = html / "chapter.html"
        second = html / "nested" / "chapter.HTM"
        for source in (first, second):
            source.write_text("<p>Ready</p>", encoding="utf-8")
        self.assertEqual(project.add_directory(path.parent), 0)
        self.assertEqual(project.add_directory(html), 2)
        self.assertEqual(project.add_files([first, second]), 0)
        self.assertEqual([job.origin for job in project.jobs], [first, second])
        self.assertEqual(len({job.source for job in project.jobs}), 2)
        for job in project.jobs:
            self.assertEqual(job.source.parent, html / "sources")
            self.assertNotIn(job.output, (first, second))
            job.render(self.groups, include_frequencies=False)
        self.assertEqual(first.read_text(), "<p>Ready</p>")
        self.assertEqual(second.read_text(), "<p>Ready</p>")
        project.save(path)
        restored = ColorizerProject.load(path)
        self.assertEqual(restored.rescan_directories(), 0)
        (html / "new.HTML").write_text("<p>Color</p>", encoding="utf-8")
        self.assertEqual(restored.rescan_directories(), 1)
        self.assertEqual(restored.rescan_directories(), 0)
        removed = restored.jobs.pop(0)
        self.assertTrue(removed.output.is_file())
        self.assertEqual(restored.rescan_directories(), 1)
        self.assertEqual(restored.jobs[-1].origin, first)

    def test_reopen_and_requeue(self):
        """Restore running and missing reports and preserve results after a failed retry."""
        self.project.add_directory(self.root)
        first, second, third = self.project.jobs
        first.render(self.groups)
        first.status = third.status = "done"
        second.status = "running"
        self.project.save(self.path)
        moved = self.root.rename(self.root.parent / "Renamed")
        restored = ColorizerProject.load(moved / self.path.name)
        self.assertEqual(restored.directories, [moved])
        self.assertEqual([job.status for job in restored.jobs], ["done", "queued", "queued"])
        restored.configure(restored.dictionary_uuid, False)
        job = restored.jobs[0]
        self.assertEqual(job.status, "queued")
        job.render(self.groups, include_frequencies=False)
        previous = job.output.read_text()
        self.assertNotIn("Matched Word Frequencies", previous)
        job.source.unlink()
        with self.assertRaises(FileNotFoundError):
            job.render(self.groups)
        self.assertEqual(job.output.read_text(), previous)

    def test_report_style_defaults_and_validation(self):
        """Keep version 1 reports readable and reject malformed or unsafe style values."""
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data.pop("report_style")
        self.path.write_text(json.dumps(data), encoding="utf-8")
        restored = ColorizerProject.load(self.path)
        self.assertEqual(restored.style, ReportStyle())
        restored.add_files([self.root / "chapter.md"])
        job = restored.jobs[0]
        job.render(self.groups, style=restored.style)
        html = job.output.read_text(encoding="utf-8")
        self.assertIn("font-family: Helvetica, Arial, sans-serif;", html)
        self.assertIn("font-size: 12pt;", html)
        self.assertIn("font-size: 18pt;", html)
        self.assertIn("background: #ffffff;", html)
        for invalid in (None, {"font_family": "</style>"}, {"font_size": True},
                        {"font_size": 200}, {"background": "unknown"}):
            data["report_style"] = invalid
            self.path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                ColorizerProject.load(self.path)

    def test_invalid_outputs(self):
        """Reject a manifest that targets files outside the project's output directory."""
        self.project.add_directory(self.root)
        self.project.save(self.path)
        data = json.loads(self.path.read_text())
        for name in ("../summary.html", "chapter-3.html", "chapter.txt"):
            data["files"][0]["output"] = name
            self.path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                ColorizerProject.load(self.path)
