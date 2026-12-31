"""Exercise the menu contracts of every installed desktop application offline."""

import base64
import importlib
import importlib.util
import json
import shutil
import subprocess
import time
from io import BytesIO
import os
from contextlib import ExitStack, asynccontextmanager, contextmanager
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
from PySide6.QtCore import QEventLoop, QRect, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QKeySequence, QPalette, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QFileDialog, QListWidget, QMessageBox

import install
from modules import suite_storage
from modules.character_editor import character_project_paths
from modules.dictionary_library import DictionaryLibrary
from modules.project_browser import inspect_project
from modules.qt_menus import StorageDialog, open_startup_project
from modules.qt_theme import theme_palette
from modules.slideshow_project import SlideshowProject
from modules.video_project import Character, load_project_characters, save_characters


def desktop_window_specs():
    """Load the window classes and the native project handlers for each desktop command."""
    specifications = (
        ("venice-ai-keyring", "modules.keyring_gui", "KeyringWindow", None),
        ("venice-ai-project-browser", "modules.project_browser_gui", "ProjectBrowserWindow", None),
        ("venice-ai-story-writer", None, "StoryWriterWindow", ("new_project", "open_project")),
        ("venice-ai-illustrated-story", None, "IllustratedStoryWindow", ("new_project", "open_project")),
        ("venice-ai-colorizer", "modules.colorizer_gui", "ColorizerWindow", ("new_project", "open_project")),
        ("venice-ai-image", None, "ImageGenerationWindow", ("new_project", "open_project")),
        ("venice-ai-reference-to-image", None, "ReferenceToImageWindow", ("new_project", "open_project")),
        ("venice-ai-image-edit", "modules.image_edit_gui", "ImageEditorWindow", None),
        ("venice-ai-image-to-text", "modules.image_to_text_gui", "ImageToTextWindow", ("_new_project", "_open_project")),
        ("venice-ai-image-browser", "modules.image_catalog_browser_gui", "ImageCatalogBrowserWindow", None),
        ("venice-ai-character-editor", "modules.character_editor_gui", "CharacterEditorWindow",
         ("_new_character", "_open_project")),
        ("venice-ai-video", None, "VideoWindow", ("new_project", "open_project")),
        ("venice-ai-video-project", None, "ProjectWindow", ("new_project", "load_project_dialog")),
        ("venice-ai-slideshow-project", None, "SlideshowWindow", ("_new_project", "_choose_project")),
        ("venice-ai-video-classic", None, "OneMinuteWindow", None),
        ("venice-ai-tts", None, "TextToSpeechWindow", ("new_project", "open_project")),
        ("venice-ai-audio-post-processing", "modules.audio_post_processing_gui", "AudioPostProcessingWindow",
         ("_new_project", "_open_project")),
        ("suno-ai-music-project", None, "MusicProjectWindow", ("new_project", "choose_project")),
        ("venice-ai-nlve", "modules.video_editor_gui", "VideoEditorWindow", ("_new", "_open")),
        ("venice-ai-production", "modules.production_project_gui", "ProductionWindow", ("_new", "_open")),
    )
    for command, module_name, class_name, handlers in specifications:
        if module_name:
            module = importlib.import_module(module_name)
        else:
            name = "suite_menu_test_" + command.replace("-", "_")
            spec = importlib.util.spec_from_file_location(name, install.SOURCE / f"{command}.py")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        yield command, module, getattr(module, class_name), handlers


@contextmanager
def isolated_window(command, module, window_class, root, handlers=None):
    """Construct a real window without touching service credentials or personal settings."""
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, {"VENICE_API_KEY": ""}))
        stack.enter_context(patch("modules.suite_storage.settings_path", return_value=root / "suite.ini"))
        if not suite_storage.settings_path().exists():
            suite_storage.save_directories({"projects": root})
        stack.enter_context(patch("requests.sessions.Session.request", side_effect=AssertionError("Unexpected network request")))
        if hasattr(module, "get_venice_api_key"):
            stack.enter_context(patch.object(module, "get_venice_api_key", return_value=""))
        if hasattr(module, "QSettings"):
            settings = QSettings(str(root / f"{command}.ini"), QSettings.IniFormat)
            stack.enter_context(patch.object(module, "QSettings", return_value=settings))
        if hasattr(module, "load_characters"):
            stack.enter_context(patch.object(module, "load_characters", return_value=[]))
        if hasattr(module, "load_project_characters"):
            stack.enter_context(patch.object(module, "load_project_characters", return_value=[]))
        if command == "venice-ai-illustrated-story":
            stack.enter_context(patch.dict(os.environ, {"XDG_DATA_HOME": str(root)}))
        if command == "venice-ai-keyring":
            stack.enter_context(patch.object(window_class, "refresh_status"))
        if command == "venice-ai-audio-post-processing":
            presets = module.EQPresetLibrary(QSettings(str(root / "eq-presets.ini"), QSettings.IniFormat))
            stack.enter_context(patch.object(module, "EQPresetLibrary", return_value=presets))
        if hasattr(module, "QAudioOutput"):
            # Window construction must not depend on a system audio device.
            stack.enter_context(patch.object(module, "QAudioOutput", return_value=None))
        if command == "venice-ai-tts":
            stack.enter_context(patch.object(window_class, "refresh_models"))
        if command == "venice-ai-video":
            stack.enter_context(patch.object(window_class, "startup", return_value=None))
            stack.enter_context(patch.object(window_class, "load_video_models"))
        if command == "venice-ai-video-classic":
            stack.enter_context(patch.object(window_class, "ensure_api_key", return_value=None))
        callbacks = [stack.enter_context(patch.object(window_class, handler)) for handler in handlers or ()]
        kwargs = {"global_library": root / "characters.json"} if command == "venice-ai-character-editor" else {}
        window = window_class(**kwargs)
        try:
            yield window, callbacks
        finally:
            window.close()
            window.deleteLater()
            QApplication.processEvents()


