"""Exercise the menu contracts of every installed desktop application offline."""

import base64
import importlib
import importlib.util
from io import BytesIO
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtGui import QKeySequence, QPalette
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

import install
from modules.qt_theme import theme_palette


def desktop_window_specs():
    """Load the window classes and the native project handlers for each desktop command."""
    specifications = (
        ("venice-ai-keyring", "modules.keyring_gui", "KeyringWindow", None),
        ("venice-ai-story-writer", None, "StoryWriterWindow", None),
        ("venice-ai-colorizer", "modules.colorizer_gui", "ColorizerWindow", ("new_project", "open_project")),
        ("venice-ai-image", None, "ImageGenerationWindow", ("new_project", "open_project")),
        ("venice-ai-image-edit", "modules.image_edit_gui", "ImageEditorWindow", None),
        ("venice-ai-image-to-text", "modules.image_to_text_gui", "ImageToTextWindow", ("_new_project", "_open_project")),
        ("venice-ai-image-browser", "modules.image_catalog_browser_gui", "ImageCatalogBrowserWindow", None),
        ("venice-ai-character-editor", "modules.character_editor_gui", "CharacterEditorWindow",
         ("_new_character", "_open_project")),
        ("venice-ai-video", None, "VideoWindow", None),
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
        if command == "venice-ai-keyring":
            stack.enter_context(patch.object(window_class, "refresh_status"))
        if command == "venice-ai-audio-post-processing":
            presets = module.EQPresetLibrary(QSettings(str(root / "eq-presets.ini"), QSettings.IniFormat))
            stack.enter_context(patch.object(module, "EQPresetLibrary", return_value=presets))
        if command == "venice-ai-tts":
            stack.enter_context(patch.object(window_class, "refresh_models"))
        if command == "venice-ai-video":
            stack.enter_context(patch.object(window_class, "startup", return_value=None))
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

    def test_image_generator_creates_and_reopens_native_project(self):
        """New Project works from a fresh installation with no output directory selected."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-image")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _):
                path = root / "new-image.json"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                    self.assertTrue(window.new_project())
                self.assertEqual(window.project_path, path)
                self.assertEqual(window.project_output()[0], str(root))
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

    def test_text_to_speech_reopens_independent_assignments_without_converting(self):
        """Restore each document's model and voice, including an offline catalog entry."""
        command, module, window_class, _ = next(spec for spec in self.specs if spec[0] == "venice-ai-tts")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with isolated_window(command, module, window_class, root) as (window, _):
                with patch.object(QFileDialog, "getExistingDirectory", return_value=directory), \
                        patch.object(module.QInputDialog, "getText", return_value=("Narration", True)):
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
