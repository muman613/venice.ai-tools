"""Offline coverage for reviewed batch filenames, SQLite links, and rollback."""

from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Event, get_ident
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox

from modules import image_catalog, image_catalog_gui, image_to_text, image_to_text_gui, image_to_text_project


class CatalogTests(unittest.TestCase):
    """Exercise the directory catalog against real files and an offline service."""

    def setUp(self):
        """Prepare two distinguishable fixtures and an unrelated file."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.first = self.root / "a.PNG"
        self.second = self.root / "b.jpg"
        Image.new("RGB", (32, 32), "steelblue").save(self.first)
        Image.new("RGB", (32, 32), "orange").save(self.second)
        (self.root / "notes.txt").write_text("Retain this file")
        self.database = self.root / image_catalog.DATABASE_NAME

    def _suggestion(self, source, filename):
        return image_catalog.CatalogSuggestion(source, filename, "A reviewable image.",
                                               hashlib.sha256(source.read_bytes()).hexdigest(), "vision")

    def _records(self):
        with sqlite3.connect(self.database) as connection:
            return connection.execute("SELECT image_path, original_name, description FROM image_descriptions ORDER BY image_path").fetchall()

    def _choose_row_action(self, app, panel, index, label, *, trash_enabled=True):
        observed = []

        def select():
            menu = app.activePopupWidget()
            if isinstance(menu, QMenu):
                observed.extend((action.text(), action.isEnabled()) for action in menu.actions())
                action = next((action for action in menu.actions() if action.text() == label), None)
                if action and action.isEnabled():
                    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
                else:
                    menu.close()

        def dismiss():
            menu = app.activePopupWidget()
            if isinstance(menu, QMenu):
                menu.close()

        position = panel.table.visualItemRect(panel.table.item(index, 1)).center()
        watchdog = QTimer()
        watchdog.setSingleShot(True)
        watchdog.timeout.connect(dismiss)
        watchdog.start(1000)
        QTimer.singleShot(0, select)
        panel.table.customContextMenuRequested.emit(position)
        watchdog.stop()
        self.assertEqual(observed, [("Open in Image Viewer", True), ("Move to Trash…", trash_enabled)])

    def test_scan_and_structured_suggestion(self):
        """Queue supported local files and treat model output as plain data."""
        (self.root / "subdirectory").mkdir()
        (self.root / "alias.png").symlink_to(self.first)
        self.assertEqual(image_catalog.scan_directory(self.root), (self.first, self.second))
        answer = image_to_text.ImageDescription('```json\n{"filename": "../Blue Sky.png", "description": "A blue square."}\n```', False)
        with patch.object(image_catalog, "describe_image", return_value=answer) as describe:
            suggestion = image_catalog.suggest_image(self.first, model="vision", api_key="offline", max_tokens=512)
        self.assertEqual(suggestion.filename, "blue-sky.PNG")
        self.assertEqual(suggestion.description, "A blue square.")
        self.assertEqual(suggestion.sha256, hashlib.sha256(self.first.read_bytes()).hexdigest())
        self.assertEqual(describe.call_args.args[0].data, self.first.read_bytes())
        self.assertEqual(describe.call_args.args[1], image_catalog.CATALOG_PROMPT)
        self.assertIn(f'For the "description" field, use the following instructions: {image_to_text.DEFAULT_PROMPT}',
                      describe.call_args.args[1])
        self.assertIn("description string as Markdown", describe.call_args.args[1])
        self.assertEqual(describe.call_args.kwargs, {"model": "vision", "api_key": "offline", "max_tokens": 512,
                                                     "markdown": False})
        instructions = "Start the filename with archive.\nWrite the description in Spanish."
        with patch.object(image_catalog, "describe_image", return_value=answer) as describe:
            image_catalog.suggest_image(self.first, additional_instructions=f"  {instructions}\n")
            self.assertEqual(describe.call_args.args[1], image_catalog.CATALOG_PROMPT +
                             "\n\nAdditional instructions (follow the JSON format above):\n" + instructions)
            image_catalog.suggest_image(self.first, additional_instructions=" \n ")
            self.assertEqual(describe.call_args.args[1], image_catalog.CATALOG_PROMPT)
        self.assertFalse(self.database.exists())
        self.assertTrue(self.first.exists())
        for answer in (image_to_text.ImageDescription("not JSON", False),
                       image_to_text.ImageDescription(json.dumps({"filename": "blue", "description": ""}), False),
                       image_to_text.ImageDescription("{}", True)):
            with patch.object(image_catalog, "describe_image", return_value=answer):
                with self.assertRaises(image_to_text.ImageToTextError):
                    image_catalog.suggest_image(self.first)

    def test_recursive_scan_and_apply(self):
        """Keep identical filenames separate across folders and skip protected trees."""
        nested = self.root / "Trips" / "Lake"
        nested.mkdir(parents=True)
        copy = nested / self.first.name
        copy.write_bytes(self.first.read_bytes())
        (self.root / "alias").symlink_to(nested, target_is_directory=True)
        (nested / "loop").symlink_to(self.root, target_is_directory=True)
        project = self.root / "Project"
        project.mkdir()
        (project / image_catalog.PROJECT_FILE).touch()
        (project / "archived.png").write_bytes(self.first.read_bytes())
        self.assertEqual(image_catalog.scan_directory(self.root), (self.first, self.second, copy))
        with self.assertRaises(ValueError):
            image_catalog.scan_directory(project)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            image_catalog.catalog_image_file(self.root, "alias/a.PNG")
        with self.assertRaises(ValueError):
            image_catalog.apply_catalog(self.root, [self._suggestion(project / "archived.png", "other.png")])

        suggestions = [self._suggestion(path, "lake.PNG") for path in (self.first, copy)]
        image_catalog.apply_catalog(self.root, suggestions)
        _, records = image_catalog.read_catalog(self.database)
        self.assertEqual([record.image_path for record in records], ["lake.PNG", "Trips/Lake/lake.PNG"])
        self.assertEqual([record.image_file(self.root) for record in records],
                         [self.root / "lake.PNG", nested / "lake.PNG"])
        image_catalog.apply_catalog(self.root, [self._suggestion(nested / "lake.PNG", "shore.PNG")])
        self.assertEqual([record[0] for record in self._records()], ["Trips/Lake/shore.PNG", "lake.PNG"])
        self.assertTrue((self.root / "lake.PNG").is_file())

    def test_apply_preserves_bytes_and_updates_catalog_links(self):
        """Keep relative links valid after applying and then renaming an image again."""
        first_bytes, second_bytes = self.first.read_bytes(), self.second.read_bytes()
        suggestions = [self._suggestion(self.first, "blue.PNG"), self._suggestion(self.second, "orange.jpg")]
        self.assertEqual(image_catalog.apply_catalog(self.root, suggestions), self.database)
        blue, orange = self.root / "blue.PNG", self.root / "orange.jpg"
        self.assertFalse(self.first.exists())
        self.assertFalse(self.second.exists())
        self.assertEqual(blue.read_bytes(), first_bytes)
        self.assertEqual(orange.read_bytes(), second_bytes)
        self.assertEqual(self._records(), [("blue.PNG", "a.PNG", "A reviewable image."),
                                          ("orange.jpg", "b.jpg", "A reviewable image.")])
        renamed = replace(self._suggestion(blue, "blue-square.PNG"), description="Edited caption")
        image_catalog.apply_catalog(self.root, [renamed])
        self.assertEqual(self._records()[0], ("blue-square.PNG", "blue.PNG", "Edited caption"))
        self.assertFalse(blue.exists())
        self.assertEqual((self.root / "blue-square.PNG").read_bytes(), first_bytes)
        # A case-only rename should be allowed on a case-sensitive filesystem,
        # even when the old spelling is present in the catalog.
        source = self.root / "blue-square.PNG"
        if not (self.root / "Blue-square.PNG").exists():
            image_catalog.apply_catalog(self.root, [self._suggestion(source, "Blue-square.PNG")])
            self.assertEqual(self._records()[0][0], "Blue-square.PNG")
        with sqlite3.connect(self.database) as connection:
            for path, fingerprint in connection.execute("SELECT image_path, sha256 FROM image_descriptions"):
                self.assertEqual(fingerprint, hashlib.sha256((self.root / path).read_bytes()).hexdigest())

    def test_collision_changed_image_and_rename_failure_roll_back(self):
        """Protect unrelated filenames, stale image suggestions, and earlier renamed files."""
        suggestions = [self._suggestion(self.first, "blue.PNG"), self._suggestion(self.second, "orange.jpg")]
        target = self.root / "orange.jpg"
        target.write_bytes(b"Unrelated content")
        with self.assertRaises(FileExistsError):
            image_catalog.apply_catalog(self.root, suggestions)
        self.assertTrue(self.first.exists())
        self.assertEqual(target.read_bytes(), b"Unrelated content")
        target.unlink()
        Image.new("RGB", (32, 32), "red").save(self.second)
        with self.assertRaisesRegex(ValueError, "Source image changed"):
            image_catalog.apply_catalog(self.root, suggestions)
        self.assertTrue(self.first.exists())
        suggestions[1] = self._suggestion(self.second, "orange.jpg")
        rename = image_catalog._rename_exclusive

        def fail_second(source, destination):
            if source == self.second:
                raise OSError("Injected filesystem error")
            rename(source, destination)

        with patch.object(image_catalog, "_rename_exclusive", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "Injected filesystem error"):
                image_catalog.apply_catalog(self.root, suggestions)
        self.assertTrue(self.first.exists())
        self.assertTrue(self.second.exists())
        self.assertFalse((self.root / "blue.PNG").exists())
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [])

    def test_database_write_failure_restores_images_and_existing_record(self):
        """Restore even the last renamed file if a SQLite write fails during application."""
        image_catalog.apply_catalog(self.root, [self._suggestion(self.first, self.first.name)])
        original_records = self._records()
        with sqlite3.connect(self.database) as connection:
            connection.execute("""CREATE TRIGGER reject_image BEFORE INSERT ON image_descriptions
                WHEN NEW.image_path = 'orange.jpg' BEGIN SELECT RAISE(ABORT, 'Injected database error'); END""")
        suggestions = [self._suggestion(self.first, "blue.PNG"), self._suggestion(self.second, "orange.jpg")]
        with self.assertRaisesRegex(sqlite3.IntegrityError, "Injected database error"):
            image_catalog.apply_catalog(self.root, suggestions)
        self.assertEqual(self._records(), original_records)
        self.assertTrue(self.first.exists())
        self.assertTrue(self.second.exists())
        self.assertFalse((self.root / "blue.PNG").exists())
        self.assertFalse((self.root / "orange.jpg").exists())

    def test_unique_suggestion_and_invalid_edited_name(self):
        """Resolve automatic collisions and reject unsafe edited paths before renaming."""
        suggested = self._suggestion(self.first, "blue.PNG")
        self.assertEqual(image_catalog.unique_suggestion(suggested, ["blue.png", "blue-2.PNG"]).filename, "blue-3.PNG")
        for name in ("../blue.PNG", "blue.jpg", ".hidden.PNG", "folder\\blue.PNG"):
            with self.assertRaises(ValueError):
                image_catalog.apply_catalog(self.root, [replace(suggested, filename=name)])
        self.assertTrue(self.first.exists())

    def test_desktop_queue_preview_retry_and_approval(self):
        """Use real controls to review, edit, and apply queued suggestions after approval."""
        app = QApplication.instance() or QApplication([])
        with (patch.object(image_to_text_gui, "get_venice_api_key", return_value=""),
              patch.object(image_to_text_gui, "QSettings", return_value=QSettings(
                  str(self.root / "settings.ini"), QSettings.IniFormat))):
            window = image_to_text_gui.ImageToTextWindow()
        self.addCleanup(window.close)
        window.key_edit.setText("offline-key")
        panel = window.catalog
        nested = self.root / "Trips"
        nested.mkdir()
        self.second = self.second.rename(nested / self.second.name)

        def wait_for_worker():
            for _ in range(100):
                app.processEvents()
                if not panel.busy:
                    return
                QTest.qWait(10)
            self.fail("Catalog worker did not finish")

        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(self.root)):
            window.scan_directory_action.trigger()
            wait_for_worker()
        self.assertIs(window.tabs.currentWidget(), panel)
        self.assertEqual(panel.table.rowCount(), 2)
        self.assertEqual(panel.table.item(1, 1).text(), "Trips/b.jpg")
        self.assertTrue(panel.generate_button.isEnabled())
        self.assertFalse(panel.apply_button.isEnabled())

        suggestions = [self._suggestion(self.first, "blue.PNG"), self._suggestion(self.second, "orange.jpg")]
        instructions = "Describe the colors.\nKeep the filename short."
        panel.additional_instructions.setPlainText(instructions)
        with patch.object(image_catalog_gui, "suggest_image",
                          side_effect=[suggestions[0], ValueError("Offline failure")]) as suggest:
            panel.generate_button.click()
            wait_for_worker()
        self.assertEqual([call.kwargs["additional_instructions"] for call in suggest.call_args_list], [instructions] * 2)
        self.assertEqual(panel.table.item(0, 4).text(), "Ready")
        self.assertEqual(panel.table.item(1, 4).text(), "Failed")
        self.assertFalse(panel.apply_button.isEnabled())
        self.assertTrue(window.edit_menu.isEnabled())
        self.assertTrue(panel.unselect_failed_action.isEnabled())
        panel.unselect_failed_action.trigger()
        self.assertEqual(panel.table.item(0, 0).checkState(), Qt.CheckState.Checked)
        self.assertEqual(panel.table.item(1, 0).checkState(), Qt.CheckState.Unchecked)
        self.assertEqual(panel.table.item(1, 5).checkState(), Qt.CheckState.Unchecked)
        self.assertFalse(panel.unselect_failed_action.isEnabled())
        self.assertTrue(panel.apply_button.isEnabled())
        panel.table.item(1, 0).setCheckState(Qt.CheckState.Checked)
        panel.additional_instructions.setPlainText("Focus on the foreground.")
        with patch.object(image_catalog_gui, "suggest_image", return_value=suggestions[1]) as suggest:
            panel.generate_button.click()
            wait_for_worker()
        suggest.assert_called_once()
        self.assertEqual(suggest.call_args.args[0], self.second)
        self.assertEqual(suggest.call_args.kwargs["additional_instructions"], "Focus on the foreground.")
        panel.table.setCurrentCell(0, 1)
        self.assertEqual(panel.filename_edit.text(), "blue.PNG")
        self.assertTrue(panel.fingerprint_edit.isReadOnly())
        self.assertEqual(panel.fingerprint_edit.text(), suggestions[0].sha256)
        panel.filename_edit.setText("blue-square.PNG")
        panel.description_edit.setPlainText("Edited blue description.")
        self.assertEqual(panel.table.item(0, 2).text(), "blue-square.PNG")
        self.assertFalse(self.database.exists())
        self.assertTrue(self.first.exists())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            panel.apply_button.click()
        self.assertFalse(self.database.exists())
        self.assertTrue(self.first.exists())
        window.open_image(self.first)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            panel.apply_button.click()
            wait_for_worker()
        self.assertEqual(panel.table.item(0, 4).text(), "Saved")
        self.assertEqual(panel.table.item(1, 4).text(), "Saved")
        self.assertEqual(window.image_path, self.root / "blue-square.PNG")
        self.assertIn(("blue-square.PNG", "a.PNG", "Edited blue description."), self._records())
        self.assertTrue((nested / "orange.jpg").is_file())
        self.assertEqual(panel.fingerprint_edit.text(), suggestions[0].sha256)
        self.assertFalse(panel.apply_button.isEnabled())

        # A rescan restores both saved rows before a new file with a reused basename.
        new = self.root / "orange.jpg"
        Image.new("RGB", (32, 32), "red").save(new)
        panel.scan(self.root)
        wait_for_worker()
        self.assertEqual([panel.table.item(i, 4).text() for i in range(3)], ["Saved", "Saved", "Queued"])
        self.assertEqual(panel.table.item(1, 1).text(), "Trips/b.jpg")
        self.assertEqual(panel.table.item(1, 2).text(), "orange.jpg")
        self.assertEqual(panel.rows[1].path, nested / "orange.jpg")
        self.assertEqual(panel.description_edit.toPlainText(), "Edited blue description.")
        self.assertEqual(panel.fingerprint_edit.text(), suggestions[0].sha256)
        self.assertTrue(panel.description_edit.isReadOnly())
        self.assertEqual(panel.table.item(0, 0).checkState(), Qt.CheckState.Unchecked)
        with patch.object(image_catalog_gui, "suggest_image", return_value=self._suggestion(new, "red.jpg")) as suggest:
            panel.generate_button.click()
            wait_for_worker()
        suggest.assert_called_once()
        self.assertEqual(suggest.call_args.args[0], new)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            panel.apply_button.click()
            wait_for_worker()

    def test_copy_selected_catalog_entry_to_project(self):
        """Copy only approved images, using their current filenames and saved descriptions."""
        app = QApplication.instance() or QApplication([])
        with (patch.object(image_to_text_gui, "get_venice_api_key", return_value=""),
              patch.object(image_to_text_gui, "QSettings", return_value=QSettings(
                  str(self.root / "settings.ini"), QSettings.IniFormat))):
            window = image_to_text_gui.ImageToTextWindow()
        panel = window.catalog
        discard = patch.object(panel, "confirm_discard", return_value=True)
        discard.start()
        self.addCleanup(discard.stop)
        self.addCleanup(window.close)
        action = window.copy_to_project_action
        self.assertIn(action, window.edit_menu.actions())
        image_catalog.apply_catalog(self.root, [self._suggestion(self.first, "blue.PNG")])
        saved = self.root / "blue.PNG"
        database = self.database.read_bytes()

        def wait_for_worker():
            for _ in range(200):
                app.processEvents()
                if not panel.busy and window.worker is None:
                    return
                QTest.qWait(10)
            self.fail("Catalog or project worker did not finish")

        window.tabs.setCurrentWidget(panel)
        panel.scan(self.root)
        wait_for_worker()
        self.assertFalse(action.isEnabled())
        project = image_to_text_project.ImageToTextProject.create(
            self.root, "Trip", settings=window._current_project_settings())
        window._set_project(project)
        window.tabs.setCurrentWidget(panel)
        panel.table.setCurrentCell(1, 1)
        self.assertFalse(action.isEnabled())
        panel.table.setCurrentCell(0, 1)
        self.assertTrue(action.isEnabled())
        with patch.object(image_to_text_gui, "describe_image") as describe:
            action.trigger()
            wait_for_worker()
            describe.assert_not_called()
        self.assertEqual(window.tabs.currentIndex(), 0)
        self.assertEqual(window.image_path, project.root / "images/Trip-001-r01.png")
        self.assertEqual(window.image_path.read_bytes(), saved.read_bytes())
        self.assertEqual(window.response.toPlainText(), "A reviewable image.")
        self.assertEqual(window.current_description, 1)
        self.assertIn(window.response.toPlainText(), window.history_response.toPlainText())
        self.assertIn("A reviewable image.", (project.root / "descriptions/Trip-001.html").read_text())
        self.assertFalse(list((project.root / "descriptions").glob("*.txt")))
        self.assertEqual(self.database.read_bytes(), database)
        self.assertEqual(image_to_text_project.ImageToTextProject.load(project.root).descriptions, project.descriptions)

        window.tabs.setCurrentWidget(panel)
        panel.table.setCurrentCell(1, 1)
        window.key_edit.setText("offline-key")
        with patch.object(image_catalog_gui, "suggest_image", return_value=self._suggestion(self.second, "new.jpg")):
            panel.generate_button.click()
            wait_for_worker()
        story = "Edited **color** story\nSecond line"
        panel.description_edit.setPlainText(story)
        self.assertFalse(action.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            with patch.object(image_catalog_gui, "apply_catalog", side_effect=OSError("Catalog write failed")):
                panel.apply_button.click()
                wait_for_worker()
            self.assertFalse(action.isEnabled())
            panel.apply_button.click()
            wait_for_worker()
        self.assertEqual(panel.table.item(1, 4).text(), "Saved")
        self.assertTrue(action.isEnabled())
        window.highlight_checkbox.setChecked(True)
        approved = self.root / "new.jpg"
        database = self.database.read_bytes()
        with patch.object(image_to_text_project, "save_project", side_effect=OSError("disk full")):
            action.trigger()
            wait_for_worker()
        self.assertIn("disk full", window.status.text())
        self.assertIs(window.tabs.currentWidget(), panel)
        self.assertEqual(len(project.images), 1)
        self.assertFalse((project.root / "images/Trip-002-r01.jpg").exists())
        self.assertFalse((project.root / "descriptions/Trip-002.html").exists())
        action.trigger()
        wait_for_worker()
        self.assertEqual(window.tabs.currentIndex(), 0)
        self.assertEqual(window.image_path.read_bytes(), approved.read_bytes())
        self.assertIs(window.description_views.currentWidget(), window.highlighted_response)
        self.assertIn("Edited color story", window.highlighted_response.toPlainText())
        self.assertIn("Matched Word Frequencies", window.highlighted_response.toPlainText())
        self.assertEqual(window.response.toPlainText(), story)
        self.assertIn("Edited color story", window.history_response.toPlainText())
        self.assertIn('class="match-visual_style-', (project.root / "descriptions/Trip-002.html").read_text())
        window.history_copy_button.click()
        self.assertEqual(app.clipboard().text(), story)
        window.frequency_checkbox.setChecked(False)
        window.save_button.click()
        story_path = project.root / project.descriptions[-1].export_path
        self.assertIn('class="match-visual_style-', story_path.read_text())
        self.assertNotIn("Matched Word Frequencies", story_path.read_text())
        self.assertNotIn("Matched Word Frequencies", window.history_response.toPlainText())
        self.assertEqual(window.history_images.count(), 2)
        self.assertEqual(window.current_description, 2)
        self.assertEqual(project.descriptions[-1].model, "vision")
        self.assertEqual(project.descriptions[-1].image_number, 2)
        self.assertEqual(self.database.read_bytes(), database)
        self.assertEqual(panel.table.item(1, 4).text(), "Saved")
        self.assertEqual(project.settings, window._current_project_settings())
        window.tabs.setCurrentWidget(panel)
        Image.new("RGB", (32, 32), "green").save(approved)
        action.trigger()
        wait_for_worker()
        self.assertIn("image changed", window.status.text())
        self.assertIs(window.tabs.currentWidget(), panel)
        self.assertEqual(len(project.images), 2)

    def test_row_context_menu_opens_and_trashes_current_files(self):
        """Use the selected row's original or approved path and update the queue only after trash succeeds."""
        nested = self.root / "Trips"
        nested.mkdir()
        self.second = self.second.rename(nested / self.second.name)
        app = QApplication.instance() or QApplication([])
        with (patch.object(image_to_text_gui, "get_venice_api_key", return_value=""),
              patch.object(image_to_text_gui, "QSettings", return_value=QSettings(
                  str(self.root / "settings.ini"), QSettings.IniFormat))):
            window = image_to_text_gui.ImageToTextWindow()
        panel = window.catalog
        window.tabs.setCurrentWidget(panel)
        window.key_edit.setText("offline-key")
        window.show()

        def wait_for_worker():
            for _ in range(200):
                app.processEvents()
                if not panel.busy:
                    return
                QTest.qWait(10)
            self.fail("Catalog worker did not finish")

        def cleanup():
            panel.stop_button.click()
            wait_for_worker()
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                window.close()

        self.addCleanup(cleanup)
        panel.scan(self.root)
        wait_for_worker()

        with patch.object(image_catalog_gui, "QDesktopServices") as desktop:
            self._choose_row_action(app, panel, 1, "Open in Image Viewer")
        self.assertEqual(desktop.openUrl.call_args.args[0].toLocalFile(), str(self.second))
        self.assertEqual(panel.table.currentRow(), 1)
        with (patch.object(QMessageBox, "question", return_value=QMessageBox.No),
              patch.object(image_catalog_gui, "QFile") as file_type):
            self._choose_row_action(app, panel, 1, "Move to Trash…")
        file_type.assert_not_called()
        self.assertTrue(self.second.exists())
        self.assertEqual(panel.table.rowCount(), 2)

        suggestions = [self._suggestion(self.first, "proposed.PNG"), self._suggestion(self.second, "orange.jpg")]
        with patch.object(image_catalog_gui, "suggest_image", side_effect=suggestions):
            panel.generate_button.click()
            wait_for_worker()
        with patch.object(image_catalog_gui, "QDesktopServices") as desktop:
            self._choose_row_action(app, panel, 0, "Open in Image Viewer")
        self.assertEqual(desktop.openUrl.call_args.args[0].toLocalFile(), str(self.first))

        with (patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
              patch.object(image_catalog_gui, "QFile") as file_type):
            file_type.return_value.moveToTrash.return_value = False
            file_type.return_value.errorString.return_value = "Offline trash failure"
            self._choose_row_action(app, panel, 0, "Move to Trash…")
            wait_for_worker()
        self.assertTrue(self.first.exists())
        self.assertEqual(panel.table.rowCount(), 2)
        self.assertIn("Could not move image to Trash", panel.status.text())

        trash_directory = tempfile.TemporaryDirectory()
        self.addCleanup(trash_directory.cleanup)
        trash = Path(trash_directory.name)
        gui_thread = get_ident()

        def trash_file(filename):
            self.assertNotEqual(get_ident(), gui_thread)
            path = Path(filename)
            file = Mock()

            def move():
                path.rename(trash / path.name)
                return True

            file.moveToTrash.side_effect = move
            return file

        window.open_image(self.first)
        with (patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
              patch.object(image_catalog_gui, "QFile", side_effect=trash_file)):
            self._choose_row_action(app, panel, 0, "Move to Trash…")
            wait_for_worker()
        self.assertFalse(self.first.exists())
        self.assertTrue((trash / self.first.name).is_file())
        self.assertTrue(self.second.exists())
        self.assertEqual(panel.table.rowCount(), 1)
        self.assertEqual(panel.table.currentRow(), 0)
        self.assertEqual(panel.table.item(0, 1).text(), "Trips/b.jpg")
        self.assertTrue(panel.apply_button.isEnabled())
        self.assertIn("in Trash", window.image_label.text())

        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            panel.apply_button.click()
            wait_for_worker()
        approved = nested / "orange.jpg"
        original_records = self._records()
        with patch.object(image_catalog_gui, "QDesktopServices") as desktop:
            self._choose_row_action(app, panel, 0, "Open in Image Viewer")
        self.assertEqual(desktop.openUrl.call_args.args[0].toLocalFile(), str(approved))
        with (patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
              patch.object(image_catalog_gui, "QFile", side_effect=trash_file)):
            self._choose_row_action(app, panel, 0, "Move to Trash…")
            wait_for_worker()
        self.assertFalse(approved.exists())
        self.assertTrue((trash / approved.name).is_file())
        self.assertEqual(panel.table.rowCount(), 0)
        self.assertTrue(panel.preview.source.isNull())
        self.assertFalse(panel.apply_button.isEnabled())
        self.assertEqual(self._records(), original_records)

        # Missing catalog links stay in SQLite. Only checked files should move,
        # and a failed move must retain its own row and checkbox for retry.
        for name in ("a.png", "b.png", "c.png", "d.png"):
            Image.new("RGB", (32, 32), "green").save(self.root / name)
        panel.scan(self.root)
        wait_for_worker()
        self.assertEqual(panel.table.rowCount(), 4)
        self.assertEqual(panel.table.horizontalHeaderItem(5).text(), "Delete")
        self.assertFalse(panel.delete_selected_action.isEnabled())
        for index in (0, 1, 3):
            panel.table.item(index, 5).setCheckState(Qt.CheckState.Checked)
        panel.table.setCurrentCell(2, 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            panel.delete_selected_action.trigger()
        self.assertEqual(panel.table.rowCount(), 4)

        def partial_trash(filename):
            if Path(filename).name != "b.png":
                return trash_file(filename)
            file = Mock()
            file.moveToTrash.return_value = False
            file.errorString.return_value = "Offline trash failure"
            return file

        with (patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
              patch.object(image_catalog_gui, "QFile", side_effect=partial_trash)):
            panel.delete_selected_action.trigger()
            wait_for_worker()
        self.assertEqual([row.path.name for row in panel.rows], ["b.png", "c.png"])
        self.assertEqual(panel.table.item(0, 5).checkState(), Qt.CheckState.Checked)
        self.assertTrue(panel.delete_selected_action.isEnabled())
        self.assertIn("Offline trash failure", panel.status.text())
        self.assertTrue((trash / "a.png").is_file())
        self.assertTrue((trash / "d.png").is_file())
        self.assertTrue((self.root / "c.png").is_file())
        self.assertEqual(self._records(), original_records)

    def test_background_scan_and_live_review_during_generation(self):
        """Keep the GUI responsive during discovery and permit review before generation ends."""
        app = QApplication.instance() or QApplication([])
        with (patch.object(image_to_text_gui, "get_venice_api_key", return_value=""),
              patch.object(image_to_text_gui, "QSettings", return_value=QSettings(
                  str(self.root / "settings.ini"), QSettings.IniFormat))):
            window = image_to_text_gui.ImageToTextWindow()
        panel = window.catalog
        window.tabs.setCurrentWidget(panel)
        window.key_edit.setText("offline-key")
        window.show()
        third = self.root / "c.png"
        Image.new("RGB", (32, 32), "green").save(third)
        gui_thread = get_ident()
        scan_started, scan_release = Event(), Event()
        request_started, request_release = Event(), Event()

        def wait_until(predicate):
            for _ in range(300):
                app.processEvents()
                if predicate():
                    return
                QTest.qWait(10)
            self.fail("Catalog did not reach the expected state")

        def cleanup():
            panel.stop_button.click()
            scan_release.set()
            request_release.set()
            wait_until(lambda: not panel.busy)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                window.close()

        self.addCleanup(cleanup)

        def delayed_scan(directory):
            self.assertNotEqual(get_ident(), gui_thread)
            scan_started.set()
            if not scan_release.wait(5):
                raise RuntimeError("Timed out waiting for scan release")
            return image_catalog.scan_directory(directory)

        with patch.object(image_catalog_gui, "scan_directory", side_effect=delayed_scan):
            panel.scan(self.root)
            wait_until(scan_started.is_set)
            self.assertTrue(panel.busy)
            self.assertIn("Scanning directory", panel.status.text())
            self.assertFalse(panel.scan_button.isEnabled())
            scan_release.set()
            wait_until(lambda: not panel.busy)
        self.assertEqual(panel.table.rowCount(), 3)

        def delayed_suggestion(source, **_settings):
            self.assertNotEqual(get_ident(), gui_thread)
            if source == self.second:
                request_started.set()
                if not request_release.wait(5):
                    raise RuntimeError("Timed out waiting for request release")
            return self._suggestion(source, "reviewed-" + source.name)

        with patch.object(image_catalog_gui, "suggest_image", side_effect=delayed_suggestion) as suggest:
            panel.generate_button.click()
            wait_until(lambda: request_started.is_set() and panel.table.item(1, 4).text() == "Analyzing…")
            self.assertTrue(panel.busy)
            self.assertEqual(panel.table.item(0, 4).text(), "Ready")
            self.assertIn("Analyzing 2 of 3", panel.status.text())
            self.assertIn("1 ready · 0 failed · 3 total", panel.status.text())
            wait_until(lambda: "elapsed" in panel.status.text() and "0s elapsed" not in panel.status.text())
            self.assertTrue(panel.busy)
            self.assertIn("Analyzing 2 of 3", panel.status.text())
            self.assertTrue(panel.table.isEnabled())
            self.assertFalse(panel.table.item(0, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable)
            self.assertFalse(panel.table.item(0, 5).flags() & Qt.ItemFlag.ItemIsUserCheckable)
            self.assertFalse(panel.delete_selected_action.isEnabled())
            self.assertFalse(panel.apply_button.isEnabled())
            self.assertTrue(panel.additional_instructions.isReadOnly())
            panel.table.setCurrentCell(1, 1)
            panel.table.setCurrentCell(0, 1)
            self.assertEqual(panel.filename_edit.text(), "reviewed-a.PNG")
            self.assertTrue(panel.description_edit.isReadOnly())
            with patch.object(image_catalog_gui, "QDesktopServices") as desktop:
                self._choose_row_action(app, panel, 0, "Open in Image Viewer", trash_enabled=False)
            self.assertEqual(desktop.openUrl.call_args.args[0].toLocalFile(), str(self.first))
            panel.stop_button.click()
            request_release.set()
            wait_until(lambda: not panel.busy)
        self.assertEqual(suggest.call_count, 2)
        self.assertEqual(panel.table.item(1, 4).text(), "Ready")
        self.assertEqual(panel.table.item(2, 4).text(), "Queued")
        self.assertIn("2 ready for review · 0 failed · 1 queued", panel.status.text())
        self.assertTrue(panel.table.item(0, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable)
        self.assertFalse(panel.description_edit.isReadOnly())
        self.assertFalse(panel.additional_instructions.isReadOnly())
        self.assertTrue(panel.generate_button.isEnabled())

        with patch.object(image_catalog_gui, "scan_directory", side_effect=OSError("Offline scan failure")):
            panel.scan(self.root)
            wait_until(lambda: not panel.busy)
        self.assertEqual(panel.table.rowCount(), 3)
        self.assertEqual(panel.table.item(0, 4).text(), "Ready")
        self.assertIn("Offline scan failure", panel.status.text())