class SuiteMenuTests(unittest.TestCase):
    """Verify the standard menu actions and native project commands."""

    @classmethod
    def setUpClass(cls):
        """Create an offscreen Qt application and the desktop class inventory."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        cls.specs = list(desktop_window_specs())

    def test_browser_opens_native_projects_without_file_pickers(self):
        """Route each --project document through its normal editor's open operation."""
        commands = {"venice-ai-story-writer", "venice-ai-illustrated-story", "venice-ai-tts",
                    "venice-ai-colorizer", "venice-ai-image", "venice-ai-image-to-text",
                    "venice-ai-reference-to-image", "venice-ai-video"}
        specs = {spec[0]: spec for spec in self.specs if spec[0] in commands}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            name = "River Walk"
            for command, module, cls, handlers in specs.values():
                with isolated_window(command, module, cls, root) as (window, _):
                    with patch("modules.qt_menus.QInputDialog.getItem", return_value=(name, True)):
                        getattr(window, handlers[0])()
            folder = inspect_project(root / name)
            self.assertEqual({item.command for item in folder.documents}, commands)
            for item in folder.documents:
                command, module, cls, handlers = specs[item.command]
                for method in ("recent", "startup"):
                    with self.subTest(command=command, method=method), isolated_window(
                            command, module, cls, root) as (window, _), \
                            patch.object(QFileDialog, "getOpenFileName", side_effect=AssertionError), \
                            patch.object(QFileDialog, "getExistingDirectory", side_effect=AssertionError):
                        if method == "recent":
                            recent = window.recent_projects.menu.actions()[0]
                            self.assertEqual(recent.toolTip(), str(item.path))
                            recent.trigger()
                        else:
                            startup = SimpleNamespace(arguments=lambda: [command, *map(str, item.arguments)])
                            open_startup_project(startup, getattr(window, handlers[1]))
                        if hasattr(window, "project_path"):
                            self.assertEqual(window.project_path, item.path)
                        else:
                            self.assertEqual(window.project.root, folder.root)

    def test_recent_projects_persist_per_app_and_follow_successful_opens(self):
        """Reopen the last five slideshows, promote duplicates and drop missing files."""
        slideshow = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-slideshow-project")
        image = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-image")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [SlideshowProject.create(root, f"Walk {index}").file for index in range(6)]
            with isolated_window(*slideshow, root) as (window, _):
                for path in paths:
                    window._choose_project(path=path)
            with isolated_window(*image, root) as (window, _):
                self.assertFalse(window.recent_projects.menu.actions()[0].isEnabled())
            with isolated_window(*slideshow, root) as (window, _):
                menu = window.recent_projects.menu
                self.assertEqual([action.toolTip() for action in menu.actions()], list(map(str, paths[:0:-1])))
                window.file_actions[1].setEnabled(False)
                self.assertFalse(menu.isEnabled())
                window.file_actions[1].setEnabled(True)
                with patch.object(QFileDialog, "getOpenFileName", side_effect=AssertionError):
                    menu.actions()[-1].trigger()
                self.assertEqual(window.project.file, paths[1])
                paths[3].unlink()
                menu.aboutToShow.emit()
                self.assertEqual([action.toolTip() for action in menu.actions()],
                                 list(map(str, (paths[1], paths[5], paths[4], paths[2]))))

    def test_cancelled_recent_project_switch_keeps_current_project(self):
        """A recent image project still goes through the unsaved changes prompt."""
        image = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-image")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(*image, root) as (window, _):
                for name in ("Sunrise", "Sunset"):
                    with patch("modules.qt_menus.QInputDialog.getItem", return_value=(name, True)):
                        self.assertTrue(window.new_project())
                current = window.project_path
                window.filename_prefix_edit.setText("Changed")
                menu = window.recent_projects.menu
                with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as prompt:
                    menu.actions()[1].trigger()
                prompt.assert_called_once()
                self.assertEqual(window.project_path, current)
                self.assertEqual(menu.actions()[0].toolTip(), str(current))
                window.filename_prefix_edit.setText(window.saved_project_output[1])

    def test_recent_projects_require_the_current_app_format(self):
        """Filter by manifest contents even when files share a folder or change type."""
        slideshow = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-slideshow-project")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = SlideshowProject.create(root, "Shared")
            other = project.file.with_name("same-name.venice-slideshow-project.json")
            other.write_text(json.dumps({"project_type": "suno-music"}), encoding="utf-8")
            with isolated_window(*slideshow, root) as (window, _):
                menu = window.recent_projects.menu
                window.preferences.setValue("projects/recent", [str(other), str(project.file)])
                menu.aboutToShow.emit()
                self.assertEqual([action.toolTip() for action in menu.actions()], [str(project.file)])
                project.file.write_bytes(other.read_bytes())
                with patch.object(QMessageBox, "warning") as warning:
                    menu.actions()[0].trigger()
                warning.assert_called_once()
                self.assertIsNone(window.project)
                self.assertFalse(menu.actions()[0].isEnabled())

    def test_recent_project_directories(self):
        """Keep five distinct saved roots across dialogs and promote a reused path on Save."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [root / f"Workspace {index}" for index in range(6)]
            with patch("modules.suite_storage.settings_path", return_value=root / "suite.ini"):
                legacy = QSettings(str(root / "suite.ini"), QSettings.IniFormat)
                legacy.setValue("directories/projects", str(paths[0]))
                legacy.sync()
                self.assertEqual(suite_storage.recent_project_directories(), paths[:1])
                for path in paths[1:]:
                    suite_storage.save_directories({"projects": path})

                dialog = StorageDialog(None)
                choices = dialog.findChild(QComboBox)
                self.assertEqual([choices.itemText(i) for i in range(choices.count())],
                                 list(map(str, paths[:0:-1])))
                choices.setCurrentIndex(2)
                dialog.reject()
                self.assertEqual(suite_storage.project_directory(), paths[5])
                dialog = StorageDialog(None)
                dialog.findChild(QComboBox).setCurrentIndex(2)
                dialog.accept()
                with self.assertRaises(ValueError):
                    suite_storage.save_directories({"projects": "relative"})
                self.assertEqual(suite_storage.project_directory(), paths[3])
                self.assertEqual(suite_storage.recent_project_directories(),
                                 [paths[3], paths[5], paths[4], paths[2], paths[1]])
                self.assertFalse(any(path.exists() for path in paths))

    def test_storage_settings_persist_and_are_shared_across_apps(self):
        """Save the Projects root and create resources when a project is named."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-image")
            speech = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-tts")
            with isolated_window(*image, root) as (window, _):
                old_settings = QSettings(str(root / "suite.ini"), QSettings.IniFormat)
                old_settings.setValue("directories/images", str(root / "Old images"))
                old_settings.sync()
                settings = StorageDialog(window)
                settings.saved.connect(window.refresh_storage_defaults)
                projects = root / "New workspace"
                self.assertEqual(set(settings.fields), {"projects"})
                settings.fields["projects"].setText(str(projects))
                self.assertFalse(projects.exists())
                settings.accept()
                self.assertEqual(suite_storage.directories(), {"projects": projects})
                self.assertFalse(projects.exists())
                self.assertFalse(old_settings.contains("directories/images"))
                with self.assertRaises(ValueError):
                    suite_storage.save_directories({"projects": "relative"})
                self.assertEqual(suite_storage.project_directory(), projects)
                with isolated_window(*speech, root) as (narrator, _):
                    with patch("modules.qt_menus.QInputDialog.getItem", return_value=("demo-1", True)):
                        self.assertTrue(narrator.new_project())
                    project = projects / "demo-1"
                    self.assertEqual(narrator.project_path.parent, project)
                    self.assertEqual(narrator.project.output_dir, project / "audio")
                    self.assertEqual(list(projects.iterdir()), [project])
                    self.assertEqual({p.name for p in project.iterdir() if p.is_dir()},
                                     {"video", "audio", "images", "markdown", "html", "text"})
                    self.assertEqual(suite_storage.new_project_file("demo-1", ".json"), project / "demo-1.json")
                    with self.assertRaises(FileExistsError):
                        narrator.project.create(projects, "demo-1")
                    with self.assertRaises(ValueError):
                        suite_storage.new_project_file("../outside", ".json")

    def test_suno_library_browsing_before_opening_a_project(self):
        """Show the account library from startup and require a project for downloads."""
        from tests.test_suno_library import FakeSession, result

        spec = next(spec[:3] for spec in self.specs if spec[0] == "suno-ai-music-project")
        module = spec[1]
        track = {"id": "track-1", "title": "Harbor", "duration": 120}

        @asynccontextmanager
        async def connect(**kwargs):
            yield FakeSession([result({"items": [track]}), result({"status": "requires_credit"})])

        def inspect_dialog(dialog):
            self.assertTrue(dialog.worker.wait(5000))
            self.app.processEvents()
            self.assertIsNone(dialog.worker)
            self.assertEqual(dialog.table.rowCount(), 1)
            self.assertEqual(dialog.table.item(0, dialog.TITLE).text(), "Harbor")
            self.assertEqual(dialog.table.item(0, dialog.DOWNLOAD).text(), "Requires credit")
            dialog.table.selectRow(0)
            self.assertEqual(dialog.download_button.isEnabled(), dialog.project is not None)
            self.assertEqual(dialog.table.isColumnHidden(dialog.LOCAL), dialog.project is None)
            if dialog.project is None:
                dialog.download_selected()
                self.assertIsNone(dialog.worker)

        with tempfile.TemporaryDirectory() as directory, isolated_window(*spec, Path(directory)) as (window, _), \
                patch.object(module, "connect_suno", connect), \
                patch.object(module.SunoLibraryDialog, "exec", inspect_dialog), \
                patch.object(module, "import_library_track") as download:
            self.assertTrue(window.library_action.isEnabled())
            self.assertTrue(window.library_button.isEnabled())
            window.library_button.click()
            self.assertIsNone(window.project)
            window._show_project(module.MusicProject.create(directory, "Harbor"))
            window.library_action.trigger()
            download.assert_not_called()

    def test_every_desktop_application_has_standard_file_view_and_help_actions(self):
        """Every GUI can toggle full screen, quit, and show its author credit."""
        self.assertEqual(set(install.APPLICATIONS), {command for command, *_ in self.specs})
        with tempfile.TemporaryDirectory() as directory:
            for command, module, window_class, handlers in self.specs:
                with self.subTest(command=command), isolated_window(
                        command, module, window_class, Path(directory), handlers) as (window, callbacks):
                    menu_bar = window.menuBar()
                    menu_actions = menu_bar.actions()
                    menus = {action.text().replace("&", ""): action.menu() for action in menu_actions}
                    self.assertIn("File", menus)
                    self.assertIn("View", menus)
                    self.assertIn("Help", menus)
                    actions = {action.text().replace("&", ""): action for action in menus["File"].actions()}
                    self.assertIn("Storage Settings…", actions)
                    self.assertEqual("Recent Projects" in actions, bool(handlers) and command != "venice-ai-character-editor")
                    self.assertEqual("Project Browser…" in actions, command != "venice-ai-project-browser")
                    self.assertEqual(
                        actions["Quit"].shortcuts(),
                        QKeySequence.keyBindings(QKeySequence.StandardKey.Quit),
                    )
                    if handlers:
                        for prefix, callback in zip(("New ", "Open "), callbacks):
                            action = next(action for label, action in actions.items() if label.startswith(prefix))
                            self.assertTrue(action.isEnabled())
                            action.trigger()
                            callback.assert_called_once()
                    about_action = next(action for action in menus["Help"].actions()
                                        if action.text().replace("&", "").startswith("About "))
                    with patch.object(QMessageBox, "about") as about:
                        about_action.trigger()
                        self.assertRegex(about.call_args.args[2], r"<p>[^<]+</p><p>Author: Michael Uman</p>")
                    window.show()
                    self.app.processEvents()
                    full_screen_action = next(
                        action for action in menus["View"].actions()
                        if action.text().replace("&", "") == "Toggle Full Screen"
                    )
                    self.assertEqual(full_screen_action.shortcut().toString(), "F11")
                    full_screen_action.trigger()
                    self.app.processEvents()
                    self.assertTrue(window.isFullScreen())
                    full_screen_action.trigger()
                    self.app.processEvents()
                    self.assertFalse(window.isFullScreen())
                    actions["Quit"].trigger()
                    self.assertFalse(window.isVisible())

    def test_video_generator_filters_only_explicitly_uncensored_models(self):
        """Filter the live catalog without guessing from prose or switching the current model."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        models = [
            {"id": "flagged", "model_spec": {"uncensored": True}},
            {"id": "trait", "model_spec": {"traits": ["uncensored"]}},
            {"id": "restricted", "model_spec": {"uncensored": False, "traits": ["uncensored"]}},
            {"id": "unknown", "model_spec": {"description": "Unrestricted duration"}},
        ]
        options = [module.model_option(model) for model in models]
        with tempfile.TemporaryDirectory() as directory:
            with isolated_window(command, module, window_class, Path(directory)) as (window, _):
                mode = window.selected_generation_mode()
                window.catalog[mode] = options
                window.populate_models(options[2])
                window.uncensored_only.setChecked(True)
                self.assertEqual(window.video_model_combo.count(), 2)
                self.assertEqual(window.video_model_combo.currentIndex(), -1)
                self.assertFalse(window.generate_button.isEnabled())
                window.uncensored_only.setChecked(False)
                self.assertEqual(window.selected_video_model(), "restricted")
                window.uncensored_only.setChecked(True)
                window.video_model_combo.setCurrentIndex(window.find_video_model_index("trait"))
                self.assertTrue(window.generate_button.isEnabled())
                window.uncensored_only.setChecked(False)
                self.assertEqual(window.selected_video_model(), "trait")
                window.catalog[mode] = [options[2]]
                window.uncensored_only.setChecked(True)
                self.assertEqual(window.video_model_combo.count(), 0)
                self.assertFalse(window.generate_button.isEnabled())

    def test_video_generator_restores_project_and_clip_plan(self):
        """Reopen an offline reference project and keep its ordered inputs and model settings."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "Harbor" / "Harbor.venice-render.json"
            for name in ("start.png", "a.png", "b.png"):
                Image.new("RGB", (16, 16), "blue").save(root / name)
            model = module.VideoModelOption(
                "test-reference-to-video", "Test", durations=("10s", "5s"), max_reference_images=2,
                resolutions=("720p",),
            )
            with isolated_window(command, module, window_class, root) as (window, _):
                window.populate_models(model)
                window.source_file_edit.setText(str(root / "start.png"))
                window.reference_files = [str(root / "b.png"), str(root / "a.png")]
                window.output_dir_edit.setText(str(root / "renders"))
                window.prompt_input.setPlainText("Waves at dusk")
                window.clip_length_combo.setCurrentIndex(window.clip_length_combo.findData(10))
                window.multiplier_spin.setValue(3)
                with patch("modules.qt_menus.QInputDialog.getItem", return_value=(path.parent.name, True)):
                    self.assertTrue(window.new_project())
            moved = root / "archive" / path.name
            path.parent.rename(moved.parent)
            with isolated_window(command, module, window_class, root) as (window, _):
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(moved), "")) as picker:
                    self.assertTrue(window.open_project())
                    self.assertEqual(picker.call_args.args[2], str(root))
                self.assertEqual(window.selected_video_model(), model.model_id)
                self.assertEqual(window.source_file_edit.text(), str(moved.parent / "images/start.png"))
                self.assertEqual(window.reference_files, [str(moved.parent / "images" / name) for name in ("b.png", "a.png")])
                self.assertEqual(window.output_dir_edit.text(), str(moved.parent / "video"))
                self.assertEqual(window.prompt_input.toPlainText(), "Waves at dusk")
                self.assertEqual(window.current_model_settings()["resolution"], "720p")
                self.assertEqual(window.planned_durations(), [10, 10, 10])
                self.assertEqual(window.output_preview.text(), "Harbor-1.mp4")
                window.clip_length_combo.setCurrentIndex(window.clip_length_combo.findData(0))
                window.output_seconds_spin.setValue(15)
                self.assertEqual(window.planned_durations(), [10, 5])
                self.assertTrue(window.save_project())
            with isolated_window(command, module, window_class, root) as (window, _):
                with patch("modules.qt_menus.QInputDialog.getItem", return_value=("", False)):
                    self.assertFalse(window.new_project())
                with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")) as picker:
                    self.assertFalse(window.open_project())
                    self.assertEqual(picker.call_args.args[2], str(root))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_slideshow_shares_video_generator_project(self):
        """Create, reopen and protect a slideshow alongside a generator render."""
        generator = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-video")
        slideshow = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-slideshow-project")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            name = "River Walk"
            folder = root / name
            with isolated_window(*generator, root) as (video, _), \
                    patch("modules.qt_menus.QInputDialog.getItem", return_value=(name, True)):
                self.assertTrue(video.new_project())
                manifest = video.project_path
            original = manifest.read_bytes()
            clip = folder / "video" / f"{name}-1.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=blue:s=128x128:d=0.2", "-c:v", "libx264", str(clip)], check=True)
            with isolated_window(*slideshow, root) as (window, _), \
                    patch("modules.qt_menus.QInputDialog.getItem", return_value=(name, True)):
                window.new_button.click()
                path = folder / "River-Walk.venice-slideshow-project.json"
                self.assertEqual(window.project.file, path)
                self.assertTrue(path.is_file())
                self.assertEqual(manifest.read_bytes(), original)
                self.assertEqual([item for item in root.iterdir() if item.is_dir()], [folder])
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(clip), "")):
                    window._choose_slide_image()
                self.assertEqual(window.project.slides[0].image_path, f"video/{name}-1.mp4")
                self.assertFalse(window.slide_preview.pixmap_source.isNull())
                with patch.object(window, "_ensure_key") as key:
                    window._generate_missing()
                    key.assert_not_called()
            saved = path.read_bytes()
            with isolated_window(*slideshow, root) as (window, _), \
                    patch("modules.qt_menus.QInputDialog.getItem", return_value=(name, True)), \
                    patch.object(QMessageBox, "warning") as warning:
                window.new_button.click()
                self.assertIsNone(window.project)
                self.assertIn("already exists", warning.call_args.args[2])
                self.assertEqual(path.read_bytes(), saved)
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                    window.open_button.click()
                self.assertEqual(window.project.file, path)
                self.assertEqual(window.project.resolve(window.project.slides[0].image_path), clip)
                self.assertFalse(window.slide_preview.pixmap_source.isNull())
            self.assertEqual(manifest.read_bytes(), original)

    def test_slideshow_model_labels_and_safe_mode(self):
        """Preserve model IDs on refresh and round-trip all three project modes."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-slideshow-project")
        module = spec[1]
        with tempfile.TemporaryDirectory() as directory, isolated_window(*spec, Path(directory)) as (window, _):
            with patch("modules.qt_menus.QInputDialog.getItem", return_value=("Intro", True)):
                window.new_button.click()
            self.assertIsNone(window.safe_mode.currentData())
            selected = window.text_model.currentData()
            window._models_loaded((
                [module.TextImageModel(selected, "Default"), module.TextImageModel("text", "Text", uncensored=True)],
                [module.EditModel("edit", "Edit", uncensored=True)],
            ))
            self.assertEqual(window.text_model.currentData(), selected)
            self.assertNotIn("[Uncensored]", window.text_model.currentText())
            for widget, model_id in ((window.text_model, "text"), (window.ref_model, "edit")):
                self.assertEqual(widget.itemData(0), model_id)
                self.assertTrue(widget.itemText(0).startswith("[Uncensored]"))
            for value in (False, True, None):
                window.safe_mode.setCurrentIndex(window.safe_mode.findData(value))
                window.save_button.click()
                window._open_project(window.project.file)
                self.assertIs(window.project.settings["safe_mode"], value)
                self.assertIs(window.safe_mode.currentData(), value)

    def test_slideshow_missing_srt_prompts_before_replacing_slides(self):
        """Route untimed lyrics to the subtitle editor or explicitly build a timing-only plan."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-slideshow-project")
        with tempfile.TemporaryDirectory() as directory, isolated_window(*spec, Path(directory)) as (window, _):
            with patch("modules.qt_menus.QInputDialog.getItem", return_value=("Intro", True)):
                window.new_button.click()
            window.project.settings["audio_seconds"] = 23.5
            lyrics = Path(directory) / "song.txt"
            lyrics.write_text("[Intro]\nSkip [hold] this line\nA line without timing", encoding="utf-8-sig")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(lyrics), "")):
                window._import_lyrics()
            self.assertEqual(window.lyrics.toPlainText(), "A line without timing")
            window.slide_prompt.setPlainText("A distant lighthouse")
            window.save_button.click()
            saved = window.project.file.read_bytes()
            window.srt.setPlainText("  \n")

            def choose(label):
                def respond():
                    dialog = QApplication.activeModalWidget()
                    for button in dialog.buttons():
                        if button.text().replace("&&", "&") == label:
                            button.click()
                            return
                    dialog.reject()

                QTimer.singleShot(0, respond)
                window._build_plan()

            choose("Cancel")
            self.assertEqual(window.project.file.read_bytes(), saved)
            choose("Open Lyrics & Subtitles")
            self.assertIs(window.tabs.currentWidget(), window.music_page)
            self.assertEqual(window.project.file.read_bytes(), saved)
            self.assertEqual(window.slide_prompt.toPlainText(), "A distant lighthouse")
            choose("Build Timing Only")
            self.assertEqual([slide.duration_seconds for slide in window.project.slides], [10, 10, 3.5])
            self.assertEqual(window.project.settings["lyrics_text"], "A line without timing")
            window.srt.setPlainText("1\n00:00:01,000 --> 00:00:03,000\nA line with timing")
            with patch.object(window, "_confirm_timing_only") as warning:
                window._build_plan()
                warning.assert_not_called()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_slideshow_video_title_reopens_with_full_duration(self):
        """Select a local title clip, reopen its first frame and restore still controls on clear."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-slideshow-project")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "title.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=blue:s=128x128:d=1.2:r=30", "-c:v", "libx264", str(video)], check=True)
            with isolated_window(*spec, root) as (window, _):
                with patch("modules.qt_menus.QInputDialog.getItem", return_value=("Intro", True)):
                    window.new_button.click()
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(video), "")):
                    window._choose_title_image()
                path = window.project.file
                self.assertTrue(window.title_enabled.isChecked())
                self.assertEqual(window.title_image.text(), "video/title.mp4")
                self.assertAlmostEqual(window.title_duration.value(), 1.2)
                self.assertFalse(window.title_duration.isEnabled())
                self.assertFalse(window.title_preview.source.isNull())
                with patch.object(window, "_ensure_key") as key, patch.object(window, "_start_worker") as worker:
                    window._start_generation([], render=True, title=spec[1].title_plan(window.project))
                    worker.assert_called_once()
                    key.assert_not_called()
            with isolated_window(*spec, root) as (window, _):
                window._open_project(path)
                self.assertFalse(window.title_duration.isEnabled())
                self.assertAlmostEqual(window.title_duration.value(), 1.2)
                self.assertFalse(window.title_preview.source.isNull())
                window._clear_title_image()
                self.assertTrue(window.title_duration.isEnabled())

    def test_video_generator_imports_after_project_directory_changes(self):
        """Keep new images with the project after changing Projects and relocating the folder."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = root / "sources"
            sources.mkdir()
            for name in ("start.png", "reference.png", "end.png", "replacement.png"):
                Image.new("RGB", (16, 16), "blue").save(sources / name)
            with isolated_window(command, module, window_class, root) as (window, _):
                model = module.VideoModelOption("test-reference-to-video", "Test", durations=("5s",),
                                                max_reference_images=2)
                window.populate_models(model)
                window.source_file_edit.setText(str(sources / "start.png"))
                with patch("modules.qt_menus.QInputDialog.getItem", return_value=("Harbor", True)):
                    self.assertTrue(window.new_project())
                path = window.project_path
                suite_storage.save_directories({**suite_storage.directories(), "projects": root / "New"})
                window.reference_files = [str(sources / "reference.png")]
                window.model_settings[window.selected_generation_mode(), model.model_id] = {
                    "end_image_url": str(sources / "end.png"),
                }
                self.assertTrue(window.save_project())
                data = json.loads(path.read_text())
                self.assertEqual(data["reference_images"], ["images/reference.png"])
                self.assertEqual(data["model_settings"]["end_image_url"], "images/end.png")

            moved = path.parent.rename(root / "Archive") / path.name
            with isolated_window(command, module, window_class, root) as (window, _):
                self.assertTrue(window.activate_project(moved))
                window.source_file_edit.setText(str(sources / "replacement.png"))
                self.assertTrue(window.save_project())
                self.assertEqual(json.loads(moved.read_text())["starting_image"], "images/replacement.png")
            sources.rename(root / "Offline")
            restored = module.RenderProject.load(moved)
            for value in (restored.starting_image, *restored.reference_images, restored.model_settings["end_image_url"]):
                self.assertEqual(Path(value).parent, moved.parent / "images")
                self.assertEqual(Path(value).read_bytes(), (root / "Offline" / Path(value).name).read_bytes())

    def test_video_generator_mediaman_retry(self):
        """Reopen a local project and retry its staged MP4 without repeating generation."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        server = "https://media.example"
        identifier = "a" * 32
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "Harbor/Harbor.venice-render.json"
            fixture = root / "frame.png"
            Image.new("RGB", (64, 64), "blue").save(fixture)
            queued = []
            attempts = []

            def transfer(parent, title, args):
                """Simulate picker and transfer commands without a real token or server."""
                if args[0] == "browser":
                    if "output" in args:
                        return {"server": server, "container": "library", "folder": "scenes",
                                "filename": "scene.mp4"}
                    return {"server": server, "resources": [{"id": identifier, "filename": "frame.png"}]}
                if args[0] == "download":
                    shutil.copyfile(fixture, args[-1])
                    return None
                attempts.append(Path(args[-1]))
                if len(attempts) == 1:
                    raise RuntimeError("Offline")
                return {"id": "b" * 32, "filename": "scene (2).mp4"}

            def render(worker):
                """Capture the staged image and emit a finished local render."""
                queued.append(worker.source_file)
                worker.image_to_data_url(worker.source_file)
                worker.output_file.write_bytes(b"render")
                worker.finished.emit(str(worker.output_file))

            with (patch.object(module.mediaman, "_run", transfer),
                  patch.object(module.VeniceVideoWorker, "run", render),
                  patch.object(module.VideoWindow, "ensure_api_key", return_value=True),
                  patch.object(QMessageBox, "critical") as error,
                  patch.object(QMessageBox, "information"),
                  patch.object(QMessageBox, "question", return_value=QMessageBox.Yes)):
                with isolated_window(command, module, window_class, root) as (window, _):
                    window.populate_models(module.VideoModelOption("test-image-to-video", "Test", durations=("5s",)))
                    window.prompt_input.setPlainText("Waves at dusk")
                    window.remote_source_button.click()
                    window.remote_output_button.click()
                    with patch("modules.qt_menus.QInputDialog.getItem", return_value=(path.parent.name, True)):
                        window.generate()
                    deadline = time.monotonic() + 5
                    while window.thread is not None and time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(0.01)
                    self.assertIsNone(window.thread)
                    error.assert_called_once()
                    self.assertTrue(attempts[0].is_file())
                    self.assertFalse(queued[0].exists())
                    self.assertIn(identifier, path.read_text())
                    self.assertNotIn(str(queued[0]), path.read_text())
                with isolated_window(command, module, window_class, root) as (window, _):
                    self.assertTrue(window.activate_project(path))
                    self.assertTrue(window.retry_upload_action.isEnabled())
                    window.retry_upload_action.trigger()
                    self.assertEqual(len(queued), 1)
                    self.assertEqual(attempts[0], attempts[1])
                    self.assertFalse(attempts[0].exists())
                    render = module.RenderProject.load(path).renders[0]
                    self.assertNotIn("pending_upload", render)
                    self.assertEqual(module.mediaman.parse(render["output"]), (server, "b" * 32, "scene (2).mp4"))

    def test_video_generator_mediaman_character(self):
        """Use a temporary turnaround without changing the manual clip key on each render."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = module.VideoModelOption("test-reference-to-video", "Test", durations=("5s",),
                                           max_reference_images=1)
            base = "mediaman:https://media.example/v1/resources/"
            character = Character("Mara", "Blue coat", base + "a" * 32 + "#front.png",
                                  side_image_path=base + "b" * 32 + "#side.png")

            def download(parent, title, args):
                """Write a local image fixture for the requested view."""
                Image.new("RGB", (64, 64), "blue").save(args[-1])

            with (isolated_window(command, module, window_class, root) as (window, _),
                  patch.object(window, "character_library", return_value=[character]),
                  patch.object(module.mediaman, "_run", download)):
                window.populate_models(model)
                window.set_character_names(["Mara"])
                window.manual_scenes.setChecked(True)
                window.scene_input.setPlainText("Walking")
                project = window.project_snapshot("Cast", str(root), [])
                prompt, references = window.character_inputs(model, 0)
                self.assertIn("front, side", prompt)
                original = project.manual_clip_paths([5], references)
                for _ in range(2):
                    _, paths = window.stage_images("", references, {})
                    self.assertEqual(len(paths), 1)
                    with Image.open(paths[0]) as image:
                        self.assertEqual(image.size, (1360, 1024))
                    window.clear_images()
                    self.assertFalse(Path(paths[0]).exists())
                    self.assertEqual(project.manual_clip_paths([5], references), original)
                character.side_image_path = base + "c" * 32 + "#side.png"
                self.assertNotEqual(project.manual_clip_paths([5], references), original)

    def test_video_generator_reference_model_aspect_ratio(self):
        """Restore a legacy null ratio and send the selected ratio to both quote and queue."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        model = module.model_option({
            "id": "seedance-2-5-reference-to-video-basic",
            "model_spec": {"constraints": {"model_type": "image-to-video", "durations": [5],
                                           "aspect_ratios": ["21:9", "16:9", "9:16"]}},
        })
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "Legacy.venice-render.json"
            project = module.RenderProject("Legacy", module.IMAGE_TO_VIDEO_MODE, model, str(root),
                                           model_settings={"aspect_ratio": None}, clip_seconds=5)
            project.save(path)
            with isolated_window(command, module, window_class, root) as (window, _):
                self.assertTrue(window.activate_project(path))
                self.assertEqual(window.aspect_ratio_combo.currentData(), "16:9")
                window.aspect_ratio_combo.setCurrentText("9:16")

                def change_settings(dialog):
                    ratio = next(combo for combo in dialog.findChildren(QComboBox) if combo.findData("9:16") >= 0)
                    self.assertEqual(ratio.currentData(), "9:16")
                    ratio.setCurrentText("21:9")
                    dialog.accept()
                    return dialog.result()

                with patch.object(module.VideoSettingsDialog, "exec", change_settings):
                    window.model_settings_button.click()
                self.assertEqual(window.aspect_ratio_combo.currentData(), "21:9")
                self.assertTrue(window.save_project())
                saved = module.RenderProject.load(path)
                self.assertEqual(saved.model_settings["aspect_ratio"], "21:9")
                worker = module.VeniceVideoWorker(
                    api_key="test", prompt="Waves", source_file="", output_file=root / "clip.mp4",
                    video_model=model.model_id, generation_mode=saved.mode, total_seconds=5,
                    segment_durations=[5], video_resolution=None, video_aspect_ratio=saved.model_settings["aspect_ratio"],
                    reference_files=[], retain_intermediate_files=False,
                )
                self.assertEqual(worker.quote_payload(5)["aspect_ratio"], "21:9")
                with patch.object(worker, "queue_video_segment") as queue:
                    worker.generate_video_segment(module.Segment(1, 5, "Waves"), root / "clip.mp4",
                                                  reference_data_urls=["data:image/png;base64,AA=="])
                self.assertEqual(queue.call_args.args[2]["aspect_ratio"], "21:9")
                worker.session.close()
        image_model = module.VideoModelOption("seedance-2-5-image-to-video-basic", "Image")
        self.assertIsNone(module.default_model_settings(image_model, module.IMAGE_TO_VIDEO_MODE)["aspect_ratio"])
        fallback = module.VideoModelOption(model.model_id, "Reference")
        self.assertEqual(module.default_model_settings(fallback, module.IMAGE_TO_VIDEO_MODE)["aspect_ratio"], "16:9")

    def test_video_generator_character_references(self):
        """Keep scoped character selections and tag sheets after manually chosen images."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "Cast/Cast.venice-render.json"
            Image.new("RGB", (16, 16), "blue").save(root / "background.png")
            model = module.VideoModelOption(
                "seedance-reference-to-video", "Test", durations=("5s",), max_reference_images=2,
            )
            with isolated_window(command, module, window_class, root) as (window, _):
                window.populate_models(model)
                window.output_dir_edit.setText(str(root / "exports"))
                window.reference_files = [str(root / "background.png")]
                with patch("modules.qt_menus.QInputDialog.getItem", return_value=(path.parent.name, True)):
                    self.assertTrue(window.new_project())
                paths = character_project_paths(path)
                self.assertEqual(paths.root, path.parent)
                for view in ("front", "side"):
                    Image.new("RGB", (16, 16), "red").save(root / f"{view}.png")
                save_characters([Character("Mara", "Red coat", str(root / "front.png"),
                                           side_image_path=str(root / "side.png"))], paths.character_library)
                shared = [Character("Mara", "Blue coat")]

                def check_characters(dialog):
                    items = dialog.findChild(QListWidget)
                    self.assertEqual([items.item(i).text() for i in range(items.count())],
                                     ["Mara", "Mara (Project)"])
                    for index in range(items.count()):
                        items.item(index).setCheckState(Qt.Checked)
                    return QDialog.Accepted

                with patch.object(window, "character_library", return_value=load_project_characters(paths, shared)), \
                        patch.object(QDialog, "exec", check_characters):
                    window.choose_characters()
                self.assertTrue(window.save_project())
            with isolated_window(command, module, window_class, root) as (window, _):
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                    self.assertTrue(window.open_project())
                self.assertEqual(window.character_names, ["Mara", "project:Mara"])
                self.assertEqual(window.reference_files, [str(path.parent / "images/background.png")])
                with patch.object(window, "character_library", return_value=load_project_characters(paths, shared)):
                    prompt, images = window.character_inputs(model, 1)
                    self.assertEqual(len(images), 1)
                    self.assertEqual(Path(images[0]).parent, paths.character_images / ".reference-sheets")
                    self.assertIn("Mara: Red coat. Match identity and appearance to <Image 2>", prompt)
                    self.assertIn("front, side", prompt)
                    self.assertIn("Mara: Blue coat", prompt)
                    window.set_character_names(["project:Missing"])
                    with self.assertRaisesRegex(ValueError, "missing"):
                        window.character_inputs(model, 1)
                    window.set_character_names(["Mara", "project:Mara"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg and FFprobe")
    def test_video_generator_uses_last_frame_and_reports_second_queue_failure(self):
        """The last quarter-second differs from the frame half a second before the end."""
        _, module, _, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "start.png"
            Image.new("RGB", (64, 64), "green").save(source)
            clip = root / "fixture.mp4"
            subprocess.run([
                "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x64:d=0.75:r=12",
                "-f", "lavfi", "-i", "color=blue:s=64x64:d=0.25:r=12",
                "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", str(clip),
            ], check=True)
            worker = module.VeniceVideoWorker(
                api_key="test", prompt="A color change", source_file=source, output_file=root / "result.mp4",
                video_model="test-image-to-video", generation_mode=module.IMAGE_TO_VIDEO_MODE,
                total_seconds=2, segment_durations=[1, 1], video_resolution=None, video_aspect_ratio=None,
                reference_files=[], retain_intermediate_files=False,
            )
            errors = []
            worker.failed.connect(errors.append)
            segments = [module.Segment(1, 1, "Change color"), module.Segment(2, 1, "Continue")]
            rejected = module.VeniceAPIError(422, module.VIDEO_QUEUE_URL, '{"error":"Content policy"}')
            with (patch.object(worker, "estimate_generation_cost"),
                  patch.object(worker, "segment_story", return_value=segments),
                  patch.object(worker, "post_json", side_effect=[{"queue_id": "first"}, rejected]) as post,
                  patch.object(worker, "poll_video_job", side_effect=lambda **kw: shutil.copyfile(clip, kw["output_path"]))):
                worker.run()
            self.assertEqual(post.call_count, 2)
            data_url = post.call_args.args[1]["image_url"]
            with Image.open(BytesIO(base64.b64decode(data_url.split(",", 1)[1]))) as frame:
                red, _, blue = frame.convert("RGB").getpixel((32, 32))
                self.assertGreater(blue, red)
            self.assertIn("Segment 2 of 2 failed during queue", errors[0])
            self.assertIn("Content policy", errors[0])

    def test_video_generator_stops_polling_terminal_errors(self):
        """A final provider failure must not be treated as a transient HTTP 500 or 503."""
        _, module, _, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        worker = module.VeniceVideoWorker(
            api_key="test", prompt="Waves", source_file="", output_file="unused.mp4",
            video_model="test-text-to-video", generation_mode=module.TEXT_TO_VIDEO_MODE,
            total_seconds=2, segment_durations=[1, 1], video_resolution=None, video_aspect_ratio=None,
            reference_files=[], retain_intermediate_files=False,
        )
        self.addCleanup(worker.session.close)
        for status, body in ((500, {"credits_refunded": False}), (503, {"error": {"credits_refunded": True}}),
                             (500, {"retryable": False}), (500, {"error": {"type": "provider_content_policy"}})):
            with self.subTest(status=status, body=body):
                response = Mock(ok=False, status_code=status, headers={}, json=lambda: body)
                with (patch.object(worker.session, "post", return_value=response) as poll,
                      patch.object(worker, "wait_or_cancel", side_effect=AssertionError("Unexpected retry"))):
                    with self.assertRaises(module.VeniceAPIError) as error:
                        worker.poll_video_job("second", module.Segment(2, 1, "Continue"), Path("unused.mp4"),
                                              worker.video_model, None)
                    self.assertEqual(json.loads(error.exception.body), body)
                    poll.assert_called_once()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg and FFprobe")
    def test_video_generator_manual_scenes(self):
        """Review a plan, reuse a saved clip, render one authored prompt and assemble locally."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "Manual" / "Manual.venice-render.json"
            plan = root / "previous-segments.json"
            clip = root / "previous-segment-01.mp4"
            subprocess.run([
                "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=64x64:d=1",
                "-c:v", "libx264", str(clip),
            ], check=True)
            model = module.VideoModelOption("test-text-to-video", "Test", durations=("1s",))
            plan.write_text(json.dumps([
                {"model": model.model_id, "mode": module.TEXT_TO_VIDEO_MODE, "duration": "1s",
                 "description": f"Wave {n}", "final_frame": f"Shore {n}"} for n in (1, 2)
            ]))
            queued = []

            def queue(worker, segment, output_path, payload):
                queued.append(payload)
                shutil.copyfile(clip, output_path)

            def wait_for_worker(window):
                deadline = time.monotonic() + 10
                while window.thread is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.assertIsNone(window.thread)

            with (patch.object(module.VideoWindow, "ensure_api_key", return_value=True) as credentials,
                  patch.object(module.VeniceVideoWorker, "post_json", return_value={"quote": 1}) as post,
                  patch.object(module.VeniceVideoWorker, "queue_video_segment", queue),
                  patch.object(QMessageBox, "information"), patch.object(QMessageBox, "critical") as error):
                with isolated_window(command, module, window_class, root) as (window, _):
                    window.generation_mode_combo.setCurrentIndex(1)
                    window.populate_models(model)
                    window.multiplier_spin.setValue(2)
                    window.prompt_input.setPlainText("Original overview")
                    window.manual_scenes.setChecked(True)
                    window.output_dir_edit.setText(str(root))
                    with patch("modules.qt_menus.QInputDialog.getItem", return_value=(project.parent.name, True)):
                        self.assertTrue(window.new_project())
                    with (patch.object(QFileDialog, "getOpenFileName", return_value=(str(plan), "")),
                          patch.object(QMessageBox, "question", return_value=QMessageBox.Yes)):
                        window.load_scene_plan_button.click()
                    post.assert_not_called()
                    self.assertEqual(window.scene_combo.currentText(), "Scene 2 · 1–2 s")
                    self.assertIn("Wave 2", window.scene_input.toPlainText())
                    self.assertIn("Shore 2", window.scene_input.toPlainText())
                    window.scene_input.setPlainText("A boat drifts into view.")
                    window.generate_button.click()
                    wait_for_worker(window)
                    self.assertEqual([item["prompt"] for item in queued], ["A boat drifts into view."])
                    post.assert_called_once()
                    self.assertEqual(post.call_args.args[0], module.VIDEO_QUOTE_URL)
                    self.assertFalse((project.parent / "video" / "Manual-1.mp4").exists())
                with isolated_window(command, module, window_class, root) as (window, _):
                    self.assertTrue(window.activate_project(project))
                    self.assertTrue(window.manual_scenes.isChecked())
                    self.assertEqual(window.scene_input.toPlainText(), "A boat drifts into view.")
                    window.assemble_button.click()
                    wait_for_worker(window)
                    error.assert_not_called()
                    credentials.assert_called_once()
                    post.assert_called_once()
                    self.assertEqual(len(queued), 1)
                    saved = module.RenderProject.load(project)
                    self.assertEqual(saved.prompt, "Original overview")
                    self.assertEqual(saved.renders[0]["segment_prompts"], saved.scene_prompts)
                    self.assertTrue((project.parent / "video" / "Manual-1.mp4").is_file())
                    self.assertTrue(clip.is_file())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg and FFprobe")
    def test_video_generator_manual_reference_continuation(self):
        """Reuse a reference-only clip and retain its references alongside the last frame."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "Harbor.venice-render.json"
            reference = root / "boat.png"
            start = root / "harbor.png"
            Image.new("RGB", (64, 64), "red").save(reference)
            Image.new("RGB", (64, 64), "green").save(start)
            clip = root / "fixture.mp4"
            subprocess.run([
                "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=64x64:d=1",
                "-c:v", "libx264", str(clip),
            ], check=True)
            model = module.VideoModelOption(
                "minimax-h3-hyper-reference-to-video", "Test", durations=("1s",), max_reference_images=7,
            )
            project = module.RenderProject(
                "Harbor", module.IMAGE_TO_VIDEO_MODE, model, str(root), reference_images=[str(reference)],
                clip_seconds=1, multiplier=2, manual_scenes=True, scene_prompts=["Depart", "Return"],
            )
            queued = []

            def queue(worker, segment, output_path, payload):
                queued.append(payload)
                shutil.copyfile(clip, output_path)

            def render(window):
                window.generate_button.click()
                deadline = time.monotonic() + 10
                while window.thread is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.assertIsNone(window.thread)

            with (patch.object(module.VideoWindow, "ensure_api_key", return_value=True),
                  patch.object(module.VeniceVideoWorker, "estimate_generation_cost"),
                  patch.object(module.VeniceVideoWorker, "queue_video_segment", queue),
                  patch.object(QMessageBox, "critical") as error, patch.object(QMessageBox, "warning") as warning,
                  isolated_window(command, module, window_class, root) as (window, _)):
                self.assertTrue(window.activate_project(path, project))
                window.restore_project(project)
                self.assertTrue(window.continue_from_previous.isEnabled())
                render(window)
                original = window.project.manual_clip_paths([1, 1], [reference])
                window.continue_from_previous.setChecked(True)
                render(window)
                saved = module.RenderProject.load(path)
                self.assertTrue(saved.continue_from_previous)
                chained = saved.manual_clip_paths([1, 1], [reference])
                self.assertEqual(chained[0], original[0])
                self.assertNotEqual(chained[1], original[1])
                window.source_file_edit.setText(str(start))
                self.assertFalse(window.continue_from_previous.isEnabled())
                window.scene_combo.setCurrentIndex(0)
                render(window)
                render(window)
                error.assert_not_called()
                warning.assert_not_called()
                self.assertEqual([item["prompt"] for item in queued], ["Depart", "Return"] * 2)
                self.assertNotIn("image_url", queued[0])
                self.assertEqual(queued[2]["image_url"], module.VeniceVideoWorker.image_to_data_url(start))
                for payload in queued:
                    self.assertEqual(payload["reference_image_urls"], [module.VeniceVideoWorker.image_to_data_url(reference)])
                for index in (1, 3):
                    data = queued[index]["image_url"].split(",", 1)[1]
                    with Image.open(BytesIO(base64.b64decode(data))) as frame:
                        red, _, blue = frame.convert("RGB").getpixel((32, 32))
                        self.assertGreater(blue, red)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg and FFprobe")
    def test_video_generator_stitches_and_numbers_successful_renders(self):
        """Run the worker with local clips and verify the saved history across failure and restart."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-video")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "Harbor/Harbor.venice-render.json"
            clip = root / "fixture.mp4"
            subprocess.run([
                "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=64x64:d=1",
                "-c:v", "libx264", str(clip),
            ], check=True)
            queued = []
            concepts = []

            def post_json(worker, url, payload):
                if url == module.VIDEO_QUOTE_URL:
                    return {"quote": 1}
                concepts.append(payload["messages"][-1]["content"])
                segments = [{"description": f"Part {i}"} for i in range(len(worker.segment_durations))]
                return {"choices": [{"message": {"content": json.dumps(segments)}}]}

            def queue(worker, segment, output_path, payload):
                queued.append(payload)
                shutil.copyfile(clip, output_path)

            def render(window):
                window.generate()
                deadline = time.monotonic() + 10
                while window.thread is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.assertIsNone(window.thread)

            with patch.object(module.VideoWindow, "character_library", return_value=[Character("Mara", "Blue coat")]), \
                    patch.object(module.VideoWindow, "ensure_api_key", return_value=True), \
                    patch.object(module.VeniceVideoWorker, "post_json", post_json), \
                    patch.object(module.VeniceVideoWorker, "queue_video_segment", queue), \
                    patch.object(QMessageBox, "information"), patch.object(QMessageBox, "critical") as error:
                with isolated_window(command, module, window_class, root) as (window, _):
                    window.generation_mode_combo.setCurrentIndex(1)
                    window.populate_models(module.VideoModelOption("test-text-to-video", "Test", durations=("1s",)))
                    window.multiplier_spin.setValue(3)
                    window.prompt_input.setPlainText("First prompt")
                    window.set_character_names(["Mara"])
                    with patch("modules.qt_menus.QInputDialog.getItem", return_value=(path.parent.name, True)):
                        render(window)
                    error.assert_not_called()
                    self.assertEqual([item["duration"] for item in queued], ["1s"] * 3)
                    self.assertIn("Mara: Blue coat", concepts[0])
                    self.assertTrue(all("Mara: Blue coat" in item["prompt"] for item in queued))
                    self.assertTrue(all("reference_image_urls" not in item for item in queued))
                    duration = subprocess.check_output([
                        "ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(path.parent / "video" / "Harbor-1.mp4"),
                    ])
                    self.assertAlmostEqual(float(duration), 3, delta=0.1)
                with isolated_window(command, module, window_class, root) as (window, _):
                    with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                        self.assertTrue(window.open_project())
                    self.assertEqual(window.selected_generation_mode(), module.TEXT_TO_VIDEO_MODE)
                    window.project_name_edit.setText("Harbor Light")
                    window.prompt_input.setPlainText("Second prompt")
                    window.multiplier_spin.setValue(1)
                    with patch.object(module.VeniceVideoWorker, "queue_video_segment", side_effect=RuntimeError("Failed")):
                        render(window)
                    error.assert_called_once()
                    self.assertEqual(window.output_preview.text(), "Harbor Light-2.mp4")
                    self.assertFalse((path.parent / "video" / "Harbor Light-2.mp4").exists())
                    render(window)
                    self.assertTrue((path.parent / "video" / "Harbor Light-2.mp4").is_file())
                    self.assertEqual(json.loads(path.read_text())["name"], "Harbor Light")
                    history = json.loads(path.read_text())["renders"]
                    self.assertEqual([item["index"] for item in history], [1, 2])
                    self.assertEqual([item["prompt"] for item in history], ["First prompt", "Second prompt"])
                    self.assertEqual(history[0]["segment_prompts"], [item["prompt"] for item in queued[:3]])
                    self.assertEqual(history[1]["character_names"], ["Mara"])
                    (path.parent / "video" / "Harbor Light-3.mp4").touch()
                    self.assertEqual(window.project.next_output()[0], 4)

    def test_image_generator_creates_and_reopens_native_project(self):
        """New Project works from a fresh installation with no output directory selected."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-image")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _):
                path = root / "new-image/new-image.venice-image-project.json"
                with patch("modules.qt_menus.QInputDialog.getItem", return_value=(path.parent.name, True)):
                    self.assertTrue(window.new_project())
                self.assertEqual(window.project_path, path)
                self.assertEqual(window.project_output()[0], str(path.parent / "images"))
                window.close_project()
                self.assertIsNone(window.project_path)
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                    window.open_project()
                self.assertEqual(window.project_path, path)

    def test_image_generator_marks_uncensored_models_without_changing_request_ids(self):
        """Use Venice's explicit flag for both model types and keep display tags out of requests."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-image")
        models = module.extract_image_models({"data": [
            {"id": module.DEFAULT_MODEL, "model_spec": {"name": "Venice SD35"}},
            {"id": "chroma", "model_spec": {"name": "Chroma", "uncensored": True}},
            {"id": "other", "model_spec": {"uncensored": False}},
        ]})
        models.extend(module.extract_image_models({"data": [
            {"id": "edit", "type": "inpaint", "model_spec": {"uncensored": True, "constraints": {"maxInputImages": 2}}},
        ]}, "inpaint"))
        with tempfile.TemporaryDirectory() as directory:
            with isolated_window(command, module, window_class, Path(directory)) as (window, _):
                window.metadata_loaded(models, [])
                self.assertEqual(window.selected_model(), module.DEFAULT_MODEL)
                self.assertEqual(window.model_combo.itemText(0), "[Uncensored] Chroma (chroma)")
                self.assertNotIn("[Uncensored]", window.model_combo.itemText(window.find_model_index("other")))
                window.model_combo.setCurrentIndex(0)
                self.assertEqual(window.generation_payload()["model"], "chroma")
                window.save_settings()
                self.assertEqual(window.settings.value("generation_form/model"), "chroma")
                window.metadata_loaded(models, [])
                self.assertEqual(window.selected_model(), "chroma")
                window.model_combo.setCurrentIndex(window.find_model_index("edit"))
                self.assertEqual(window.model_combo.currentText(), "[Uncensored] edit [Image-to-image]")
                self.assertEqual(window.edit_payload()["modelId"], "edit")
                self.assertEqual(window.selected_model_option().max_input_images, 2)
                window.model_combo.setEditText("manual-id")
                self.assertEqual(window.selected_model(), "manual-id")
                self.assertFalse(window.selected_model_option().uncensored)

    def test_image_generator_reports_blank_and_partial_responses(self):
        """Keep usable variants and report policy flags and blank frames without retrying."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-image")

        def png(color):
            buffer = BytesIO()
            Image.new("RGBA", (16, 16), color).save(buffer, format="PNG")
            return base64.b64encode(buffer.getvalue()).decode("ascii")

        black = png((0, 0, 0, 255))
        transparent = png((255, 0, 0, 0))
        valid = png((0, 0, 1, 255))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker = module.ImageGenerationWorker("offline", {"variants": 4}, root, "test", "png", "")
            saved, failed = Mock(), Mock()
            worker.finished.connect(saved)
            worker.failed.connect(failed)
            response = Mock(ok=True, headers={"x-venice-is-content-violation": "true"})
            response.json.return_value = {"images": [black, valid, transparent], "content_policy_violation_count": 1}
            with patch.object(module.requests, "post", return_value=response) as post:
                worker.run()
                post.assert_called_once()
            failed.assert_not_called()
            paths, prompt, warning = saved.call_args.args
            self.assertEqual(len(paths), 1)
            self.assertEqual(Path(paths[0]).read_bytes(), base64.b64decode(valid))
            self.assertIn("content policy", warning)
            self.assertIn("entirely black", warning)
            self.assertIn("fully transparent", warning)
            self.assertIn("3 of 4", warning)
            with isolated_window(command, module, window_class, root) as (window, _):
                with patch.object(QMessageBox, "warning") as dialog:
                    window.generation_finished(paths, prompt, warning)
                self.assertIn(warning, dialog.call_args.args[2])
                self.assertEqual(window.output_list.count(), 1)

            saved.reset_mock()
            response.headers = {}
            response.json.return_value = {"images": [black, "invalid!"]}
            with patch.object(module.requests, "post", return_value=response) as post:
                worker.run()
                post.assert_called_once()
            saved.assert_not_called()
            self.assertIn("entirely black", failed.call_args.args[0])
            self.assertNotIn("content policy", failed.call_args.args[0])
            self.assertEqual(list(root.glob("*.png")), [Path(paths[0])])

    def test_every_application_switches_and_remembers_its_file_theme(self):
        """Exercise both File → Theme actions and restore the selection on the next launch."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, (command, module, window_class, _) in enumerate(self.specs):
                with self.subTest(command=command):
                    with isolated_window(command, module, window_class, root) as (window, _):
                        file_actions = window.file_menu.actions()
                        theme_action = next(action for action in file_actions if action.text().replace("&", "") == "Theme")
                        theme_menu = theme_action.menu()
                        self.assertEqual([action.text() for action in theme_menu.actions()], ["Light", "Dark"])
                        stylesheets = {}
                        for theme in ("light", "dark"):
                            window.theme_actions[theme].trigger()
                            self.app.processEvents()
                            self.assertTrue(window.theme_actions[theme].isChecked())
                            self.assertEqual(self.app.palette().color(QPalette.Window), theme_palette(theme).color(QPalette.Window))
                            stylesheets[theme] = window.styleSheet()
                        if stylesheets["dark"]:
                            self.assertNotEqual(stylesheets["light"], stylesheets["dark"])
                        selected = "light" if index % 2 == 0 else "dark"
                        window.theme_actions[selected].trigger()
                    self.app.setPalette(theme_palette("dark" if selected == "light" else "light"))
                    with isolated_window(command, module, window_class, root) as (reopened, _):
                        self.assertTrue(reopened.theme_actions[selected].isChecked())
                        self.assertEqual(self.app.palette().color(QPalette.Window), theme_palette(selected).color(QPalette.Window))

    def test_illustrated_story_add_image(self):
        """Cancel preserves the draft and cursor. OK inserts one undoable image reference."""
        command, module, window_class, _ = next(
            spec for spec in self.specs if spec[0] == "venice-ai-illustrated-story")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard), \
                tempfile.TemporaryDirectory() as directory, \
                isolated_window(command, module, window_class, Path(directory)) as (window, _):
            root = Path(directory)
            source = root / "story.md"
            original = "# Story\n\n\n\nThe boat."
            source.write_text(original, encoding="utf-8")
            image = root / "red boat.png"
            Image.new("RGB", (160, 120), "red").save(image)
            with patch.object(window, "_start_preview") as preview, \
                    patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")):
                window.open_button.click()
                preview.reset_mock()
                cursor = window.editor.textCursor()
                position = len("# Story\n\n")
                cursor.setPosition(position)
                window.editor.setTextCursor(cursor)

                def fill_dialog(dialog):
                    dialog.path.setText(str(image))
                    dialog.alignment.setCurrentText("Right")
                    dialog.wrap.setChecked(True)
                    dialog.image_width.setText("40%")
                    dialog.image_height.setText("2in")

                def cancel(dialog):
                    fill_dialog(dialog)
                    dialog.reject()
                    return dialog.result()

                with patch.object(module.AddImageDialog, "exec", cancel):
                    window.add_image_button.click()
                self.assertEqual(window.editor.toPlainText(), original)
                self.assertEqual(window.editor.textCursor().position(), position)
                self.assertFalse(window.editor.document().isModified())
                preview.assert_not_called()

                def accept(dialog):
                    fill_dialog(dialog)
                    dialog.image_height.setText("-1in")
                    dialog.accept()
                    self.assertEqual(dialog.result(), QDialog.Rejected)
                    self.assertIn("Invalid image dimension", dialog.error.text())
                    dialog.image_height.setText("2in")
                    dialog.accept()
                    return dialog.result()

                with patch.object(module.AddImageDialog, "exec", accept):
                    window.add_image_button.click()
                expected = '![red boat](red%20boat.png){width="40%" height="2in" align="right" wrap="true"}'
                self.assertEqual(window.editor.toPlainText(), original[:position] + expected + original[position:])
                self.assertEqual(source.read_text(encoding="utf-8"), original)
                preview.assert_called_once()
                window.editor.undo()
                self.assertEqual(window.editor.toPlainText(), original)
                self.assertFalse(window.editor.document().isModified())

    def test_illustrated_story_refresh_preserves_page(self):
        """Keep the reviewed page across edits and reloads, and clamp it when pages disappear."""
        command, module, window_class, _ = next(
            spec for spec in self.specs if spec[0] == "venice-ai-illustrated-story")
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(QMessageBox, "question", return_value=QMessageBox.Discard), \
                isolated_window(command, module, window_class, Path(directory)) as (window, _):
            root = Path(directory)
            source = root / "story.md"
            source.write_text("First\n\n---\n\nSecond\n\n---\n\nThird", encoding="utf-8")
            window.show()

            def check_preview(page, total):
                window._worker.wait()
                QApplication.processEvents()
                self.assertEqual(window.document.pageCount(), total)
                self.assertEqual(window.navigator.currentPage(), page - 1)
                self.assertEqual(window.page.value(), page)
                self.assertEqual(window.previous.isEnabled(), page > 1)
                self.assertEqual(window.next.isEnabled(), page < total)

            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")):
                window.open_button.click()
            check_preview(1, 3)
            window.next.click()
            window.refresh_button.click()
            check_preview(2, 3)
            window.colorize_checkbox.click()
            check_preview(2, 3)
            window.page.setValue(3)
            window.editor.appendPlainText("More text")
            window.refresh_button.click()
            check_preview(3, 3)
            window.editor.setPlainText("First\n\n---\n\nSecond")
            window.refresh_button.click()
            check_preview(2, 2)
            other = root / "other.md"
            other.write_text("New story\n\n---\n\nNext page", encoding="utf-8")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(other), "")):
                window.open_button.click()
            check_preview(1, 2)

            with patch("modules.qt_menus.QInputDialog.getItem", return_value=("Harbor", True)):
                window.new_project_button.click()
            window.editor.setPlainText("First\n\n---\n\nSecond")
            window.save_button.click()
            window.refresh_button.click()
            check_preview(1, 2)
            window.next.click()
            window.refresh_button.click()
            check_preview(2, 2)

    def test_illustrated_story_colorize(self):
        """Toggle dictionary styling on an unsaved draft and export the reviewed pages."""
        command, module, window_class, _ = next(
            spec for spec in self.specs if spec[0] == "venice-ai-illustrated-story")
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(QMessageBox, "question", return_value=QMessageBox.Discard), \
                ExitStack() as stack:
            root = Path(directory)
            source = root / "story.md"
            source.write_text("The boat.", encoding="utf-8")
            library = DictionaryLibrary(root / "venice-ai-tools" / "dictionaries")
            library.store("Harbor", "", json.dumps({"groups": [{
                "name": "Water", "patterns": ["boat"], "style": {"color": "blue"},
            }]}))
            window, _ = stack.enter_context(isolated_window(command, module, window_class, root))
            menu = window.dictionary_menu
            self.assertEqual(menu.active.name, "Harbor")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")):
                window.open_button.click()
            window._worker.wait()
            QApplication.processEvents()
            self.assertFalse(window.colorize_checkbox.isChecked())
            window.editor.insertPlainText("A boat. ")
            draft = window.editor.toPlainText()
            window.colorize_checkbox.click()
            self.assertFalse(window.export_action.isEnabled())
            window._worker.wait()
            QApplication.processEvents()
            self.assertEqual(window._preview_groups, menu.groups)
            self.assertEqual(window.document.getAllText(0).text().strip(), draft)
            self.assertTrue(window.editor.document().isModified())
            output = root / "story.pdf"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(output), "")):
                window.export_button.click()
            self.assertEqual(output.read_bytes(), window._preview.read_bytes())
            menu.use_menu.actions()[0].trigger()
            self.assertEqual(menu.active.name, "Sample")
            window._worker.wait()
            QApplication.processEvents()
            self.assertEqual(window._preview_groups, menu.groups)
            window.colorize_checkbox.click()
            window._worker.wait()
            QApplication.processEvents()
            self.assertIsNone(window._preview_groups)
            self.assertEqual(window.editor.toPlainText(), draft)
            self.assertEqual(source.read_text(encoding="utf-8"), "The boat.")

    def test_illustrated_story_finishes_preview_before_releasing_worker(self):
        """Insert a project image and wait for thread cleanup before enabling the editor."""
        command, module, window_class, _ = next(
            spec for spec in self.specs if spec[0] == "venice-ai-illustrated-story")
        with tempfile.TemporaryDirectory() as directory, \
                isolated_window(command, module, window_class, Path(directory)) as (window, _):
            root = Path(directory)
            image = root / "boat.png"
            Image.new("RGB", (160, 120), "blue").save(image)
            with patch("modules.qt_menus.QInputDialog.getItem", return_value=("Harbor", True)):
                window.new_project_button.click()
            window.editor.setPlainText("# Harbor\n\n")
            window.editor.moveCursor(QTextCursor.End)

            def insert(dialog):
                dialog.path.setText(str(image))
                dialog.accept()
                return dialog.result()

            loop = QEventLoop()
            exited = Event()
            finished = []

            def delay_exit():
                """Keep the worker in its finished signal while the GUI handles completion."""
                time.sleep(0.05)
                exited.set()

            class DelayedPreviewWorker(module.PreviewWorker):
                """Delay shutdown after the window has connected its completion handler."""

                def start(self):
                    """Connect the delay before the real preview thread starts."""
                    self.finished.connect(delay_exit, Qt.DirectConnection)
                    super().start()

            complete = window._preview_finished

            def check_exit():
                """Record the worker state at the end of the GUI completion handler."""
                complete()
                finished.append(exited.is_set())
                loop.quit()

            with patch.object(window, "_preview_finished", check_exit), \
                    patch.object(module, "PreviewWorker", DelayedPreviewWorker), \
                    patch.object(module.AddImageDialog, "exec", insert):
                window.add_image_button.click()
                worker = window._worker
                QTimer.singleShot(10000, loop.quit)
                loop.exec()
                if not exited.is_set():
                    worker.wait(10000)
            self.assertEqual(finished, [True])
            self.assertIsNone(window._worker)
            self.assertTrue(window.add_image_button.isEnabled())
            self.assertTrue(window.export_button.isEnabled())
            self.assertEqual((window.project.root / "images/boat.png").read_bytes(), image.read_bytes())
            self.assertIn("../images/boat.png", window.project.draft.read_text())

    def test_narration_windows_fit_styled_layout_at_startup(self):
        """Fit the preferred layout and keep controls reachable on smaller displays."""
        with tempfile.TemporaryDirectory() as directory:
            for command, module, window_class, _ in self.specs:
                if command not in ("venice-ai-story-writer", "venice-ai-tts"):
                    continue
                for width, height in ((2560, 1600), (2560, 480), (640, 480)):
                    bounds = QRect(0, 0, width, height)
                    with self.subTest(command=command, bounds=bounds), \
                            patch("modules.qt_window.available_screen_geometry", return_value=bounds), \
                            isolated_window(command, module, window_class, Path(directory)) as (window, _):
                        window.show()
                        self.app.processEvents()
                        scroll = window.centralWidget()
                        self.assertLessEqual(window.frameGeometry().width(), width)
                        self.assertLessEqual(window.frameGeometry().height(), height)
                        if width == 640:
                            self.assertGreater(scroll.horizontalScrollBar().maximum(), 0)
                        else:
                            self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                        if height == 1600:
                            self.assertEqual(scroll.verticalScrollBar().maximum(), 0)
                            self.assertEqual(scroll.viewport().size(), scroll.widget().sizeHint())
                        else:
                            self.assertGreater(scroll.verticalScrollBar().maximum(), 0)

    def test_story_writer_project_saves_numbered_responses_and_restores_context(self):
        """Drive the project controls and chat worker with local responses across a reopen."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-story-writer")
        with tempfile.TemporaryDirectory() as directory, \
                isolated_window(command, module, window_class, Path(directory)) as (window, _):
            root = Path(directory) / "Harbor"
            markdown = root / "markdown"
            html = root / "html"
            with patch("modules.qt_menus.QInputDialog.getItem", return_value=("Harbor", True)):
                window.new_project_button.click()
            window.models_loaded_once = True
            window.api_key_edit.setText("fixture")

            def send(prompt, response):
                window.prompt_input.setPlainText(prompt)
                result = Mock()
                result.json.return_value = {"choices": [{"message": {"content": response}}]}
                with patch.object(module, "require_venice_api_key", return_value="fixture"), \
                        patch.object(module.requests, "post", return_value=result) as post:
                    window.send_button.click()
                    deadline = time.monotonic() + 5
                    while window.thread and time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(0.01)
                    self.assertIsNone(window.thread)
                    return post.call_args.kwargs["json"]["messages"]

            self.assertTrue(window.md_checkbox.isChecked())
            self.assertTrue(window.html_checkbox.isChecked())
            send("Begin", "# First")
            self.assertEqual((markdown / "Harbor-1.md").read_text(), "# First")
            first_html = (html / "Harbor-1.html").read_text()
            self.assertIn("<h1>First</h1>", first_html)
            self.assertNotIn("Begin", first_html)
            window.html_checkbox.click()
            send("Continue", "# Second")
            self.assertEqual((markdown / "Harbor-2.md").read_text(), "# Second")
            self.assertFalse((html / "Harbor-2.html").exists())
            window.html_checkbox.click()
            window.md_checkbox.click()
            window.html_checkbox.click()
            self.assertTrue(window.html_checkbox.isChecked())
            with patch.object(QFileDialog, "getExistingDirectory", return_value=directory):
                window.export_directory_button.click()
            window.prompt_input.setPlainText("Next draft")
            window.close_project_action.trigger()
            with patch.object(QFileDialog, "getExistingDirectory", return_value=str(root)):
                window.open_project_button.click()
            self.assertEqual(window.prompt_input.toPlainText(), "Next draft")
            self.assertEqual(window.story_markdown(), "# Second")
            self.assertEqual(window.last_save_directory(), Path(directory))
            self.assertFalse(window.md_checkbox.isChecked())
            self.assertTrue(window.html_checkbox.isChecked())
            messages = send("Finish", "# Third")
            self.assertEqual([message["content"] for message in messages[-5:]],
                             ["Begin", "# First", "Continue", "# Second", "Finish"])
            third_html = (html / "Harbor-3.html").read_text()
            self.assertIn("<h1>Third</h1>", third_html)
            self.assertNotIn("Finish", third_html)
            self.assertNotIn("Second", third_html)
            self.assertFalse((markdown / "Harbor-3.md").exists())
            self.assertEqual([window.tabs.tabText(i) for i in range(2)], ["Story", "History"])
            self.assertIs(window.tabs.currentWidget(), window.story_tab)
            window.tabs.setCurrentWidget(window.history_tab)
            self.assertEqual(window.history_list.count(), 3)
            self.assertEqual(window.history_list.currentRow(), 2)
            self.assertTrue(window.history_prompt.isHidden())
            window.history_list.setCurrentRow(0)
            self.assertEqual(window.history_response.toPlainText(), "First")
            window.show_prompt_checkbox.click()
            self.assertFalse(window.history_prompt.isHidden())
            self.assertEqual(window.history_prompt.toPlainText(), "Begin")
            window.theme_actions["light"].trigger()
            self.assertEqual(window.history_response.toPlainText(), "First")
            self.assertEqual(window.story_markdown(), "# Third")
            self.assertEqual(window.prompt_input.toPlainText(), "Finish")
            window.tabs.setCurrentWidget(window.story_tab)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                window.clear_response_button.click()
            self.assertFalse(module.StoryProject.load(root).history)
            self.assertEqual(len(module.StoryProject.load(root).entries), 3)
            window.close_project_action.trigger()
            self.assertEqual(window.history_list.count(), 0)
            self.assertFalse(window.history_response.toPlainText())
            self.assertFalse(window.history_prompt.toPlainText())
            window.open_project(path=module.StoryProject.load(root).file)
            self.assertEqual(window.history_list.count(), 3)
            self.assertEqual(window.history_response.toPlainText(), "Third")
            self.assertFalse(window.story_markdown())
            messages = send("Start fresh", "# Fourth")
            self.assertEqual([message["content"] for message in messages[1:]], ["Start fresh"])
            self.assertEqual(window.history_list.count(), 4)
            self.assertEqual(window.history_response.toPlainText(), "Fourth")

    def test_story_writer_standalone_history(self):
        """Keep standalone replies and unanswered prompts available after clearing the conversation."""
        spec = next(s for s in self.specs if s[0] == "venice-ai-story-writer")
        with tempfile.TemporaryDirectory() as directory, \
                isolated_window(*spec[:3], Path(directory)) as (window, _):
            window.show()
            window.models_loaded_once = True
            window.api_key_edit.setText("fixture")
            window.prompt_input.setPlainText("Write <b>plain text</b>\nSecond line")
            result = Mock()
            result.json.return_value = {"choices": [{"message": {"content": "# First draft"}}]}

            def wait_for_reply():
                deadline = time.monotonic() + 5
                while window.thread and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.assertIsNone(window.thread)

            with patch.object(spec[1], "require_venice_api_key", return_value="fixture"), \
                    patch.object(spec[1].requests, "post", return_value=result) as post, \
                    patch.object(QMessageBox, "critical"):
                window.send_button.click()
                window.tabs.setCurrentWidget(window.history_tab)
                self.assertIn("Generating", window.history_response.toPlainText())
                wait_for_reply()
                self.assertEqual(window.history_response.toPlainText(), "First draft")
                window.history_response.setFocus()
                QTest.keyClick(window.history_response, Qt.Key_Return, Qt.ControlModifier)
                self.assertEqual(post.call_count, 1)
                window.tabs.setCurrentWidget(window.story_tab)
                window.prompt_input.setPlainText("Try again")
                post.side_effect = spec[1].requests.Timeout()
                window.send_button.click()
                wait_for_reply()
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                window.clear_response_button.click()
            window.tabs.setCurrentWidget(window.history_tab)
            self.assertEqual(window.history_list.count(), 2)
            self.assertIn("No reply", window.history_response.toPlainText())
            window.show_prompt_checkbox.click()
            self.assertEqual(window.history_prompt.toPlainText(), "Try again")
            window.history_list.setCurrentRow(0)
            self.assertEqual(window.history_prompt.toPlainText(), "Write <b>plain text</b>\nSecond line")
            self.assertEqual(window.history_response.toPlainText(), "First draft")
            self.assertFalse(window.conversation_history)
            self.assertIsNone(window.current_entry)

    def test_story_writer_word_lookup(self):
        """Check that a selected word yields separate results without changing the draft."""
        spec = next(s for s in self.specs if s[0] == "venice-ai-story-writer")
        with tempfile.TemporaryDirectory() as directory, \
                isolated_window(*spec[:3], Path(directory)) as (window, _):
            window.show()
            window.prompt_input.setPlainText("Across the sea")
            window.story_display.setPlainText("The light faded.")
            window.story_display.setFocus()
            window.story_display.find("light")
            window.lookup_action.trigger()
            dialog = window.word_lookup
            self.assertEqual(dialog.term.text(), "light")
            dialog.dictionary_key.setText("dict-fixture")
            dialog.thesaurus_key.setText("thes-fixture")
            response = Mock(status_code=200)
            response.json.return_value = [
                {"meta": {"id": "light:1", "syns": [["glow"]]}, "hom": 1, "shortdef": ["illumination"]},
                {"meta": {"id": "light:2", "syns": [["airy"]]}, "hom": 2, "shortdef": ["of little weight"]},
            ]
            with patch("modules.word_lookup.requests.get", return_value=response) as get:
                dialog.button.click()
                self.assertTrue(dialog.worker.wait(5000))
                self.app.processEvents()
                self.assertEqual([call.kwargs["params"]["key"] for call in get.call_args_list],
                                 ["dict-fixture", "thes-fixture"])
            self.assertIn("illumination", dialog.definitions.toPlainText())
            self.assertIn("airy", dialog.synonyms.toPlainText())
            self.assertIn("of little weight", dialog.homonyms.toPlainText())
            self.assertIn("lite", dialog.homonyms.toPlainText())
            self.assertEqual(window.prompt_input.toPlainText(), "Across the sea")
            self.assertEqual(window.story_display.toPlainText(), "The light faded.")
            dialog.close()

    def test_story_writer_free_dictionary(self):
        """Switch sources, follow a homophone and keep both keys private to Merriam-Webster."""
        spec = next(s for s in self.specs if s[0] == "venice-ai-story-writer")
        with tempfile.TemporaryDirectory() as directory, \
                isolated_window(*spec[:3], Path(directory)) as (window, _):
            window.open_word_lookup()
            dialog = window.word_lookup
            dialog.dictionary_key.setText("private-key")
            dialog.thesaurus_key.setText("other-key")
            dialog.source.setCurrentText("Free Dictionary API")
            self.assertFalse(dialog.dictionary_key.isVisible())
            dialog.term.setText("sea")
            response = Mock(status_code=200)
            response.json.return_value = [
                {"word": "sea", "meanings": [
                    {"partOfSpeech": "noun", "definitions": [{"definition": "Salt water."}],
                     "synonyms": ["ocean"]},
                ], "sourceUrls": ["https://en.wiktionary.org/wiki/sea"]},
                {"word": "sea", "meanings": [
                    {"partOfSpeech": "noun", "definitions": [{"definition": "A large expanse."}]},
                ]},
            ]
            with patch("modules.word_lookup.requests.get", return_value=response) as get:
                dialog.button.click()
                self.assertFalse(dialog.source.isEnabled())
                self.assertTrue(dialog.worker.wait(5000))
                self.app.processEvents()
                get.assert_called_once()
                self.assertIsNone(get.call_args.kwargs["params"])
                self.assertIn("Salt water", dialog.definitions.toPlainText())
                self.assertIn("ocean", dialog.synonyms.toPlainText())
                self.assertIn("A large expanse", dialog.homonyms.toPlainText())
                self.assertIn("Wiktionary", dialog.attribution.text())
                response.json.return_value = [
                    {"word": "see", "meanings": [
                        {"partOfSpeech": "verb", "definitions": [{"definition": "To perceive."}]},
                        {"partOfSpeech": "noun", "definitions": [{"definition": "A bishop's seat."}]},
                    ]},
                ]
                dialog.homonyms.anchorClicked.emit(QUrl("word:see"))
                self.assertTrue(dialog.worker.wait(5000))
                self.app.processEvents()
                self.assertTrue(get.call_args.args[0].endswith("/see"))
                self.assertNotIn("To perceive", dialog.homonyms.toPlainText())
            dialog.source.setCurrentText("Merriam-Webster")
            self.assertTrue(dialog.dictionary_key.isVisible())
            self.assertEqual(dialog.dictionary_key.text(), "private-key")
            self.assertEqual(dialog.thesaurus_key.text(), "other-key")
            self.assertFalse(dialog.definitions.toPlainText())
            self.assertFalse(dialog.attribution.isVisible())
            dialog.close()

    def test_story_writer_restyles_existing_response_without_changing_content(self):
        """Switch the live rich-text response while leaving its saved Markdown intact."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-story-writer")
        with tempfile.TemporaryDirectory() as directory:
            with isolated_window(command, module, window_class, Path(directory)) as (window, _):
                response = "## Evening light\n\nA quiet lake."
                window.current_entry = SimpleNamespace(response=response)
                window.refresh_response_display(response)
                for theme in ("light", "dark"):
                    window.theme_actions[theme].trigger()
                    self.assertEqual(window.story_markdown(), response)
                    self.assertIn("A quiet lake.", window.story_display.toPlainText())
                    self.assertIn("#ffffff" if theme == "light" else "#2f3136",
                                  window.response_html(response, theme=theme))

    def test_image_preview_repaints_when_switching_themes(self):
        """The preview's palette-derived stylesheet refreshes rather than keeping its old colors."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-image-to-text")
        with tempfile.TemporaryDirectory() as directory:
            with isolated_window(command, module, window_class, Path(directory)) as (window, _):
                window.show()
                for theme in ("light", "dark", "light"):
                    window.theme_actions[theme].trigger()
                    self.app.processEvents()
                    pixel = window.preview.grab().toImage().pixelColor(10, 10)
                    self.assertEqual(pixel.lightness() > 128, theme == "light")

    def test_colorizer_previews_typed_plain_text_and_markdown(self):
        """Render both formats without a project and retain the draft when returning to Text."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-colorizer")
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_DATA_HOME": directory}), \
                isolated_window(*spec, Path(directory)) as (window, _):
            self.assertEqual([window.tabs.tabText(i) for i in range(3)], ["Text", "Queue", "HTML"])
            self.assertIs(window.tabs.currentWidget(), window.text_tab)
            self.assertFalse(window.colorize_button.isEnabled())
            text = "# Ready\n\n**Color** & <style>hidden</style>"
            window.text_input.setPlainText(text)
            window.colorize_button.click()
            self.assertIs(window.tabs.currentWidget(), window.preview)
            self.assertIn(text, window.preview.toPlainText())
            self.assertIn("Matched Word Frequencies", window.preview.toPlainText())
            self.assertIn("background-color:", window.preview.toHtml())
            window.tabs.setCurrentWidget(window.text_tab)
            self.assertEqual(window.text_input.toPlainText(), text)
            window.frequencies.setChecked(False)
            window.input_format.setCurrentIndex(window.input_format.findData("markdown"))
            window.colorize_button.click()
            self.assertIs(window.tabs.currentWidget(), window.preview)
            self.assertIn("Ready", window.preview.toPlainText())
            self.assertIn("Color", window.preview.toPlainText())
            self.assertNotIn("**", window.preview.toPlainText())
            self.assertNotIn("hidden", window.preview.toPlainText())
            self.assertNotIn("Matched Word Frequencies", window.preview.toPlainText())
            self.assertIsNone(window.project)

    def test_colorizer_project_style_updates_preview_and_export(self):
        """Apply project typography to both paths, restore it and isolate other projects."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-colorizer")
        module = spec[1]
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_DATA_HOME": directory}), \
                isolated_window(*spec, Path(directory)) as (window, _):
            root = Path(directory)
            source = root / "passage.txt"
            source.write_text("Ready for the next page.", encoding="utf-8")
            project, path = module.ColorizerProject.create(root, "Review")
            project.add_files([source])
            job = project.jobs[0]
            job.render(window.dictionary_menu.groups)
            job.status = "done"
            window._activate(project, path)
            window.tabs.setCurrentWidget(window.text_tab)
            window.text_input.setPlainText(source.read_text(encoding="utf-8"))
            window.colorize_button.click()
            self.assertEqual(window.font_combo.currentText(), "Default")
            self.assertEqual(window.font_size.text(), "Default")
            self.assertEqual(window.background_combo.currentText(), "Light")
            family = window.font_combo.itemData(1)
            window.font_combo.setCurrentIndex(1)
            window.font_size.setValue(16)
            window.background_combo.setCurrentIndex(window.background_combo.findData("dark"))
            self.assertIn('bgcolor="#202124"', window.preview.toHtml())
            self.assertIn("font-size:16pt", window.preview.toHtml())
            self.assertIn("background-color:#c8f7d4", window.preview.toHtml())
            self.assertEqual(job.status, "queued")
            self.assertIn("background: #ffffff;", job.output.read_text(encoding="utf-8"))
            self.assertEqual(module.ColorizerProject.load(path).style, module.ReportStyle(family, 16, "dark"))
            window.tabs.setCurrentWidget(window.queue_tab)
            window.start_button.click()
            deadline = time.monotonic() + 5
            while window._worker and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertIsNone(window._worker)
            self.assertEqual(job.status, "done")
            html = job.output.read_text(encoding="utf-8")
            self.assertIn(f'font-family: "{family}", sans-serif;', html)
            self.assertIn("font-size: 16pt;", html)
            self.assertIn("background: #202124;", html)
            self.assertIn("color: #f1f3f4;", html)
            self.assertIn("background: #34373c;", html)
            window._activate(*module.ColorizerProject.create(root, "Other"))
            self.assertEqual(window._report_style(), module.ReportStyle())
            window.open_project(path=path)
            self.assertEqual(window._report_style(), module.ReportStyle(family, 16, "dark"))
            self.assertEqual(window.project.jobs[0].status, "done")
            window.font_combo.setCurrentIndex(0)
            window.font_size.setValue(0)
            self.assertEqual(window.project.style, module.ReportStyle(background="dark"))

    def test_colorizer_saves_original_text_without_changing_queue(self):
        """Save UTF-8 with either extension and confirm replacement of the final filename."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-colorizer")
        module = spec[1]
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_DATA_HOME": directory}), \
                isolated_window(*spec, Path(directory)) as (window, _):
            root = Path(directory)
            self.assertFalse(window.save_text_button.isEnabled())
            passage = "# Café\n\n**Ready** & color\n"
            window.text_input.setPlainText(passage)
            with patch.object(QFileDialog, "getSaveFileName") as picker, \
                    patch.object(QMessageBox, "question", return_value=QMessageBox.No) as confirm:
                picker.return_value = (str(root / "notes"), module.TEXT_FILTER)
                window.save_text_button.click()
                self.assertEqual(picker.call_args.args[4], module.TEXT_FILTER)
                self.assertEqual((root / "notes.txt").read_bytes(), passage.encode("utf-8"))
                window.input_format.setCurrentIndex(window.input_format.findData("markdown"))
                window.colorize_button.click()
                window.tabs.setCurrentWidget(window.text_tab)
                picker.return_value = (str(root / "notes"), module.MARKDOWN_FILTER)
                window.save_text_button.click()
                self.assertEqual(picker.call_args.args[4], module.MARKDOWN_FILTER)
                self.assertEqual((root / "notes.md").read_bytes(), passage.encode("utf-8"))
                self.assertIsNone(window.project)
                self.assertEqual(window.table.rowCount(), 0)
                window.text_input.setPlainText("Revised")
                window.save_text_button.click()
                self.assertIn(str(root / "notes.md"), confirm.call_args.args[2])
                self.assertEqual((root / "notes.md").read_bytes(), passage.encode("utf-8"))
                confirm.return_value = QMessageBox.Yes
                window.save_text_button.click()
                self.assertEqual((root / "notes.md").read_text(encoding="utf-8"), "Revised")
                picker.return_value = ("", "")
                window.save_text_button.click()
                self.assertEqual(window.text_input.toPlainText(), "Revised")

    def test_colorizer_queue_menu_targets_clicked_row_and_reads_saved_html(self):
        """Preview a completed report and remove only the clicked row, retaining both files."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-colorizer")
        module = spec[1]
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_DATA_HOME": directory}), \
                isolated_window(*spec, Path(directory)) as (window, _):
            root = Path(directory)
            project, path = module.ColorizerProject.create(root, "Review")
            sources = [root / name for name in ("draft.txt", "finished.md")]
            for source in sources:
                source.write_text("Ready", encoding="utf-8")
            project.add_files(sources)
            draft, finished = project.jobs
            finished.render(window.dictionary_menu.groups)
            finished.status = "done"
            sources[1].write_text("New draft", encoding="utf-8")
            window._activate(project, path)
            window.show()
            self.app.processEvents()
            self.assertIs(window.tabs.currentWidget(), window.queue_tab)
            window.table.selectAll()

            def choose(row, label):
                labels = []

                def pick():
                    menu = self.app.activePopupWidget()
                    if isinstance(menu, module.QMenu):
                        actions = {action.text(): action for action in menu.actions()}
                        labels.extend(actions)
                        if label in actions:
                            QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(actions[label]).center())
                        else:
                            menu.close()

                QTimer.singleShot(0, pick)
                point = window.table.visualItemRect(window.table.item(row, 1)).center()
                window.table.customContextMenuRequested.emit(point)
                return labels

            self.assertEqual(choose(0, None), ["Remove from queue"])
            self.assertEqual(choose(1, "View colorized text"), ["Remove from queue", "View colorized text"])
            self.assertIs(window.tabs.currentWidget(), window.preview)
            self.assertIn("Ready", window.preview.toPlainText())
            self.assertNotIn("New draft", window.preview.toPlainText())
            self.assertIn("background-color:", window.preview.toHtml())
            window.tabs.setCurrentWidget(window.queue_tab)
            choose(1, "Remove from queue")
            self.assertEqual(module.ColorizerProject.load(path).jobs, [draft])
            self.assertTrue(finished.source.is_file())
            self.assertTrue(finished.output.is_file())

    def test_colorizer_regenerates_reports_and_scans_saved_folders(self):
        """Refresh completed HTML and discover nested documents without importing reports."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-colorizer")
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_DATA_HOME": directory}):
            root = Path(directory)
            project, path = module.ColorizerProject.create(root, "Review")
            source = path.parent / "chapter.md"
            source.write_text("Ready", encoding="utf-8")
            project.add_directory(path.parent)
            job = project.jobs[0]
            job.output.write_text("Old report", encoding="utf-8")
            job.status = "done"
            project.save(path)
            with isolated_window(command, module, window_class, root) as (window, _):
                window._activate(module.ColorizerProject.load(path), path)
                self.assertTrue(window.regenerate_button.isEnabled())
                source.write_text("Updated text", encoding="utf-8")
                nested = path.parent / "notes"
                nested.mkdir()
                (nested / "chapter.txt").write_text("New document", encoding="utf-8")
                window.regenerate_button.click()
                self.assertFalse(window.regenerate_button.isEnabled())
                deadline = time.monotonic() + 10
                while window._worker is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                self.assertIsNone(window._worker)
                first, second = module.ColorizerProject.load(path).jobs
                self.assertEqual([first.status, second.status], ["done", "done"])
                self.assertIn("Updated text", first.output.read_text(encoding="utf-8"))
                self.assertIn("New document", second.output.read_text(encoding="utf-8"))
                self.assertEqual(second.output.name, "chapter-2.html")
                self.assertTrue(window.regenerate_button.isEnabled())

    def test_text_to_speech_preview_follows_queue_and_restores_style(self):
        """Render queued sources without review or speech and save only preview preferences."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-tts")
        module = spec[1]
        with tempfile.TemporaryDirectory() as directory, isolated_window(*spec, Path(directory)) as (window, _):
            root = Path(directory)
            project, path = module.TtsProject.create(root, "Narration", copy_sources=True)
            window.activate_project(project, path)
            markdown = root / "chapter.MD"
            markdown.write_text("# Opening\n\n**Ready** to sail.", encoding="utf-8-sig")
            html = root / "reply.htm"
            html.write_bytes("<h2>Café</h2><p><em>Reply</em></p>".encode("cp1252"))
            plain = root / "notes.txt"
            plain.write_text("<b>Literal</b>", encoding="utf-8")
            window.add_files([markdown, html, plain])
            markdown.write_text("Changed original", encoding="utf-8")
            queue = window.queue_list
            preview = window.preview
            controls = window.preview_style
            self.assertTrue(preview.isReadOnly())
            self.assertEqual(controls.font_combo.currentText(), "Default")
            self.assertEqual(controls.font_size.text(), "Default")
            self.assertEqual(controls.background_combo.currentText(), "Light")
            with patch.object(module, "open_text_for_review") as review, \
                    patch.object(module, "text_file_to_mp3") as speech:
                window.tabs.setCurrentWidget(window.preview_tab)
                self.assertIn("Opening", preview.toPlainText())
                self.assertNotIn("**", preview.toPlainText())
                self.assertIn("font-weight:700", preview.toHtml())
                self.assertEqual(window.preview_file.text(), str(project.jobs[0].source))
                queue.setCurrentItem(queue.topLevelItem(1))
                self.assertIn("Café", preview.toPlainText())
                self.assertIn("font-style:italic", preview.toHtml())
                self.assertNotIn("Opening", preview.toPlainText())
                family = controls.font_combo.itemData(1)
                controls.font_combo.setCurrentIndex(1)
                controls.font_size.setValue(16)
                controls.background_combo.setCurrentIndex(1)
                self.assertIn("font-size:16pt", preview.toHtml())
                self.assertIn('bgcolor="#202124"', preview.toHtml())
                saved = module.TtsProject.load(path)
                self.assertEqual(saved.preview_style, controls.value())
                self.assertEqual(saved.jobs, project.jobs)
                self.assertEqual([job.status for job in saved.jobs], ["queued"] * 3)
                queue.setCurrentItem(queue.topLevelItem(2))
                self.assertEqual(preview.toPlainText(), "<b>Literal</b>")
                window.tabs.setCurrentWidget(window.queue_tab)
                project.jobs[2].source.unlink()
                window.tabs.setCurrentWidget(window.preview_tab)
                self.assertIn("Cannot preview", preview.toPlainText())
                self.assertNotIn("Literal", preview.toPlainText())
                window.close_project()
                self.assertEqual(preview.toPlainText(), "")
                self.assertEqual(controls.font_combo.currentText(), "Default")
                window.open_project(path=path)
                self.assertEqual(controls.font_combo.currentData(), family)
                self.assertEqual(controls.value(), saved.preview_style)
                self.assertIsNone(window.thread)
                review.assert_not_called()
                speech.assert_not_called()

    def test_text_to_speech_standalone_text_and_player(self):
        """Require explicit choices, save matching files and open the player without a project."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-tts")
        module = spec[1]
        with tempfile.TemporaryDirectory() as directory, isolated_window(*spec, Path(directory)) as (window, _):
            root = Path(directory)
            self.assertEqual([window.tabs.tabText(i) for i in range(4)], ["Text", "Queue", "Player", "Preview"])
            self.assertIs(window.tabs.currentWidget(), window.text_tab)
            self.assertIsNone(window.project_path)
            text = "Héllo, harbor.\n\nA new day."
            window.text_input.setPlainText(text)
            window.text_filename.setText("intro.v2.mp3")
            window.text_directory.setText(directory)
            window.text_convert_button.click()
            self.assertIsNone(window.thread)
            window.text_model.setCurrentIndex(window.text_model.findData(module.ELEVENLABS_TURBO_MODEL))
            window.text_convert_button.click()
            self.assertIsNone(window.thread)
            window.text_voice.setCurrentText("Rachel")
            window.restore_text_models()
            self.assertEqual(window.text_voice.currentText(), "Rachel")
            self.assertEqual(window.current_model(), module.DEFAULT_MODEL)

            def convert(input_text, output, voice, **settings):
                output.write_bytes(b"recording")
                return output

            with patch.object(module, "text_to_mp3", side_effect=convert) as speech, \
                    patch.object(window.player, "setSource") as source, patch.object(window, "play") as play:
                window.text_convert_button.click()
                deadline = time.monotonic() + 5
                while window.thread is not None and time.monotonic() < deadline:
                    QTest.qWait(10)
                self.assertIsNone(window.thread)
                self.assertEqual(speech.call_args.args[0], text)
                self.assertEqual(speech.call_args.args[2], "Rachel")
                self.assertEqual(speech.call_args.kwargs["model"], module.ELEVENLABS_TURBO_MODEL)
                self.assertEqual((root / "intro.v2.txt").read_text(encoding="utf-8"), text)
                self.assertEqual((root / "intro.v2.mp3").read_bytes(), b"recording")
                self.assertEqual(window.project.jobs, [])
                self.assertFalse(window.dirty)
                self.assertIs(window.tabs.currentWidget(), window.player_tab)
                self.assertEqual(source.call_args.args[0].toLocalFile(), str(root / "intro.v2.mp3"))
                window.tabs.setCurrentWidget(window.text_tab)
                window.text_convert_button.click()
                self.assertIn("already in use", window.text_status.text())
                window.text_filename.setText("../outside")
                window.text_convert_button.click()
                self.assertIsNone(window.thread)
                speech.assert_called_once()
                play.assert_called_once()

    def test_text_to_speech_standalone_cancellation_and_output_collision(self):
        """Leave the queue and any competing output intact when a one-off request stops or fails."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-tts")
        module = spec[1]
        with tempfile.TemporaryDirectory() as directory, isolated_window(*spec, Path(directory)) as (window, _):
            root = Path(directory)
            project, path = module.TtsProject.create(root, "Narration")
            window.activate_project(project, path)
            queued = root / "queued.txt"
            queued.write_text("Queue")
            window.add_files([queued])
            manifest = path.read_bytes()
            window.tabs.setCurrentWidget(window.text_tab)
            window.text_input.setPlainText("Standalone")
            window.text_model.setCurrentIndex(0)
            window.text_voice.setCurrentIndex(0)
            window.text_filename.setText("reading")
            window.text_directory.setText(directory)
            started, release = Event(), Event()

            def convert(input_text, output, voice, **settings):
                output.write_bytes(b"staged")
                started.set()
                release.wait(5)
                return output

            with patch.object(module, "text_to_mp3", side_effect=convert), self.assertLogs(module.LOGGER, "ERROR"):
                for cancel in (True, False):
                    started.clear()
                    release.clear()
                    window.text_convert_button.click()
                    try:
                        self.assertTrue(started.wait(5))
                        self.assertFalse(window.convert_button.isEnabled())
                        if cancel:
                            window.text_cancel_button.click()
                        else:
                            (root / "reading.mp3").write_bytes(b"existing")
                    finally:
                        release.set()
                    deadline = time.monotonic() + 5
                    while window.thread is not None and time.monotonic() < deadline:
                        QTest.qWait(10)
                    self.assertIsNone(window.thread)
                    self.assertFalse((root / "reading.txt").exists())
                    self.assertIs(window.tabs.currentWidget(), window.text_tab)
                    self.assertIn("cancelled" if cancel else "failed", window.text_status.text())
            self.assertEqual((root / "reading.mp3").read_bytes(), b"existing")
            self.assertEqual(path.read_bytes(), manifest)
            self.assertEqual(project.jobs[0].status, "queued")
            self.assertTrue(window.convert_button.isEnabled())

    def test_text_to_speech_queue_context_actions(self):
        """Target the clicked item only, preserve recordings and protect external originals."""
        spec = next(spec[:3] for spec in self.specs if spec[0] == "venice-ai-tts")
        module = spec[1]
        with tempfile.TemporaryDirectory() as directory, isolated_window(*spec, Path(directory)) as (window, _):
            root = Path(directory)
            project, path = module.TtsProject.create(root, "Narration", copy_sources=True)
            window.activate_project(project, path)
            files = [root / name for name in ("first.txt", "second.txt")]
            for source in files:
                source.write_text("Text")
            window.add_files(files)
            first, second = project.jobs
            second.status = "done"
            second.output.write_bytes(b"audio")
            window.update_row(1)
            window.show()
            self.app.processEvents()
            queue = window.queue_list
            queue.selectAll()

            def choose(row, label):
                observed = []

                def pick():
                    menu = self.app.activePopupWidget()
                    if not isinstance(menu, module.QMenu):
                        return
                    actions = {a.text(): a for a in menu.actions() if not a.isSeparator()}
                    observed.extend(actions)
                    if label in actions and actions[label].isEnabled():
                        QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(actions[label]).center())
                    else:
                        menu.close()

                QTimer.singleShot(0, pick)
                queue.customContextMenuRequested.emit(queue.visualItemRect(queue.topLevelItem(row)).center())
                self.assertEqual("Play in app" in observed, row == 1)
                self.assertEqual("Play MP3" in observed, row == 1)

            with patch.object(module, "QDesktopServices") as desktop:
                choose(1, "Play MP3")
                self.assertEqual(desktop.openUrl.call_args.args[0].toLocalFile(), str(second.output))
            with patch.object(window.player, "setSource") as source:
                choose(1, "Play in app")
                self.assertIs(window.tabs.currentWidget(), window.player_tab)
                self.assertEqual(source.call_args.args[0].toLocalFile(), str(second.output))
            window.tabs.setCurrentWidget(window.queue_tab)
            with patch.object(module, "QFile") as file, patch.object(QMessageBox, "question") as confirm:
                confirm.return_value = QMessageBox.No
                choose(1, "Delete source")
                file.assert_not_called()
                confirm.return_value = QMessageBox.Yes
                file.return_value.moveToTrash.side_effect = lambda: second.source.rename(root / "trashed")
                choose(1, "Delete source")
                file.assert_called_once_with(str(second.source))
                self.assertFalse(second.source.exists())
                self.assertTrue(files[1].exists())
                self.assertTrue(window.playable(second))
            choose(0, "Remove item from queue")
            self.assertEqual(project.jobs, [second])
            self.assertTrue(first.source.is_file())
            self.assertTrue(second.output.is_file())
            self.assertEqual(module.TtsProject.load(path).jobs, [second])

    def test_text_to_speech_reopens_independent_assignments_without_converting(self):
        """Restore each document's model and voice, including an offline catalog entry."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _):
                with patch("modules.qt_menus.QInputDialog.getItem", return_value=("Narration", True)):
                    self.assertTrue(window.new_project())
                path = window.project_path
                source = root / "chapter.md"
                source.write_text("Chapter", encoding="utf-8")
                other = root / "ending.txt"
                other.write_text("Ending", encoding="utf-8")
                window.add_files([source, other])
                window.model_combo.setCurrentIndex(window.model_combo.findData(module.ELEVENLABS_TURBO_MODEL))
                window.voice_combo.setCurrentText("Rachel")
                window.queue_list.setCurrentItem(window.queue_list.topLevelItem(1))
                self.assertEqual(window.current_model(), module.DEFAULT_MODEL)
                window.voice_combo.setCurrentText("echo")
                window.close_project()
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")) as picker:
                    self.assertTrue(window.open_project())
                    self.assertEqual(picker.call_args.args[2], directory)
                self.assertEqual(window.voice_combo.currentText(), "Rachel")
                self.assertEqual(window.project.jobs[1].voice, "echo")
                self.assertIsNone(window.thread)
                window.models.pop(module.ELEVENLABS_TURBO_MODEL)
                window.restore_saved_model()
                self.assertEqual(window.current_model(), module.ELEVENLABS_TURBO_MODEL)
                self.assertEqual(window.voice_combo.currentText(), "Rachel")
                window.remove_selected()
                self.assertEqual(len(module.TtsProject.load(path).jobs), 1)
                self.assertTrue(source.exists())

    def test_text_to_speech_removes_multiple_selected_rows(self):
        """Remove disjoint rows and a range, preserving recordings and the remaining assignments."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _):
                project, path = module.TtsProject.create(root, "Narration")
                window.activate_project(project, path)
                sources = [root / f"chapter-{n}.txt" for n in range(5)]
                for source in sources:
                    source.write_text("Text", encoding="utf-8")
                window.add_files(sources)
                recordings = [job.output for job in project.jobs]
                for output in recordings:
                    output.write_bytes(b"audio")
                window.show()
                self.app.processEvents()
                queue = window.queue_list

                def click(row, modifier=Qt.NoModifier):
                    point = queue.visualItemRect(queue.topLevelItem(row)).center()
                    QTest.mouseClick(queue.viewport(), Qt.LeftButton, modifier, point)

                click(1)
                click(3, Qt.ControlModifier)
                self.assertEqual(window.selected_job().source, sources[3])
                with patch.object(project, "save", wraps=project.save) as save:
                    window.remove_button.click()
                    save.assert_called_once_with(path)
                self.assertEqual([job.source for job in module.TtsProject.load(path).jobs], sources[::2])
                self.assertEqual(window.selected_job().source, sources[2])
                self.assertEqual(window.output_file_edit.text(), str(recordings[2]))
                click(1, Qt.ControlModifier)
                self.assertFalse(window.remove_button.isEnabled())
                click(0)
                click(2, Qt.ShiftModifier)
                window.remove_button.click()
                self.assertEqual(module.TtsProject.load(path).jobs, [])
                self.assertEqual(queue.topLevelItemCount(), 0)
                self.assertFalse(window.remove_button.isEnabled())
                self.assertEqual(window.output_file_edit.text(), "")
                self.assertTrue(all(file.exists() for file in sources + recordings))

    def test_text_to_speech_applies_model_and_optional_voice_to_queue(self):
        """Save bulk edits once and requeue only documents with changed settings."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _):
                self.assertFalse(window.apply_model_button.isEnabled())
                self.assertFalse(window.apply_voice_button.isEnabled())
                project, path = module.TtsProject.create(root, "Narration")
                window.activate_project(project, path)
                sources = [root / name for name in ("intro.md", "chapter.html", "ending.txt")]
                for source in sources:
                    source.write_text("Text", encoding="utf-8")
                window.add_files(sources)
                model = "tts-test"
                window.models[model] = module.SpeechModel("Test", ("Alice", "echo"), "wav")
                window.restore_saved_model()
                window.model_combo.setCurrentIndex(window.model_combo.findData(model))
                intro, chapter, ending = project.jobs
                intro.output.write_bytes(b"recording")
                intro.status = "done"
                chapter.voice, chapter.review_html = "echo", False
                ending.status, ending.error = "failed", "Retry"

                window.set_processing(True)
                self.assertFalse(window.apply_model_button.isEnabled())
                self.assertFalse(window.apply_voice_button.isEnabled())
                window.set_processing(False)
                with patch.object(project, "save", wraps=project.save) as save:
                    window.apply_model_button.click()
                    save.assert_called_once_with(path)
                    self.assertEqual([job.voice for job in project.jobs], ["Alice", "echo", "Alice"])
                    self.assertEqual(ending.error, "")
                    self.assertEqual(window.queue_list.topLevelItem(1).text(1), "Test")
                    window.apply_voice_button.click()
                    self.assertEqual(save.call_count, 2)
                    window.apply_voice_button.click()
                    self.assertEqual(save.call_count, 2)

                restored = module.TtsProject.load(path).jobs
                self.assertEqual([(job.model, job.voice, job.response_format) for job in restored],
                                 [(model, "Alice", "wav")] * 3)
                self.assertEqual([job.status for job in restored], ["done", "queued", "queued"])
                self.assertFalse(restored[1].review_html)
                self.assertEqual(window.queue_list.topLevelItem(1).text(2), "Alice")

    def test_text_to_speech_regenerates_completed_queue(self):
        """Regenerate only the saved queue, preserving its voices and audio on failure."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _):
                project, path = module.TtsProject.create(root, "Narration")
                window.activate_project(project, path)
                self.assertFalse(window.regenerate_button.isEnabled())
                sources = [root / "intro.txt", root / "ending.txt"]
                for source in sources:
                    source.write_text("Text", encoding="utf-8")
                with patch.object(QFileDialog, "getExistingDirectory", return_value=directory):
                    window.choose_directory()
                self.assertFalse(window.regenerate_button.isEnabled())
                project.jobs[1].voice = "echo"
                for job in project.jobs:
                    job.output.write_bytes(b"original")
                    job.status = "done"
                project.save(path)
                with patch.object(window.player, "setSource"):
                    window.activate_project(module.TtsProject.load(path), path)
                ending, intro = window.project.jobs
                self.assertFalse(window.convert_button.isEnabled())
                self.assertTrue(window.regenerate_button.isEnabled())
                new_source = root / "extra.txt"
                new_source.write_text("New text", encoding="utf-8")
                with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
                    window.regenerate_button.click()
                self.assertIsNone(window.thread)
                self.assertEqual(len(window.project.jobs), 2)
                self.assertEqual([intro.status, ending.status], ["done", "done"])

                def convert(source, output, voice, **settings):
                    output.write_bytes(voice.encode())
                    if source == sources[1]:
                        raise module.TextToSpeechError("Failed request")
                    return output

                with patch.object(window.player, "setSource"), \
                        patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                        patch.object(module, "text_file_to_mp3", side_effect=convert) as speech:
                    window.regenerate_button.click()
                    self.assertFalse(window.regenerate_button.isEnabled())
                    deadline = time.monotonic() + 10
                    while window.thread is not None and time.monotonic() < deadline:
                        self.app.processEvents()
                self.assertIsNone(window.thread)
                self.assertEqual([(call.args[0], call.args[2]) for call in speech.call_args_list],
                                 [(ending.source, ending.voice), (intro.source, intro.voice)])
                self.assertEqual(intro.output.read_bytes(), intro.voice.encode())
                self.assertEqual(ending.output.read_bytes(), b"original")
                self.assertIs(window.tabs.currentWidget(), window.player_tab)
                self.assertEqual(window.player_file.text(), str(intro.output))
                self.assertEqual([job.status for job in module.TtsProject.load(path).jobs], ["failed", "done"])
                self.assertTrue(window.regenerate_button.isEnabled())
                self.assertTrue(window.convert_button.isEnabled())
                with patch.object(QFileDialog, "getExistingDirectory", return_value=directory):
                    window.choose_directory()
                self.assertEqual(window.project.jobs[-1].source, new_source)

    def test_text_to_speech_converts_only_explicitly_queued_files(self):
        """A saved parent folder cannot restore removed rows or add new ones during conversion."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _):
                project, path = module.TtsProject.create(root, "Narration", copy_sources=True)
                original = path.parent / "html" / "original"
                original.mkdir()
                source = original / "chapter.html"
                source.write_text("<p>Chapter</p>", encoding="utf-8")
                (path.parent / "markdown" / "chapter.md").write_text("Chapter", encoding="utf-8")
                window.activate_project(project, path)
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(path.parent)):
                    window.choose_directory()
                self.assertEqual(len(project.jobs), 2)
                window.queue_list.selectAll()
                window.remove_selected()
                self.assertFalse(window.convert_button.isEnabled())
                with patch.object(QFileDialog, "getExistingDirectory", return_value=str(original)):
                    window.choose_directory()
                (original / "later.html").write_text("<p>Later</p>", encoding="utf-8")
                window.open_project(path=path)
                with patch.object(window, "process_next_queue_item") as start, \
                        patch("modules.document_queue.scan_directory", side_effect=AssertionError("Unexpected scan")):
                    window.convert_button.click()
                start.assert_called_once()
                self.assertEqual([job.source for job in window.project.jobs], [source])

    def test_text_to_speech_stop_and_clear_regenerate(self):
        """Stop between chunks, retain previous audio, then clear only assigned outputs and restart."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _), \
                    patch.object(window.player, "setSource"):
                project, path = module.TtsProject.create(root, "Narration")
                window.activate_project(project, path)
                sources = [root / "intro.txt", root / "ending.txt"]
                for source in sources:
                    source.write_text("Text", encoding="utf-8")
                window.add_files(sources)
                first, second = project.jobs
                for job in project.jobs:
                    job.output.write_bytes(b"old")
                    job.status = "done"
                unrelated = project.output_dir / "other.mp3"
                unrelated.write_bytes(b"other")
                window.queue_selection_changed()
                started, release = Event(), Event()

                def convert(source, output, voice, *, progress_callback, **settings):
                    output.write_bytes(b"new")
                    started.set()
                    release.wait(5)
                    progress_callback(2, 2, "Second chunk")
                    return output

                def wait_for_queue():
                    deadline = time.monotonic() + 10
                    while window.thread is not None and time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(0.01)
                    self.assertIsNone(window.thread)

                with patch.object(module, "text_file_to_mp3", side_effect=convert) as speech, \
                        patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as confirm:
                    window.regenerate_button.click()
                    try:
                        self.assertTrue(started.wait(5))
                        self.assertFalse(window.clear_output_button.isEnabled())
                        window.stop_queue_button.click()
                        self.assertFalse(window.stop_queue_button.isEnabled())
                    finally:
                        release.set()
                    wait_for_queue()
                    self.assertEqual(speech.call_count, 1)
                    self.assertEqual([job.status for job in module.TtsProject.load(path).jobs], ["queued", "queued"])
                    self.assertEqual(first.output.read_bytes(), b"old")
                    self.assertEqual(second.output.read_bytes(), b"old")
                    confirm.return_value = QMessageBox.No
                    window.clear_output_button.click()
                    self.assertEqual(first.output.read_bytes(), b"old")
                    self.assertIsNone(window.thread)
                    confirm.return_value = QMessageBox.Yes
                    release.clear()
                    started.clear()
                    window.clear_output_button.click()
                    try:
                        self.assertTrue(started.wait(5))
                        self.assertFalse(first.output.exists())
                        self.assertFalse(second.output.exists())
                    finally:
                        release.set()
                    wait_for_queue()
                    self.assertEqual(speech.call_count, 3)
                    self.assertEqual(first.output.read_bytes(), b"new")
                    self.assertEqual(second.output.read_bytes(), b"new")
                    self.assertEqual(unrelated.read_bytes(), b"other")
                    self.assertEqual([job.status for job in module.TtsProject.load(path).jobs], ["done", "done"])

    def test_text_to_speech_quit_protects_active_conversion(self):
        """Quit uses the normal close handler and does not destroy an active conversion."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory:
            with isolated_window(command, module, window_class, Path(directory)) as (window, _):
                window.show()
                window.thread = object()
                try:
                    with patch.object(QMessageBox, "warning") as warning:
                        self.assertFalse(window.close())
                    warning.assert_called_once()
                    self.assertTrue(window.isVisible())
                finally:
                    window.thread = None

    def test_text_to_speech_log_in_read_only_installation(self):
        """Use the user's state directory when the installed program files are read-only."""
        _, module, _, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory, patch.object(module.os, "access", return_value=False):
            with patch.dict(os.environ, {"XDG_STATE_HOME": directory}):
                self.assertEqual(module._log_file(), Path(directory) / "venice-ai-tools/venice-ai-tts.log")
            with patch.dict(os.environ, {"XDG_STATE_HOME": "relative"}), patch.object(Path, "home", return_value=Path(directory)):
                self.assertEqual(module._log_file(), Path(directory) / ".local/state/venice-ai-tools/venice-ai-tts.log")
