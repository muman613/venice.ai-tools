"""Verify read-only catalog browsing with local SQLite databases and image fixtures."""

from dataclasses import replace
import hashlib
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from modules import image_catalog, image_catalog_browser_gui


class ImageCatalogBrowserTests(unittest.TestCase):
    """Exercise catalog linking and browser controls without a Venice account."""

    def setUp(self):
        """Save two described images using the real Directory Catalog writer."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "Photos #1"
        self.root.mkdir()
        suggestions = []
        for original, filename, color, description in (
            ("IMG_001.png", "blue-lake.png", "steelblue", "A blue lake at dawn."),
            ("IMG_002.png", "orange-hills.png", "orange", "Orange hills in the afternoon."),
        ):
            source = self.root / original
            Image.new("RGB", (32, 24), color).save(source)
            suggestions.append(image_catalog.CatalogSuggestion(
                source, filename, description, hashlib.sha256(source.read_bytes()).hexdigest(), "vision-model",
            ))
        self.database = image_catalog.apply_catalog(self.root, suggestions)
        self.first = self.root / "blue-lake.png"
        self.second = self.root / "orange-hills.png"

    def _wait_until(self, predicate):
        for _ in range(300):
            QApplication.processEvents()
            if predicate():
                return
            QTest.qWait(10)
        self.fail("The image browser did not reach the expected state")

    def _window(self):
        self.app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "browser.ini"), QSettings.Format.IniFormat)
        with patch.object(image_catalog_browser_gui, "QSettings", return_value=settings):
            window = image_catalog_browser_gui.ImageCatalogBrowserWindow()
        window.show()

        def close():
            window.close()
            self._wait_until(lambda: not window.isVisible())

        self.addCleanup(close)
        return window

    def _wait_for_preview(self, window):
        self._wait_until(lambda: window._catalog_worker is None and window._preview_worker is None)

    def test_read_catalog_preserves_records_and_restricts_image_paths(self):
        """Read the current schema and reject links outside the catalog directory."""
        original_bytes = self.database.read_bytes()
        path, records = image_catalog.read_catalog(self.root)
        self.assertEqual(path, self.database)
        self.assertEqual(tuple(record.image_path for record in records), (self.first.name, self.second.name))
        self.assertEqual(records[0].original_name, "IMG_001.png")
        self.assertEqual(records[0].image_file(path.parent), self.first)
        self.assertEqual(records[0].sha256, hashlib.sha256(self.first.read_bytes()).hexdigest())
        self.assertEqual(self.database.read_bytes(), original_bytes)
        with self.assertRaisesRegex(ValueError, "Invalid image filename"):
            replace(records[0], image_path="../outside.png").image_file(self.root)
        alias = self.root / "alias.png"
        alias.symlink_to(self.first)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            replace(records[0], image_path=alias.name).image_file(self.root)
        self.second.rename(self.root / "removed.png")
        self.assertEqual(image_catalog.read_catalog(path)[1], records)
        with self.assertRaisesRegex(FileNotFoundError, "Image file is missing"):
            records[1].image_file(self.root)
        missing = self.root / "absent.sqlite3"
        with self.assertRaises(FileNotFoundError):
            image_catalog.read_catalog(missing)
        self.assertFalse(missing.exists())

    def test_browser_opens_filters_and_reloads_a_catalog(self):
        """Browse by name and description while keeping saved text for missing images."""
        window = self._window()
        settings = QSettings(str(self.root / "scan.ini"), QSettings.Format.IniFormat)
        settings.setValue("paths/catalog", str(self.root))
        with (patch.object(image_catalog_browser_gui, "QSettings", return_value=settings),
              patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.database), "")) as chooser):
            window.open_action.trigger()
        self.assertEqual(chooser.call_args.args[2], str(self.root))
        self._wait_for_preview(window)
        self.assertEqual(window.database, self.database)
        self.assertEqual(window.count_label.text(), "2 images")
        self.assertEqual(window.filename_label.text(), self.first.name)
        self.assertIn("A blue lake at dawn.", window.description_edit.toPlainText())
        window.frequency_checkbox.setChecked(False)
        self.assertFalse(window.preview.source.isNull())
        self.assertTrue(window.next_button.isEnabled())

        window.next_button.click()
        self._wait_for_preview(window)
        self.assertEqual(window.filename_label.text(), self.second.name)
        self.assertTrue(window.previous_button.isEnabled())
        with patch.object(image_catalog_browser_gui, "QDesktopServices") as desktop:
            desktop.openUrl.return_value = True
            window.viewer_button.click()
            self.assertEqual(desktop.openUrl.call_args.args[0].toLocalFile(), str(self.second))

        window.search_edit.setText("DAWN")
        self._wait_for_preview(window)
        self.assertEqual(window.count_label.text(), "1 of 2 images")
        self.assertEqual(window.filename_label.text(), self.first.name)
        window.search_edit.setText("no matches")
        self.assertFalse(window.image_list.currentIndex().isValid())
        self.assertEqual(window.description_edit.toPlainText(), "")
        self.assertTrue(window.preview.source.isNull())
        self.assertFalse(window.viewer_button.isEnabled())
        window.search_edit.setText("IMG_002")
        self._wait_for_preview(window)
        self.assertEqual(window.filename_label.text(), self.second.name)
        self.assertEqual(window.model_label.text(), "vision-model")
        self.second.rename(self.root / "removed.png")
        window.reload_action.trigger()
        self._wait_for_preview(window)
        self.assertEqual(window.search_edit.text(), "IMG_002")
        self.assertEqual(window.description_edit.toPlainText().strip(), "Orange hills in the afternoon.")
        self.assertTrue(window.preview.source.isNull())
        self.assertIn("Image file is missing", window.preview.text())
        self.assertFalse(window.viewer_button.isEnabled())

        nested = self.root / "Trips" / "Lake"
        nested.mkdir(parents=True)
        source = nested / self.first.name
        source.write_bytes(self.first.read_bytes())
        image_catalog.apply_catalog(self.root, [image_catalog.CatalogSuggestion(
            source, source.name, "A second lake. **Color** and layout.",
            hashlib.sha256(source.read_bytes()).hexdigest(), "vision-model",
        )])
        window.reload_action.trigger()
        self._wait_for_preview(window)
        window.search_edit.setText("trips/lake")
        self._wait_for_preview(window)
        self.assertEqual(window.filename_label.text(), "Trips/Lake/blue-lake.png")
        self.assertFalse(window.preview.source.isNull())
        self.assertEqual(window.description_edit.toPlainText().strip(), "A second lake. Color and layout.")
        self.assertIn("background-color:#eadcff", window.description_edit.toHtml())
        window.frequency_checkbox.click()
        self.assertIn("Matched Word Frequencies", window.description_edit.toPlainText())

        invalid = self.root / "invalid.sqlite3"
        invalid.write_text("This is not a SQLite database.")
        window.open_catalog(invalid)
        self._wait_for_preview(window)
        self.assertIn("Could not open image catalog", window.statusBar().currentMessage())
        self.assertEqual(window.database, self.database)
        self.assertEqual(window.filename_label.text(), "Trips/Lake/blue-lake.png")

    def test_rapid_navigation_discards_the_previous_preview(self):
        """Select a second image while the first preview worker is still reading."""
        window = self._window()
        started, release = Event(), Event()
        read = image_catalog_browser_gui._read_preview

        def delayed_preview(directory, record):
            if record.image_path == self.first.name:
                started.set()
                if not release.wait(5):
                    raise RuntimeError("Timed out waiting for preview release")
            return read(directory, record)

        with patch.object(image_catalog_browser_gui, "_read_preview", side_effect=delayed_preview):
            try:
                window.open_catalog(self.database)
                self._wait_until(started.is_set)
                window.next_button.click()
                self.assertEqual(window.filename_label.text(), self.second.name)
                self.assertIn("Orange hills in the afternoon.", window.description_edit.toPlainText())
                self.assertTrue(window.preview.source.isNull())
            finally:
                release.set()
                self._wait_for_preview(window)
        self.assertFalse(window.preview.source.isNull())
        self.assertEqual(window.preview.source.toImage().pixelColor(0, 0).name(), "#ffa500")
