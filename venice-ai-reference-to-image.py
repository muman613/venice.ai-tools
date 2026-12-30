#!/usr/bin/env python3
"""Generate images from a prompt and ordered character or image references."""

from functools import partial
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from modules import mediaman
from modules.image_edit import DEFAULT_MODEL, EditImage, EditModel, fetch_edit_models
from modules.image_edit_gui import IMAGE_FILTER, ImagePreview, populate_image_models
from modules.music_video import ProjectPaths
from modules.qt_credentials import api_key_field
from modules.suite_storage import project_destination, project_directory
from modules.qt_menus import (
    RecentProjects, add_about_menu, add_full_screen_menu, add_quit_action, choose_project_name, open_startup_project,
)
from modules.qt_theme import add_theme_menu
from modules.qt_worker import RequestWorker
from modules.qt_window import fit_window_to_available_screen
from modules.reference_to_image import Reference, ReferenceProject
from modules.venice_credentials import get_venice_api_key, has_venice_credentials
from modules.video_project import load_project_characters, project_asset


class ReferenceToImageWindow(QMainWindow):
    """Manage a reference project, generate images and review saved results."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Venice AI Reference to Image")
        self.resize(1060, 740)
        self.settings = QSettings("VeniceAI", "ReferenceToImage")
        self.project = None
        self.worker = None
        self._dirty = False
        self._models = []
        menu = self.menuBar().addMenu("&File")
        self.new_action = menu.addAction("&New Project…", self.new_project, QKeySequence.New)
        self.open_action = menu.addAction("&Open Project…", self.open_project, QKeySequence.Open)
        self.save_action = menu.addAction("&Save Project", self.save_project, QKeySequence.Save)
        add_quit_action(self, menu, budget_root=lambda: self.project.root if self.project else None)
        self.recent_projects = RecentProjects(
            self.file_menu, self.settings, self.open_action, self.open_project, kind="venice-reference-to-image"
        )
        add_theme_menu(self, self.settings)
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Reference to Image",
                       "Generate images from a prompt, character views and local reference images.")

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        for action in (self.new_action, self.open_action, self.save_action):
            button = QPushButton(action.text().replace("&", ""))
            button.clicked.connect(action.trigger)
            action.changed.connect(lambda action=action, button=button: button.setEnabled(action.isEnabled()))
            toolbar.addWidget(button)
        toolbar.addStretch()
        self.api_key_edit = api_key_field(get_venice_api_key)
        toolbar.addWidget(QLabel("Venice API key"))
        toolbar.addWidget(self.api_key_edit)

        splitter = QSplitter(Qt.Horizontal)
        layout.addWidget(splitter, 1)
        self.form = QWidget()
        splitter.addWidget(self.form)
        left = QVBoxLayout(self.form)
        left.setContentsMargins(0, 0, 8, 0)
        fields = QFormLayout()
        left.addLayout(fields)
        model_row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.setMinimumContentsLength(16)
        self.model_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        model_row.addWidget(self.model_combo, 1)
        refresh = QPushButton("Refresh Models")
        refresh.clicked.connect(self.refresh_models)
        model_row.addWidget(refresh)
        fields.addRow("Model", model_row)
        destination = QHBoxLayout()
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setReadOnly(True)
        destination.addWidget(self.output_dir_edit)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.choose_destination)
        destination.addWidget(browse)
        fields.addRow("Destination", destination)
        self.reference_label = QLabel("References")
        left.addWidget(self.reference_label)
        self.reference_list = QListWidget()
        self.reference_list.setDragDropMode(QAbstractItemView.InternalMove)
        left.addWidget(self.reference_list, 1)
        reference_buttons = QHBoxLayout()
        left.addLayout(reference_buttons)
        self.add_character_button = QPushButton("Add Character…")
        self.add_character_button.clicked.connect(self.add_character)
        reference_buttons.addWidget(self.add_character_button)
        self.add_image_button = QPushButton("Add Image…")
        self.add_image_button.clicked.connect(self.add_image)
        reference_buttons.addWidget(self.add_image_button)
        self.mediaman_button = QPushButton("MediaMan…")
        self.mediaman_button.clicked.connect(self.add_mediaman_images)
        reference_buttons.addWidget(self.mediaman_button)
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(self.remove_reference)
        reference_buttons.addWidget(self.remove_button)
        editor_button = QPushButton("Character Editor…")
        editor_button.clicked.connect(self.open_character_editor)
        reference_buttons.addWidget(editor_button)
        left.addWidget(QLabel("Prompt"))
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText("Describe the scene, pose, lighting and style.")
        left.addWidget(self.prompt_edit, 2)
        bottom = QHBoxLayout()
        left.addLayout(bottom)
        self.price_label = QLabel()
        bottom.addWidget(self.price_label, 1)
        self.generate_button = QPushButton("Generate")
        self.generate_button.clicked.connect(self.generate)
        bottom.addWidget(self.generate_button)

        results = QWidget()
        splitter.addWidget(results)
        right = QVBoxLayout(results)
        right.setContentsMargins(8, 0, 0, 0)
        self.preview = ImagePreview("Generated image preview")
        right.addWidget(self.preview, 1)
        self.output_list = QListWidget()
        self.output_list.setMaximumHeight(120)
        right.addWidget(self.output_list)
        self.output_list.currentItemChanged.connect(self.show_output)
        self.open_output_button = QPushButton("Open Image")
        self.open_output_button.clicked.connect(self.open_output)
        right.addWidget(self.open_output_button)
        splitter.setSizes([500, 560])

        self.model_combo.currentIndexChanged.connect(self._changed)
        self.prompt_edit.textChanged.connect(self._changed)
        self.output_dir_edit.textChanged.connect(self._changed)
        model = self.reference_list.model()
        model.rowsInserted.connect(self._changed)
        model.rowsRemoved.connect(self._changed)
        model.rowsMoved.connect(self._changed)
        self.reference_list.currentRowChanged.connect(self._update_controls)
        self._set_model(DEFAULT_MODEL)
        self._update_controls()
        self.statusBar().showMessage("Create or open a project to start.")

    def _set_model(self, model_id):
        models = list(self._models)
        if not any(option.model_id == model_id for option in models):
            models.insert(0, EditModel(model_id, model_id))
        populate_image_models(self.model_combo, models, model_id)

    def _changed(self):
        self._dirty = self.project is not None
        self._update_controls()

    def _update_controls(self):
        idle = self.worker is None
        active = idle and self.project is not None
        self.new_action.setEnabled(idle)
        self.open_action.setEnabled(idle)
        self.save_action.setEnabled(active)
        self.form.setEnabled(active)
        self.api_key_edit.setEnabled(idle)
        self.remove_button.setEnabled(self.reference_list.currentRow() >= 0)
        self.open_output_button.setEnabled(bool(self.output_list.currentItem()))
        count = self.reference_list.count()
        model = self.model_combo.currentData()
        limit = model.max_input_images if model else 0
        self.reference_label.setText(f"References ({count}/{limit}) · Drag to reorder. First image is the base.")
        price = model.base_price() if model else None
        self.price_label.setText("Base price unavailable" if price is None else f"Base price ${price:.4f}")
        self.generate_button.setEnabled(active and 0 < count <= limit and bool(self.prompt_edit.toPlainText().strip()))

    def _confirm_change(self):
        if not self._dirty:
            return True
        choice = QMessageBox.question(self, "Unsaved project", "Save project changes?",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        return choice == QMessageBox.Discard or (choice == QMessageBox.Save and self.save_project())

    def _activate(self, project):
        self.project = project
        self.setWindowTitle(f"{project.root.name} — Venice AI Reference to Image")
        self._set_model(project.model_id)
        self.prompt_edit.setPlainText(project.prompt)
        self.output_dir_edit.setText(str(project.output_dir))
        self.reference_list.clear()
        for reference in project.references:
            self._add_reference(reference)
        self.output_list.clear()
        for output in project.outputs:
            self._add_output(output)
        self._dirty = False
        self._update_controls()
        self.statusBar().showMessage(str(project.file))
        self.recent_projects.remember(project.file)

    def new_project(self):
        """Create a named project in the suite project directory."""
        name, accepted = choose_project_name(self, "New Project")
        if accepted and self._confirm_change():
            try:
                self._activate(ReferenceProject.create(project_directory(create=True), name))
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "New Project", str(exc))

    def open_project(self, *, path=None):
        """Restore a project from its directory."""
        if path is None:
            directory = QFileDialog.getExistingDirectory(
                self, "Open Reference to Image Project", str(project_directory()))
        else:
            directory = str(path.parent)
        if directory and self._confirm_change():
            try:
                self._activate(ReferenceProject.load(directory))
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "Open Project", str(exc))

    def save_project(self):
        """Save the prompt, model, ordered references, destination and output paths."""
        if not self.project or self.worker:
            return False
        self.project.prompt = self.prompt_edit.toPlainText()
        self.project.model_id = self.model_combo.currentData().model_id
        self.project.output_dir = Path(self.output_dir_edit.text())
        self.project.references = [self.reference_list.item(i).data(Qt.UserRole)
                                   for i in range(self.reference_list.count())]
        try:
            self.project.save()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save Project", str(exc))
            return False
        self._dirty = False
        self.statusBar().showMessage(f"Saved {self.project.file}")
        return True

    def choose_destination(self):
        """Choose an image destination inside the project folder."""
        directory = QFileDialog.getExistingDirectory(self, "Choose Destination", self.output_dir_edit.text())
        if directory:
            try:
                self.output_dir_edit.setText(str(project_destination(self.project.root, directory)))
            except ValueError as exc:
                QMessageBox.warning(self, "Destination", str(exc))

    def _add_reference(self, reference):
        for index in range(self.reference_list.count()):
            if self.reference_list.item(index).data(Qt.UserRole) == reference:
                return
        if reference.kind == "image":
            label = (mediaman.parse(reference.value)[2] + " (MediaMan)"
                     if mediaman.remote(reference.value) else Path(reference.value).name)
        elif reference.value.startswith("project:"):
            label = reference.value.removeprefix("project:") + " (Project)"
        else:
            label = reference.value
        item = QListWidgetItem(label)
        item.setData(Qt.UserRole, reference)
        item.setToolTip(reference.value)
        self.reference_list.addItem(item)
        self.reference_list.setCurrentItem(item)

    def add_character(self):
        """Select a shared or project-local character from the current library."""
        try:
            characters = load_project_characters(ProjectPaths(self.project.root))
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "Character Library", str(exc))
            return
        if not characters:
            QMessageBox.information(self, "Character Library", "Create a character in Character Editor first.")
            return
        names = [character.display_name for character in characters]
        name, accepted = QInputDialog.getItem(self, "Add Character", "Character", names, editable=False)
        if accepted:
            character = characters[names.index(name)]
            self._add_reference(Reference("character", character.selection_key))

    def open_character_editor(self):
        """Launch the character editor with this project's private library."""
        script = Path(__file__).with_name("venice-ai-character-editor.py")
        started, _ = QProcess.startDetached(sys.executable, [str(script), str(self.project.file)])
        if not started:
            QMessageBox.warning(self, "Character Editor", "Could not start Character Editor.")

    def add_image(self):
        """Append selected local reference images in order."""
        filenames, _ = QFileDialog.getOpenFileNames(self, "Add Images", str(self.project.root), IMAGE_FILTER)
        for filename in filenames:
            try:
                path = project_asset(self.project.root, filename, "images")
                self._add_reference(Reference("image", str(path)))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Reference image", str(exc))

    def add_mediaman_images(self):
        """Pick remote images and retain their resource IDs until generation."""
        remaining = self.model_combo.currentData().max_input_images - self.reference_list.count()
        if remaining <= 0:
            QMessageBox.information(self, "MediaMan", "Remove a reference or choose a model with more image slots.")
            return
        try:
            for value in mediaman.pick(self, limit=remaining):
                self._add_reference(Reference("image", value))
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "MediaMan", str(exc))

    def remove_reference(self):
        """Remove a reference from the request list."""
        self.reference_list.takeItem(self.reference_list.currentRow())

    def _start_request(self, operation, callback, message):
        self.worker = RequestWorker(operation, self)
        self.worker.result_ready.connect(callback)
        self.worker.failed.connect(self._request_failed)
        self.worker.finished.connect(self._request_finished)
        self.statusBar().showMessage(message)
        self._update_controls()
        self.worker.start()

    def _request_failed(self, message):
        self.statusBar().showMessage("Venice request failed.")
        QMessageBox.warning(self, "Venice request failed", message)

    def _request_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self._update_controls()

    def refresh_models(self):
        """Refresh Venice's image-to-image catalog and retain the current model ID."""
        key = self.api_key_edit.text().strip()
        if not has_venice_credentials(key):
            QMessageBox.warning(self, "Venice API key", "Enter your Venice API key first.")
            return
        self._start_request(partial(fetch_edit_models, api_key=key), self._models_loaded, "Loading models…")

    def _models_loaded(self, models):
        self._models = models
        selected = self.model_combo.currentData().model_id
        populate_image_models(self.model_combo, models, selected, DEFAULT_MODEL)
        if self.model_combo.currentData().model_id != selected:
            self._changed()
        self.statusBar().showMessage(f"Loaded {len(models)} image models.")

    def generate(self):
        """Save the request and generate a new image in the chosen destination."""
        key = self.api_key_edit.text().strip()
        if not has_venice_credentials(key):
            QMessageBox.warning(self, "Venice API key", "Enter your Venice API key first.")
            return
        if self.save_project():
            operation = partial(self.project.generate, self.model_combo.currentData(), api_key=key)
            self._start_request(operation, self._generated, "Generating image…")

    def _generated(self, path):
        self.project.outputs.append(path)
        self._add_output(path)
        self._dirty = True
        try:
            self.project.save()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save Project", f"Image saved to {path}. Could not update project: {exc}")
            return
        self._dirty = False
        self.statusBar().showMessage(f"Saved {path}")

    def _add_output(self, path):
        item = QListWidgetItem(path.name)
        item.setData(Qt.UserRole, str(path))
        item.setToolTip(str(path))
        self.output_list.addItem(item)
        self.output_list.setCurrentItem(item)

    def show_output(self, item, previous):
        """Display the selected saved output in the preview."""
        self.preview.set_image(None)
        if item:
            try:
                self.preview.set_image(EditImage.from_file(item.data(Qt.UserRole)))
            except (OSError, ValueError) as exc:
                self.statusBar().showMessage(str(exc))
        self._update_controls()

    def open_output(self):
        """Open the selected output in the desktop image viewer."""
        item = self.output_list.currentItem()
        if item:
            QDesktopServices.openUrl(QUrl.fromLocalFile(item.data(Qt.UserRole)))

    def closeEvent(self, event):
        """Protect pending requests and unsaved project edits on exit."""
        if self.worker:
            self.statusBar().showMessage("Wait for the Venice request to finish before closing.")
            event.ignore()
        elif self._confirm_change():
            super().closeEvent(event)
        else:
            event.ignore()


def main():
    """Launch the standalone Reference to Image application."""
    app = QApplication(sys.argv)
    window = ReferenceToImageWindow()
    open_startup_project(app, window.open_project)
    fit_window_to_available_screen(window, center=True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
