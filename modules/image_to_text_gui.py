"""PySide6 desktop interface for describing local images with Venice."""

from functools import partial
from pathlib import Path
import sys

from PySide6.QtCore import QIODevice, QSaveFile, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

from modules.image_edit_gui import ImagePreview, RequestWorker
from modules.image_to_text import (
    DEFAULT_MAX_TOKENS, DEFAULT_MODEL, DEFAULT_MODEL_NAME, DEFAULT_PROMPT, VisionModel,
    describe_image, estimate_cost, fetch_vision_models, load_image,
)
from modules.qt_locale import (
    INTERFACE_LANGUAGES, install_translations, interface_language, set_interface_language,
)
from modules.qt_window import fit_window_to_available_screen
from modules.tts import get_venice_api_key


class ImageToTextWindow(QMainWindow):
    """Preview a local image, choose a model, and copy or save its description."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(self.tr("Venice AI Image to Text"))
        self.resize(980, 650)
        self.image = None
        self.image_path = None
        self.worker = None

        self.language_combo = QComboBox()
        self.language_combo.addItem(self.tr("System default"), "")
        for code, label in INTERFACE_LANGUAGES:
            self.language_combo.addItem(label, code)
        self.language_combo.setCurrentIndex(self.language_combo.findData(interface_language()))
        self.language_combo.setToolTip(self.tr("Shared by Venice AI Tools. Restart to apply."))

        self.key_edit = QLineEdit(get_venice_api_key() or "")
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("VENICE_API_KEY")

        self.model_combo = QComboBox()
        self.model_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setMinimumContentsLength(25)
        self.model_combo.addItem(DEFAULT_MODEL_NAME, VisionModel(DEFAULT_MODEL, DEFAULT_MODEL_NAME))
        self.refresh_button = QPushButton(self.tr("Refresh Models"))
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(1, 8192)
        self.max_tokens.setValue(DEFAULT_MAX_TOKENS)
        self.max_tokens.setToolTip(self.tr("Maximum completion tokens, including reasoning when the model uses it."))
        self.cost_label = QLabel()
        self.cost_label.setWordWrap(True)
        self.cost_label.setToolTip(self.tr(
            "Image tokens are approximate and vary by model. The estimate uses the full completion limit."
        ))

        self.open_button = QPushButton(self.tr("Open Image…"))
        self.image_label = QLabel()
        self.image_label.setTextFormat(Qt.TextFormat.PlainText)
        self.image_label.setWordWrap(True)
        self.preview = ImagePreview(self.tr("Open a PNG, JPEG, or WebP image."))

        self.prompt = QPlainTextEdit(DEFAULT_PROMPT)
        self.prompt.setAccessibleName(self.tr("Instructions"))
        self.prompt.setMaximumHeight(96)
        self.response = QPlainTextEdit()
        self.response.setAccessibleName(self.tr("Description"))
        self.response.setReadOnly(True)

        self.describe_button = QPushButton(self.tr("Describe Image"))
        self.copy_button = QPushButton(self.tr("Copy Text"))
        self.save_button = QPushButton(self.tr("Save Text…"))
        self.billing_label = QLabel()
        self.billing_label.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)

        self._build_layout()
        self.language_combo.currentIndexChanged.connect(self._change_language)
        self.key_edit.textChanged.connect(self._update_controls)
        self.key_edit.editingFinished.connect(self._refresh_models)
        self.model_combo.currentIndexChanged.connect(self._update_estimate)
        self.max_tokens.valueChanged.connect(self._update_estimate)
        self.prompt.textChanged.connect(self._update_estimate)
        self.open_button.clicked.connect(self._choose_image)
        self.refresh_button.clicked.connect(self._refresh_models)
        self.describe_button.clicked.connect(self._describe)
        self.copy_button.clicked.connect(self._copy_text)
        self.save_button.clicked.connect(self._save_text)
        self._update_estimate()
        fit_window_to_available_screen(self, center=True)

        if self.key_edit.text().strip():
            QTimer.singleShot(0, self._refresh_models)

    def _build_layout(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        form = QFormLayout()
        form.addRow(self.tr("Interface language"), self.language_combo)
        form.addRow(self.tr("Venice API key"), self.key_edit)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_button)
        form.addRow(self.tr("Vision model"), model_row)
        form.addRow(self.tr("Max tokens"), self.max_tokens)
        form.addRow(self.tr("Cost"), self.cost_label)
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
        text_layout.addWidget(QLabel(self.tr("Instructions")))
        text_layout.addWidget(self.prompt)
        text_layout.addWidget(QLabel(self.tr("Description")))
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

    def _change_language(self):
        set_interface_language(self.language_combo.currentData())
        self.status.setText(self.tr("Language preference saved for Venice AI Tools. Restart to apply."))

    def open_image(self, path):
        """Validate and preview a local image, preserving the previous one on failure."""
        path = Path(path)
        image = load_image(path)
        self.image = image
        self.image_path = path
        self.preview.set_image(image)
        dimensions = f"{self.locale().toString(image.width)} × {self.locale().toString(image.height)}"
        # Isolate filename direction and keep width before height in right-to-left layouts.
        self.image_label.setText(f"\u2068{path.name}\u2069 (\u2066{dimensions}\u2069)")
        self.image_label.setToolTip(str(path))
        self.response.clear()
        self.billing_label.clear()
        self.status.clear()
        self._update_estimate()

    def _choose_image(self):
        start = str(self.image_path.parent) if self.image_path else ""
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Open Image"), start, self.tr("Images (*.png *.jpg *.jpeg *.webp)")
        )
        if path:
            try:
                self.open_image(path)
            except (OSError, ValueError) as exc:
                self.status.setText(self.tr("Could not open image: {detail}").format(detail=exc))

    def _refresh_models(self):
        key = self.key_edit.text().strip()
        if key and self.worker is None:
            self._start_request(
                self.tr("Loading vision models and pricing…"),
                partial(fetch_vision_models, api_key=key), self._set_models,
            )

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
            self.status.setText(self.tr("Vision models loaded: %n", "", len(models)))
        else:
            self.status.setText(self.tr("Venice returned no online vision models."))

    def _update_estimate(self):
        if self.image is None:
            self.cost_label.setText(self.tr("Open an image to estimate cost."))
        else:
            estimate = estimate_cost(self.model_combo.currentData(), self.image,
                                     self.prompt.toPlainText(), max_tokens=self.max_tokens.value())
            if estimate is None:
                self.cost_label.setText(self.tr(
                    "Estimated cost unavailable. Venice pricing is missing for this model."
                ))
            else:
                amount, input_tokens = estimate
                locale = self.locale()
                self.cost_label.setText(self.tr(
                    "Estimated cost ≈ {amount} USD (~{input} input tokens, {limit} completion token limit)"
                ).format(amount=locale.toString(amount, "f", 6), input=locale.toString(input_tokens),
                         limit=locale.toString(self.max_tokens.value())))
        self._update_controls()

    def _update_controls(self):
        idle = self.worker is None
        has_key = bool(self.key_edit.text().strip())
        for control in (self.language_combo, self.key_edit, self.model_combo, self.open_button,
                        self.prompt, self.max_tokens):
            control.setEnabled(idle)
        self.refresh_button.setEnabled(idle and has_key)
        self.describe_button.setEnabled(idle and has_key and self.image is not None
                                        and bool(self.prompt.toPlainText().strip()))
        has_text = bool(self.response.toPlainText())
        self.copy_button.setEnabled(has_text)
        self.save_button.setEnabled(has_text)

    def _describe(self):
        operation = partial(
            describe_image, self.image, self.prompt.toPlainText(),
            model=self.model_combo.currentData().model_id, api_key=self.key_edit.text().strip(),
            max_tokens=self.max_tokens.value(),
        )
        self._start_request(self.tr("Waiting for Venice…"), operation, self._show_description)

    def _start_request(self, status, operation, on_result):
        self.status.setText(status)
        self.worker = RequestWorker(operation, self)
        self.worker.result_ready.connect(on_result)
        self.worker.failed.connect(self._show_error)
        self.worker.finished.connect(self._request_finished)
        self._update_controls()
        self.worker.start()

    def _show_error(self, detail):
        self.status.setText(self.tr("Venice request failed: {detail}").format(detail=detail))

    def _request_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self._update_controls()

    def _show_description(self, result):
        self.response.setPlainText(result.text)
        locale = self.locale()
        charges = []
        for amount, currency in result.reported_charges():
            number = locale.toString(amount, "f", 6) if amount or currency == "USD" else "0"
            charges.append(f"{number} {currency}")
        self.billing_label.setText(
            self.tr("Venice reported: {charges}").format(charges=" + ".join(charges)) if charges else ""
        )
        if result.truncated:
            self.status.setText(self.tr("Venice reached the token limit. The description may be incomplete."))
        else:
            self.status.setText(self.tr("Description ready."))

    def _copy_text(self):
        QApplication.clipboard().setText(self.response.toPlainText())
        self.status.setText(self.tr("Description copied."))

    def _save_text(self):
        suggested = str(self.image_path.with_suffix(".txt"))
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Save Description"), suggested, self.tr("Text files (*.txt)")
        )
        if not path:
            return
        if Path(path).suffix.lower() != ".txt":
            self.status.setText(self.tr("Choose a filename ending in .txt."))
            return
        if Path(path).resolve() == self.image_path.resolve():
            self.status.setText(self.tr("Choose a different filename from the source image."))
            return
        output = QSaveFile(path)
        data = (self.response.toPlainText() + "\n").encode("utf-8")
        if not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(data) != len(data) or not output.commit():
            self.status.setText(self.tr("Could not save text: {detail}").format(detail=output.errorString()))
        else:
            self.status.setText(self.tr("Saved {filename}.").format(filename=f"\u2068{Path(path).name}\u2069"))

    def closeEvent(self, event):
        """Keep the window alive until a background request has finished."""
        if self.worker is not None:
            self.status.setText(self.tr("Wait for the current Venice request to finish before closing."))
            event.ignore()
            return
        super().closeEvent(event)


def main():
    """Start the Image to Text desktop application."""
    app = QApplication(sys.argv)
    install_translations(app, "image_to_text")
    window = ImageToTextWindow()
    window.show()
    return app.exec()
