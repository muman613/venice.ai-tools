"""Offline checks for vision requests, pricing, and desktop file selection."""

import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox
from requests import Response

from modules import image_to_text, image_to_text_gui


def response(data, status=200):
    """Create a Requests response with a fixture body."""
    import json

    result = Response()
    result.status_code = status
    result._content = json.dumps(data).encode("utf-8")
    return result


def model_entry(model_id, *, vision=True, offline=False):
    """Return vision model metadata with a fixture USD token rate."""
    return {
        "id": model_id, "type": "text",
        "model_spec": {
            "name": model_id.title(), "offline": offline, "capabilities": {"supportsVision": vision},
            "pricing": {"input": {"usd": 2, "diem": 3}, "output": {"usd": 5}},
        },
    }


class ImageToTextTests(unittest.TestCase):
    """Exercise the tool without a Venice account or network connection."""

    def setUp(self):
        """Create one small PNG to use for both cost prediction and requests."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.image_path = Path(directory.name) / "fixture.png"
        Image.new("RGB", (64, 96), "steelblue").save(self.image_path)

    def test_vision_model_discovery_filters_catalog_and_reads_usd_rates(self):
        """Offer online vision-capable text models and use their advertised USD prices."""
        with patch.object(image_to_text.requests, "get", return_value=response({"data": [
            model_entry("z-vision"), model_entry("offline", offline=True),
            model_entry("text-only", vision=False), model_entry("a-vision"),
        ]})) as get:
            models = image_to_text.fetch_vision_models(api_key="test-key")
        self.assertEqual(models, [
            image_to_text.VisionModel("a-vision", "A-Vision", 2, 5),
            image_to_text.VisionModel("z-vision", "Z-Vision", 2, 5),
        ])
        self.assertEqual(get.call_args.kwargs["params"], {"type": "text"})

    def test_estimate_only_never_uploads(self):
        """Use the selected model, prompt, image dimensions, and token cap for the estimate."""
        with (
            patch.object(image_to_text, "get_venice_api_key", return_value="test-key"),
            patch.object(image_to_text.requests, "get",
                         return_value=response({"data": [model_entry("other-vision")]})),
            patch.object(image_to_text.requests, "post") as post,
            redirect_stdout(io.StringIO()) as output,
        ):
            exit_code = image_to_text.main([
                str(self.image_path), "--model", "other-vision", "--prompt", "Test",
                "--max-tokens", "100", "--estimate-only",
            ])
        self.assertEqual(exit_code, 0)
        self.assertIn("$0.000526 USD", output.getvalue())
        self.assertIn("~13 input tokens", output.getvalue())
        post.assert_not_called()

    def test_cli_sends_selected_model_and_prints_only_description_to_stdout(self):
        """Build one chat message with the selected model and original local image bytes."""
        answer = {
            "choices": [{"message": {"content": "A blue rectangle."}, "finish_reason": "length"}],
            "cost": {"usd": 0.0003, "diem": 0},
        }
        with (
            patch.object(image_to_text, "get_venice_api_key", return_value="test-key"),
            patch.object(image_to_text.requests, "get",
                         return_value=response({"data": [model_entry("other-vision")]})),
            patch.object(image_to_text.requests, "post", return_value=response(answer)) as post,
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()) as status,
        ):
            exit_code = image_to_text.main([
                str(self.image_path), "--model", "other-vision", "--prompt", "Name the color.",
                "--max-tokens", "700",
            ])
        self.assertEqual(exit_code, 0)
        self.assertEqual(output.getvalue(), "A blue rectangle.\n")
        self.assertIn("Estimated cost", status.getvalue())
        self.assertIn("Venice reported: $0.000300 USD", status.getvalue())
        self.assertIn("token limit", status.getvalue())
        self.assertTrue(post.call_args.args[0].endswith("/chat/completions"))
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "other-vision")
        self.assertEqual(payload["max_completion_tokens"], 700)
        self.assertEqual(payload["messages"], [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Name the color."},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,"
                                                    + base64.b64encode(self.image_path.read_bytes()).decode("ascii")}},
            ],
        }])

    def test_default_model_and_service_error(self):
        """Report Venice's reason for a failed request without silently changing models."""
        image = image_to_text.load_image(self.image_path)
        with patch.object(image_to_text.requests, "post",
                          return_value=response({"error": "Unsupported image"}, 400)) as post:
            with self.assertRaisesRegex(image_to_text.ImageToTextError, r"HTTP 400.*Unsupported image"):
                image_to_text.describe_image(image, api_key="test-key")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "venice-uncensored-1-2")

    def test_missing_rates_and_invalid_image(self):
        """Handle missing model prices and reject unreadable local images."""
        model = image_to_text.VisionModel("vision-model", "Vision Model")
        image = image_to_text.load_image(self.image_path)
        self.assertIsNone(image_to_text.estimate_cost(model, image))
        self.image_path.write_bytes(b"not an image")
        with self.assertRaisesRegex(ValueError, "Cannot decode image"):
            image_to_text.load_image(self.image_path)


