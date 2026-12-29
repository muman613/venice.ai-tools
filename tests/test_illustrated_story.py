"""Verify local story sizing, PDF text wrapping and failed-preview recovery."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QSize
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication

from modules.colorizer import compile_config
from modules.illustrated_story import image_size, render_story
from modules.illustrated_story_project import IllustratedStoryProject


class IllustratedStoryTests(unittest.TestCase):
    """Check the rendered pages using a solid illustration with known bounds."""

    @classmethod
    def setUpClass(cls):
        """Provide a Qt application for rendering PDF pages."""
        cls.app = QApplication.instance() or QApplication([])

    def test_fit(self):
        """Preserve aspect ratio for plain images, single dimensions and bounding boxes."""
        available = (500, 700)
        self.assertEqual(image_size((800, 400), available), (500, 250))
        self.assertEqual(image_size((200, 100), available), (150, 75))
        self.assertEqual(image_size((200, 100), available, width="40%"), (200, 100))
        self.assertEqual(image_size((200, 100), available, height="1in"), (144, 72))
        self.assertEqual(image_size((200, 100), available, "40%", "80pt"), (160, 80))
        with self.assertRaises(ValueError):
            image_size((200, 100), available, width="-2in")

    def test_heading_alignment(self):
        """Check PDF positions, default alignment and filtering of unsupported attributes."""
        headings = (
            "# **Harbor**",
            '## **Harbor** {align="left"}',
            '### **Harbor** {align="center"}',
            '###### **Harbor** {align="right"}',
            '## **Harbor** {align="invalid" style="text-align:right"}',
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "story.pdf"
            render_story(root / "story.md", output, markdown_text="\n\n---\n\n".join(headings))
            pdf = QPdfDocument()
            self.assertEqual(pdf.load(str(output)), QPdfDocument.Error.None_)
            self.assertEqual(pdf.pageCount(), len(headings))
            selections = [pdf.getAllText(page) for page in range(pdf.pageCount())]
            pdf.close()
            self.assertTrue(all(selection.text().strip() == "Harbor" for selection in selections))
            default, left, center, right, invalid = [selection.boundingRectangle() for selection in selections]
            self.assertAlmostEqual(default.left(), 48, delta=4)
            self.assertAlmostEqual(left.left(), 48, delta=4)
            self.assertAlmostEqual(center.center().x(), 306, delta=4)
            self.assertAlmostEqual(right.right(), 564, delta=4)
            self.assertEqual(invalid, left)

    def test_colorized_story(self):
        """Color a phrase across emphasis beside an illustration, preserving code and layout."""
        groups = compile_config({"groups": [{
            "name": "Water", "patterns": ["blue boat"], "style": {"color": "#0000ff"},
        }]})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGB", (160, 120), "red").save(root / "blue boat.png")
            source = root / "story.md"
            text = ('# Blue boat {align="center"}\n\n'
                    '![blue boat](blue%20boat.png){width="160pt" align="left" wrap="true"}\n\n'
                    'The **blue** boat & the tide.\n\n`blue boat`')
            source.write_text(text, encoding="utf-8")
            output = root / "story.pdf"
            render_story(source, output, groups=groups)
            pdf = QPdfDocument()
            self.assertEqual(pdf.load(str(output)), QPdfDocument.Error.None_)
            page = pdf.render(0, QSize(612, 792))
            self.assertEqual(pdf.getAllText(0).text().split(),
                             "Blue boat The blue boat & the tide. blue boat".split())
            pdf.close()
            self.assertEqual(page.pixelColor(100, 120).name(), "#ff0000")
            blue = [(x, y) for y in range(48, 180) for x in range(220, 390)
                    if page.pixelColor(x, y).red() < 100 and page.pixelColor(x, y).blue() > 200]
            self.assertTrue(any(y < 80 for x, y in blue))
            self.assertTrue(any(y >= 80 for x, y in blue))
            self.assertLess(max(y for x, y in blue), 115)
            self.assertEqual(source.read_text(encoding="utf-8"), text)

    def test_wrapping(self):
        """Text must occupy the space beside and below the image without crossing it."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGB", (160, 120), "red").save(root / "red.png")
            source = root / "story.md"
            output = root / "story.pdf"
            for align in ("left", "right"):
                with self.subTest(align=align):
                    source.write_text(
                        f'![Red](red.png){{width="160pt" align="{align}" wrap="true"}}\n\n'
                        + "The light moved across the water. " * 30, encoding="utf-8")
                    render_story(source, output)
                    pdf = QPdfDocument()
                    self.assertEqual(pdf.load(str(output)), QPdfDocument.Error.None_)
                    page = pdf.render(0, QSize(612, 792))
                    pdf.close()
                    # At 72 dpi the image starts at the 48 pt margin.
                    x = 48 if align == "left" else 404
                    self.assertTrue(all(page.pixelColor(i, j).red() > 240
                                        for i in range(x + 2, x + 158) for j in range(50, 166)))
                    self.assertTrue(any(page.pixelColor(i, j).red() < 100
                                        for i in range(230, 380) for j in range(48, 160)))
                    self.assertTrue(any(page.pixelColor(i, j).red() < 100
                                        for i in range(x, x + 160) for j in range(180, 250)))

    def test_invalid_image(self):
        """Missing or remote illustrations leave an existing PDF intact."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "story.md"
            output = root / "story.pdf"
            output.write_bytes(b"previous export")
            for path in ("missing.png", "https://example.org/image.png"):
                source.write_text(f"![Image]({path})", encoding="utf-8")
                with self.assertRaises(ValueError):
                    render_story(source, output)
                self.assertEqual(output.read_bytes(), b"previous export")


class IllustratedStoryProjectTests(unittest.TestCase):
    """Exercise project movement, name collisions and recovery with local assets."""

    def test_shared_folder_with_legacy_image_project(self):
        """Keep the existing image manifest and find the story after a folder rename."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Story"
            root.mkdir()
            image = root / "Story.json"
            image.write_text(json.dumps({"version": 1, "output_dir": "images", "filename_prefix": "boat"}))
            original = image.read_bytes()
            story = IllustratedStoryProject.create(directory, root.name)
            self.assertNotEqual(story.file, image)
            story.save("A small boat")
            self.assertEqual(image.read_bytes(), original)
            with self.assertRaises(FileExistsError):
                IllustratedStoryProject.create(directory, root.name)
            moved = root.rename(root.with_name("Moved"))
            self.assertEqual(IllustratedStoryProject.load(moved).draft.read_text(), "A small boat")
            self.assertEqual((moved / image.name).read_bytes(), original)

    def test_legacy_project_keeps_original_layout(self):
        """Open and edit a version 1 project without moving any files."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Story"
            (root / "input").mkdir(parents=True)
            (root / "images").mkdir()
            (root / "input/Story.md").write_text("Original")
            (root / "notes.json").write_text("{}")
            file = root / "project.venice-illustrated-story-project.json"
            file.write_text(json.dumps({
                "project_type": "venice-illustrated-story", "version": 1, "name": "Story",
                "draft": "input/Story.md", "inputs": [], "images": [],
            }))
            project = IllustratedStoryProject.load(root)
            self.assertEqual(project.file, file)
            source = Path(directory) / "keeper.md"
            source.write_text("New text")
            project.import_markdown(source, "Original")
            reopened = IllustratedStoryProject.load(root)
            self.assertEqual(reopened.inputs, ["input/keeper.md"])
            self.assertEqual(reopened.draft.read_text(), "Original\n\nNew text")
            self.assertFalse((root / "Story.json").exists())

    def test_version_two_keeps_text_and_output_folders(self):
        """Keep the layout of stories created before the six resource folders."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Story"
            root.mkdir()
            for folder in ("text", "images", "videos", "audio", "output"):
                (root / folder).mkdir()
            (root / "text/Story.md").write_text("Original")
            (root / "Story.json").write_text(json.dumps({
                "project_type": "venice-illustrated-story", "version": 2, "name": "Story",
                "draft": "text/Story.md", "inputs": [], "images": [],
            }))
            project = IllustratedStoryProject.load(root)
            project.save("New draft")
            reopened = IllustratedStoryProject.load(root)
            self.assertEqual(reopened.draft.read_text(), "New draft")
            self.assertEqual(reopened.output_dir, root / "output")
            self.assertFalse((root / "markdown").exists())

    def test_import_and_reopen(self):
        """A relocated project restores the draft and renders its images independently."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = IllustratedStoryProject.create(root, "Harbor Light")
            self.assertEqual(project.file, project.root / "Harbor Light.json")
            self.assertEqual(project.output_dir, project.root / "text")
            for folder in ("video", "audio", "images", "markdown", "html", "text"):
                self.assertTrue((project.root / folder).is_dir())
            source = root / "Harbor Light.md"
            original = '# Story {align="center"}\n\n![Boat](boat.png){width="40%" align="left" wrap="true"}\n\nThe tide.'
            source.write_text(original, encoding="utf-8")
            image = root / "boat.png"
            Image.new("RGB", (100, 100), "red").save(image)
            text = project.import_markdown(source, "")
            self.assertEqual(source.read_text(), original)
            self.assertEqual((project.root / "images/boat.png").read_bytes(), image.read_bytes())
            self.assertEqual((project.root / "markdown/Harbor Light-2.md").read_text(), original)
            self.assertEqual(text, original.replace("boat.png", "../images/boat.png"))
            Image.new("RGB", (100, 100), "blue").save(image)
            reference = project.add_image(image, height="2in")
            self.assertEqual(reference, '![boat-2](../images/boat-2.png){height="2in"}')
            self.assertEqual((project.root / "images/boat-2.png").read_bytes(), image.read_bytes())
            self.assertNotEqual((project.root / "images/boat.png").read_bytes(), image.read_bytes())
            self.assertFalse(image.samefile(project.root / "images/boat-2.png"))
            project.save(text + "\n\n" + reference)
            data = json.loads(project.file.read_bytes())
            self.assertEqual(data["inputs"], ["markdown/Harbor Light-2.md"])
            self.assertEqual(data["images"], ["images/boat.png", "images/boat-2.png"])
            self.assertEqual(data["draft"], "markdown/Harbor Light.md")
            moved = project.root.rename(root / "moved")
            reopened = IllustratedStoryProject.load(moved)
            self.assertEqual(reopened.draft.read_text(), text + "\n\n" + reference)
            render_story(reopened.draft, root / "story.pdf")
            self.assertTrue((root / "story.pdf").is_file())

    def test_import_failure_preserves_originals(self):
        """A failed manifest write leaves the original input, image and previous draft intact."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = IllustratedStoryProject.create(root, "Story")
            project.save("Earlier text")
            source = root / "new.md"
            source.write_text("![Boat](boat.png)", encoding="utf-8")
            image = root / "boat.png"
            Image.new("RGB", (100, 100)).save(image)
            with patch.object(project, "_save_manifest", side_effect=OSError("Write failed")):
                with self.assertRaises(OSError):
                    project.import_markdown(source, "Earlier text")
            self.assertEqual(project.draft.read_text(), "Earlier text")
            self.assertTrue(source.exists())
            self.assertTrue(image.exists())
            self.assertEqual(project.inputs, [])
            self.assertEqual(project.images, [])
            self.assertEqual(list((project.root / "images").iterdir()), [])
            self.assertEqual(list((project.root / "markdown").iterdir()), [project.draft])
            project.import_markdown(source, "Earlier text")
            self.assertTrue(project.draft.read_text().startswith("Earlier text\n\n"))

    def test_stale_project_and_invalid_paths(self):
        """Reject external manifest paths and protect another window's saved draft."""
        with tempfile.TemporaryDirectory() as directory:
            project = IllustratedStoryProject.create(directory, "Story")
            stale = IllustratedStoryProject.load(project.root)
            project.save("New text")
            with self.assertRaises(OSError):
                stale.save("Old text")
            self.assertEqual(project.draft.read_text(), "New text")
            data = json.loads(project.file.read_bytes())
            data["images"] = ["images/../other.png"]
            project.file.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                IllustratedStoryProject.load(project.root)
