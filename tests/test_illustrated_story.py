"""Verify local story sizing, PDF text wrapping and failed-preview recovery."""

from pathlib import Path
import tempfile
import unittest

from PIL import Image
from PySide6.QtCore import QSize
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication

from modules.illustrated_story import image_size, render_story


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