class ImageToTextDesktopTests(unittest.TestCase):
    """Check local desktop workflows and preferences without service requests."""

    @classmethod
    def setUpClass(cls):
        """Create the Qt application required by the desktop window."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        """Create independent image and export directories and isolated settings."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.first = root / "images" / "first.png"
        self.second = root / "other-images" / "second.png"
        self.destination = root / "descriptions"
        self.destination.mkdir()
        for path in (self.first, self.second):
            path.parent.mkdir()
            Image.new("RGB", (32, 32), "steelblue").save(path)
        for mock in (
            patch.object(image_to_text_gui, "get_venice_api_key", return_value=""),
            patch.object(image_to_text_gui, "QSettings", side_effect=lambda *_: QSettings(
                str(root / "preferences.ini"), QSettings.IniFormat)),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def _window(self):
        window = image_to_text_gui.ImageToTextWindow()
        self.addCleanup(window.close)
        return window

    def _select_image(self, action, path):
        initial = []

        def choose(dialog):
            initial.append((dialog.directory().absolutePath(), dialog.selectedFiles()))
            if path:
                dialog.selectFile(str(path))
            return bool(path)

        with patch.object(QFileDialog, "exec", choose):
            action()
        return initial[0]

    def test_open_preselects_current_image_and_remembers_source_directory(self):
        """Reopen the selected file and restore its directory in a new session."""
        window = self._window()
        self._select_image(window.open_action.trigger, self.first)
        self.assertEqual(window.image_path, self.first)
        self.assertEqual(self._select_image(window.open_button.click, self.second),
                         (str(self.first.parent), [str(self.first)]))
        self.assertEqual(window.image_path, self.second)
        invalid = self.first.parent / "invalid.png"
        invalid.write_bytes(b"not an image")
        for selection in (None, invalid):
            self.assertEqual(self._select_image(window.open_action.trigger, selection),
                             (str(self.second.parent), [str(self.second)]))
            self.assertEqual(window.image_path, self.second)
        window.close()
        reopened = self._window()
        directory, _ = self._select_image(reopened.open_action.trigger, None)
        self.assertEqual(directory, str(self.second.parent))

    def test_save_reuses_successful_destination_and_current_image_name(self):
        """Remember the last export directory through image changes and relaunches."""
        window = self._window()
        window.open_image(self.first)
        window.response.setPlainText("First description.")
        window._update_controls()
        output = self.destination / "custom-name.txt"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(output), "")) as dialog:
            window.save_action.trigger()
            self.assertEqual(dialog.call_args.args[2], str(self.first.with_suffix(".txt")))
        self.assertEqual(output.read_text(), "First description.\n")

        window.open_image(self.second)
        window.response.setPlainText("Second description.")
        window._update_controls()
        suggested = self.destination / "second.txt"
        failed = self.first.parent / "missing-folder" / "failed.txt"
        for selection in ("", str(self.first.with_suffix(".csv")), str(failed)):
            with patch.object(QFileDialog, "getSaveFileName", return_value=(selection, "")) as dialog:
                window.save_button.click()
                self.assertEqual(dialog.call_args.args[2], str(suggested))
            self.assertEqual(window.settings.value("paths/output"), str(self.destination))
        window.close()

        reopened = self._window()
        reopened.open_image(self.second)
        reopened.response.setPlainText("Second description.")
        reopened._update_controls()
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(suggested), "")) as dialog:
            reopened.save_action.trigger()
            self.assertEqual(dialog.call_args.args[2], str(suggested))
        self.assertEqual(suggested.read_text(), "Second description.\n")

    def test_named_prompts_persist_and_can_be_selected_for_description(self):
        """Save separate named multiline prompts and reuse one in a new window."""
        window = self._window()
        prompts = {"Alt text": "Write concise alt text.",
                   "OCR / עברית": "Transcribe text in its original language.\nPreserve line breaks."}
        for index, (name, prompt) in enumerate(prompts.items()):
            window.prompt.setPlainText(prompt)
            with patch.object(QInputDialog, "getText", return_value=(name, True)):
                if index == 0:
                    window.save_prompt_button.click()
                else:
                    window.save_prompt_action.trigger()
            self.assertEqual(window.prompt_combo.currentText(), name)
            self.assertEqual(window.prompt.toPlainText(), prompt)
        window.close()

        reopened = self._window()
        self.assertEqual(reopened.prompt.toPlainText(), image_to_text.DEFAULT_PROMPT)
        for name, prompt in prompts.items():
            reopened.prompt_combo.setCurrentIndex(reopened.prompt_combo.findText(name))
            self.assertEqual(reopened.prompt.toPlainText(), prompt)
        reopened.open_image(self.first)
        reopened.key_edit.setText("offline-test-key")
        with patch.object(reopened, "_start_request") as request:
            reopened.describe_button.click()
            request.assert_called_once()
            operation = request.call_args.args[1]
            self.assertEqual(operation.args[1], prompts["OCR / עברית"])
        reopened.prompt_combo.setCurrentIndex(0)
        self.assertEqual(reopened.prompt.toPlainText(), image_to_text.DEFAULT_PROMPT)
        self.assertFalse(reopened.delete_prompt_button.isEnabled())

    def test_prompt_replacement_and_deletion_require_confirmation(self):
        """Preserve named presets when canceled, and persist confirmed changes."""
        window = self._window()
        window.prompt.setPlainText("Original prompt")
        with patch.object(QInputDialog, "getText", return_value=("Caption", True)):
            window.save_prompt_button.click()
        window.prompt.setPlainText("Updated prompt")
        with patch.object(QInputDialog, "getText", return_value=("caption", True)) as name_dialog:
            with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
                window.save_prompt_button.click()
            self.assertEqual(name_dialog.call_args.kwargs["text"], "Caption")
            self.assertEqual(window.prompt_combo.currentData(), "Original prompt")
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                window.save_prompt_button.click()
        self.assertEqual(window.prompt_combo.count(), 2)
        self.assertEqual(window.prompt_combo.currentData(), "Updated prompt")
        window.close()

        reopened = self._window()
        reopened.prompt_combo.setCurrentIndex(1)
        self.assertEqual(reopened.prompt.toPlainText(), "Updated prompt")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            reopened.delete_prompt_button.click()
        self.assertEqual(reopened.prompt_combo.count(), 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            reopened.delete_prompt_button.click()
        self.assertEqual(reopened.prompt_combo.count(), 1)
        self.assertEqual(reopened.prompt.toPlainText(), "Updated prompt")
        reopened.close()
        self.assertEqual(self._window().prompt_combo.count(), 1)

    def test_blank_and_canceled_prompt_saves_do_not_create_presets(self):
        """Protect the built-in prompt and avoid storing empty or canceled entries."""
        window = self._window()
        for name, accepted in (("", True), ("Default instructions", True), ("Canceled", False)):
            with patch.object(QInputDialog, "getText", return_value=(name, accepted)):
                window.save_prompt_button.click()
            self.assertEqual(window.prompt_combo.count(), 1)
        window.prompt.setPlainText("  \n")
        self.assertFalse(window.save_prompt_button.isEnabled())
        self.assertFalse(window.save_prompt_action.isEnabled())
