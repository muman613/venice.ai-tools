"""PySide6 desktop interface for describing local images with Venice."""

from functools import partial
from pathlib import Path
import sys

from PySide6.QtCore import QIODevice, QSaveFile, QSettings, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

from modules.image_edit_gui import IMAGE_FILTER, ImagePreview, RequestWorker
from modules.image_to_text import (
    DEFAULT_MAX_TOKENS, DEFAULT_MODEL, DEFAULT_MODEL_NAME, DEFAULT_PROMPT, VisionModel,
    describe_image, estimate_cost, fetch_vision_models, format_estimate, load_image,
)
from modules.qt_window import fit_window_to_available_screen
from modules.qt_menus import add_about_menu, add_quit_action
from modules.qt_theme import add_theme_menu
from modules.tts import get_venice_api_key


_DEFAULT_PROMPT_NAME = "Default instructions"
_PROMPT_PREFIX = "prompts/custom/"


class ImageToTextWindow(QMainWindow):
    """Describe local images using editable instructions and saved custom prompts."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Venice AI Image to Text")
        self.resize(980, 650)
        self.settings = QSettings("VeniceAI", "ImageToText")
        file_menu = self.menuBar().addMenu("&File")
        self.open_action = file_menu.addAction("Open Image…", self._choose_image, "Ctrl+O")
        self.save_action = file_menu.addAction("Save Text…", self._save_text, "Ctrl+S")
        self.save_prompt_action = file_menu.addAction("Save Prompt…", self._save_prompt)
        add_quit_action(self, file_menu)
        add_about_menu(self, "Venice AI Image to Text",
                       "Describe images, generate alt text and transcribe visible text using Venice vision models.")
        self.image = None
        self.image_path = None
        self.worker = None

        self.key_edit = QLineEdit(get_venice_api_key() or "")
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("VENICE_API_KEY")

        self.model_combo = QComboBox()
        self.model_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setMinimumContentsLength(25)
        self.model_combo.addItem(DEFAULT_MODEL_NAME, VisionModel(DEFAULT_MODEL, DEFAULT_MODEL_NAME))
        self.refresh_button = QPushButton("Refresh Models")
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(1, 8192)
        self.max_tokens.setValue(DEFAULT_MAX_TOKENS)
        self.max_tokens.setToolTip("Maximum completion tokens, including reasoning when the model uses it.")
        self.cost_label = QLabel()
        self.cost_label.setWordWrap(True)
        self.cost_label.setToolTip("Image tokens are approximate and vary by model. The estimate uses the full completion limit.")

        self.open_button = QPushButton("Open Image…")
        self.image_label = QLabel()
        self.image_label.setTextFormat(Qt.TextFormat.PlainText)
        self.image_label.setWordWrap(True)
        self.preview = ImagePreview("Open a PNG, JPEG, or WebP image.")

        self.prompt = QPlainTextEdit(DEFAULT_PROMPT)
        self.prompt.setAccessibleName("Instructions")
        self.prompt.setMaximumHeight(96)
        self.prompt_combo = QComboBox()
        self.prompt_combo.setAccessibleName("Saved prompt")
        self.prompt_combo.setPlaceholderText("Choose saved prompt")
        self.prompt_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.prompt_combo.setMinimumContentsLength(16)
        self.save_prompt_button = QPushButton("Save Prompt…")
        self.delete_prompt_button = QPushButton("Delete…")
        self.delete_prompt_button.setToolTip("Delete the selected saved prompt")
        self.response = QPlainTextEdit()
        self.response.setAccessibleName("Description")
        self.response.setReadOnly(True)

        self.describe_button = QPushButton("Describe Image")
        self.copy_button = QPushButton("Copy Text")
        self.save_button = QPushButton("Save Text…")
        self.billing_label = QLabel()
        self.billing_label.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)

        self._build_layout()
        self.key_edit.textChanged.connect(self._update_controls)
        self.key_edit.editingFinished.connect(self._refresh_models)
        self.model_combo.currentIndexChanged.connect(self._update_estimate)
        self.max_tokens.valueChanged.connect(self._update_estimate)
        self.prompt.textChanged.connect(self._update_estimate)
        self.prompt_combo.currentIndexChanged.connect(self._load_prompt)
        self.prompt_combo.activated.connect(self._load_prompt)
        self.save_prompt_button.clicked.connect(self._save_prompt)
        self.delete_prompt_button.clicked.connect(self._delete_prompt)
        self.open_button.clicked.connect(self._choose_image)
        self.refresh_button.clicked.connect(self._refresh_models)
        self.describe_button.clicked.connect(self._describe)
        self.copy_button.clicked.connect(self._copy_text)
        self.save_button.clicked.connect(self._save_text)
        self._reload_prompts(_DEFAULT_PROMPT_NAME)
        self._update_estimate()
        add_theme_menu(self, self.settings, default="light")
        fit_window_to_available_screen(self, center=True)

        if self.key_edit.text().strip():
            QTimer.singleShot(0, self._refresh_models)

    def _build_layout(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        form = QFormLayout()
        form.addRow("Venice API key", self.key_edit)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_button)
        form.addRow("Vision model", model_row)
        form.addRow("Max tokens", self.max_tokens)
        form.addRow("Cost", self.cost_label)
        layout.addLayout(form)

        panels = QSplitter()
        source = QWidget()
        source_layout = QVBoxLayout(source)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.addWidget(self.open_button)
        source_layout.addWidget(self.image_label)
        source_layout.addWidget(self.preview, 1)
        panels.addWidget(source)

        text_panel = QWidget()
        text_layout = QVBoxLayout(text_panel)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.addWidget(QLabel("Instructions"))
        prompt_row = QHBoxLayout()
        prompt_row.addWidget(self.prompt_combo, 1)
        prompt_row.addWidget(self.save_prompt_button)
        prompt_row.addWidget(self.delete_prompt_button)
        text_layout.addLayout(prompt_row)
        text_layout.addWidget(self.prompt)
        text_layout.addWidget(QLabel("Description"))
        text_layout.addWidget(self.response, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.describe_button)
        buttons.addStretch()
        buttons.addWidget(self.copy_button)
        buttons.addWidget(self.save_button)
        text_layout.addLayout(buttons)
        text_layout.addWidget(self.billing_label)
        panels.addWidget(text_panel)
        panels.setChildrenCollapsible(False)
        panels.setSizes([450, 530])
        layout.addWidget(panels, 1)
        layout.addWidget(self.status)

    @staticmethod
    def _prompt_key(name):
        # Encode names so punctuation, slashes and Unicode are safe settings keys.
        return _PROMPT_PREFIX + name.casefold().encode("utf-8").hex()

    def _reload_prompts(self, selected=None):
        self.settings.sync()
        custom = {}
        for key in self.settings.allKeys():
            if not key.startswith(_PROMPT_PREFIX):
                continue
            entry = self.settings.value(key)
            if not isinstance(entry, dict):
                continue
            name, text = entry.get("name"), entry.get("text")
            if (isinstance(name, str) and name.strip() and name.casefold() != _DEFAULT_PROMPT_NAME.casefold()
                    and key == self._prompt_key(name) and isinstance(text, str) and text.strip()):
                custom[name] = text
        with QSignalBlocker(self.prompt_combo):
            self.prompt_combo.clear()
            self.prompt_combo.addItem(_DEFAULT_PROMPT_NAME, DEFAULT_PROMPT)
            for name in sorted(custom, key=str.casefold):
                self.prompt_combo.addItem(name, custom[name])
            self.prompt_combo.setCurrentIndex(self.prompt_combo.findText(selected) if selected else -1)
        self._update_controls()

    def _load_prompt(self, index):
        if index >= 0:
            text = self.prompt_combo.itemData(index)
            if self.prompt.toPlainText() != text:
                self.prompt.setPlainText(text)
        self._update_controls()

    def _save_prompt(self):
        text = self.prompt.toPlainText()
        if not text.strip():
            return
        current = self.prompt_combo.currentText() if self.prompt_combo.currentIndex() > 0 else ""
        name, accepted = QInputDialog.getText(self, "Save Prompt", "Prompt name", text=current)
        if not accepted:
            return
        name = name.strip()
        if not name or not name.isprintable() or name.casefold() == _DEFAULT_PROMPT_NAME.casefold():
            self.status.setText("Choose a non-empty name different from Default instructions.")
            return
        key = self._prompt_key(name)
        self.settings.sync()
        if self.settings.contains(key) and QMessageBox.question(
                self, "Replace Prompt", f"Replace the saved prompt {name!r}?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.settings.setValue(key, {"name": name, "text": text})
        self.settings.sync()
        if self.settings.status() != self.settings.Status.NoError:
            self.status.setText("Could not save the prompt to your preferences.")
            return
        self._reload_prompts(name)
        self.status.setText(f"Saved prompt {name!r}.")

    def _delete_prompt(self):
        if self.prompt_combo.currentIndex() <= 0:
            return
        name = self.prompt_combo.currentText()
        if QMessageBox.question(self, "Delete Prompt", f"Delete the saved prompt {name!r}?",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.settings.remove(self._prompt_key(name))
        self.settings.sync()
        if self.settings.status() != self.settings.Status.NoError:
            self.status.setText("Could not delete the prompt from your preferences.")
            return
        self._reload_prompts()
        self.status.setText(f"Deleted prompt {name!r}.")

    def open_image(self, path):
        """Validate and preview a local image and remember its directory on success."""
        path = Path(path).absolute()
        image = load_image(path)
        self.image = image
        self.image_path = path
        self.preview.set_image(image)
        self.image_label.setText(f"{path.name} ({image.width:,} × {image.height:,})")
        self.image_label.setToolTip(str(path))
        self.response.clear()
        self.billing_label.clear()
        self.status.clear()
        self._update_estimate()
        self.settings.setValue("paths/input", str(path.parent))
        self.settings.sync()

    def _choose_image(self):
        start = self.settings.value("paths/input", "", str)
        if self.image_path and self.image_path.parent.is_dir():
            # A full filename makes Qt preselect the currently loaded image.
            start = str(self.image_path)
        elif start and not Path(start).is_dir():
            start = ""
        dialog = QFileDialog(self, "Open Image", start, IMAGE_FILTER)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        selected = dialog.selectedFiles() if dialog.exec() else []
        dialog.deleteLater()
        if selected:
            try:
                self.open_image(selected[0])
            except (OSError, ValueError) as exc:
                self.status.setText(f"Could not open image: {exc}")

    def _refresh_models(self):
        key = self.key_edit.text().strip()
        if key and self.worker is None:
            self._start_request("Loading vision models and pricing…",
                                partial(fetch_vision_models, api_key=key), self._set_models)

    def _set_models(self, models):
        selected_id = self.model_combo.currentData().model_id
        available = {model.model_id: model for model in models}
        default_model = available.pop(DEFAULT_MODEL, VisionModel(DEFAULT_MODEL, DEFAULT_MODEL_NAME))
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for model in (default_model, *available.values()):
            self.model_combo.addItem(model.name, model)
            self.model_combo.setItemData(self.model_combo.count() - 1, model.model_id, Qt.ItemDataRole.ToolTipRole)
            if model.model_id == selected_id:
                self.model_combo.setCurrentIndex(self.model_combo.count() - 1)
        self.model_combo.blockSignals(False)
        self._update_estimate()
        if models:
            self.status.setText(f"Loaded {len(models)} vision models.")
        else:
            self.status.setText("Venice returned no online vision models.")

    def _update_estimate(self):
        if self.image is None:
            self.cost_label.setText("Open an image to estimate cost.")
        else:
            estimate = estimate_cost(self.model_combo.currentData(), self.image,
                                     self.prompt.toPlainText(), max_tokens=self.max_tokens.value())
            self.cost_label.setText(format_estimate(estimate, self.max_tokens.value()))
        self._update_controls()

    def _update_controls(self):
        idle = self.worker is None
        has_key = bool(self.key_edit.text().strip())
        for control in (self.key_edit, self.model_combo, self.open_button, self.open_action,
                        self.prompt, self.prompt_combo, self.max_tokens):
            control.setEnabled(idle)
        self.refresh_button.setEnabled(idle and has_key)
        has_prompt = bool(self.prompt.toPlainText().strip())
        self.save_prompt_button.setEnabled(idle and has_prompt)
        self.save_prompt_action.setEnabled(idle and has_prompt)
        self.delete_prompt_button.setEnabled(idle and self.prompt_combo.currentIndex() > 0)
        self.describe_button.setEnabled(idle and has_key and self.image is not None
                                        and has_prompt)
        has_text = bool(self.response.toPlainText())
        self.copy_button.setEnabled(has_text)
        self.save_button.setEnabled(has_text)
        self.save_action.setEnabled(has_text)

    def _describe(self):
        operation = partial(
            describe_image, self.image, self.prompt.toPlainText(),
            model=self.model_combo.currentData().model_id, api_key=self.key_edit.text().strip(),
            max_tokens=self.max_tokens.value(),
        )
        self._start_request("Waiting for Venice…", operation, self._show_description)

    def _start_request(self, status, operation, on_result):
        self.status.setText(status)
        self.worker = RequestWorker(operation, self)
        self.worker.result_ready.connect(on_result)
        self.worker.failed.connect(self._show_error)
        self.worker.finished.connect(self._request_finished)
        self._update_controls()
        self.worker.start()

    def _show_error(self, message):
        self.status.setText(message)

    def _request_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self._update_controls()

    def _show_description(self, result):
        self.response.setPlainText(result.text)
        self.billing_label.setText(result.billing_summary())
        if result.truncated:
            self.status.setText("Venice reached the token limit. The description may be incomplete.")
        else:
            self.status.setText("Description ready.")

    def _copy_text(self):
        QApplication.clipboard().setText(self.response.toPlainText())
        self.status.setText("Description copied.")

    def _save_text(self):
        directory = Path(self.settings.value("paths/output", str(self.image_path.parent), str))
        if not directory.is_dir():
            directory = self.image_path.parent
        suggested = str(directory / self.image_path.with_suffix(".txt").name)
        path, _ = QFileDialog.getSaveFileName(self, "Save Description", suggested, "Text files (*.txt)")
        if not path:
            return
        if Path(path).suffix.lower() != ".txt":
            self.status.setText("Choose a filename ending in .txt.")
            return
        if Path(path).resolve() == self.image_path.resolve():
            self.status.setText("Choose a different filename from the source image.")
            return
        output = QSaveFile(path)
        data = (self.response.toPlainText() + "\n").encode("utf-8")
        if not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(data) != len(data) or not output.commit():
            self.status.setText(f"Could not save text: {output.errorString()}")
        else:
            self.settings.setValue("paths/output", str(Path(path).absolute().parent))
            self.settings.sync()
            self.status.setText(f"Saved {Path(path).name}.")

    def closeEvent(self, event):
        """Keep the window alive until a background request has finished."""
        if self.worker is not None:
            self.status.setText("Wait for the current Venice request to finish before closing.")
            event.ignore()
            return
        super().closeEvent(event)


def main():
    """Start the Image to Text desktop application."""
    app = QApplication(sys.argv)
    window = ImageToTextWindow()
    window.show()
    return app.exec()
