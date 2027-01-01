"""Desktop character library manager for single images and three-view turnarounds."""

import argparse
import sys
import tempfile
import uuid
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSplitter, QVBoxLayout, QWidget,
)

from modules import mediaman
from modules.character_editor import (
    VIEWS, character_image_has_detail, character_project_paths, estimate_character_costs,
    generate_character_view, generate_character_views,
)
from modules.image_edit import EditImage, EditModel
from modules.image_edit_gui import (
    IMAGE_FILTER, ImageEditorWindow, ImagePreview, RequestWorker, populate_image_models, selected_image_model,
)
from modules.qt_credentials import api_key_field
from modules.venice_credentials import has_venice_credentials
from modules.venice_budget import ProjectBudget
from modules.qt_window import fit_window_to_available_screen
from modules.suite_storage import project_directory
from modules.qt_menus import add_about_menu, add_full_screen_menu, add_quit_action
from modules.qt_theme import add_theme_menu
from modules.slideshow_project import DEFAULT_REFERENCE_MODEL, DEFAULT_TEXT_MODEL, TextImageModel, fetch_image_models
from modules.tts import get_venice_api_key
from modules.video_project import CHARACTERS_PATH, Character, load_characters, project_slug, update_character


class CharacterViewEditor(ImageEditorWindow):
    """Reuse the Image Editor's complete revision workflow for one character view."""

    def __init__(self, parent, view, path, api_key, model, on_accept):
        super().__init__(theme_settings=parent.preferences, on_theme_change=parent.set_theme)
        self.setParent(parent, Qt.Window)
        self.setWindowModality(Qt.WindowModal)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("Edit Character — Image" if parent.single_image.isChecked() else f"Edit Character — {view} View")
        self.on_accept = on_accept
        self.safe_mode_check.setChecked(parent.safe_mode.isChecked())
        self.safe_mode_check.toggled.connect(parent.safe_mode.setChecked)
        if not self.api_key_edit.isReadOnly():
            self.api_key_edit.setText(api_key)
        populate_image_models(self.model_combo, [model], model.model_id)
        self.model_changed()
        self.open_button.hide()
        self.open_action.setVisible(False)
        self.open_action.setShortcut("")
        self.save_button.setText("Use This View")
        self.save_action.setText("Use This View")
        self.load_image(path)
        self.budget = parent._budget()

    def save_image(self):
        """Return the selected revision to the character draft and close the editor."""
        if not character_image_has_detail(self.session.current.image):
            QMessageBox.warning(self, "Use This View", "This image has no visible detail. Choose another revision.")
            return
        if self.on_accept(self.session.current.image):
            # The user explicitly selected which revision to retain in the character.
            self.saved_revisions.update(range(len(self.session.revisions)))
            self.close()


class CharacterEditorWindow(QMainWindow):
    """Manage a character library and generate, review and edit single images or turnarounds."""

    generated_view = Signal(str, object)

    def __init__(self, project_file=None, global_library=CHARACTERS_PATH):
        super().__init__()
        self.setWindowTitle("Venice AI Character Editor")
        self.resize(1380, 850)
        self.preferences = QSettings("VeniceAI", "CharacterEditor")
        self.global_library = Path(global_library).expanduser().resolve()
        self.project_file = None
        self.project_paths = None
        self.scope = "global"
        self.characters = []
        self.original = None
        self.draft_active = False
        self.paths = {view: "" for view in VIEWS}
        self.media_destination = ""
        self.view_server = ""
        self.local_views = {}
        self.remote_errors = {}
        self.temporary = tempfile.TemporaryDirectory(prefix="venice-character-")
        self.worker = None
        self.request_callback = None
        self.replace_turnaround = False
        self.failed_staging = False
        self.view_editor = None
        self._build_ui()
        self._apply_theme = add_theme_menu(self, self.preferences, default="light")
        fit_window_to_available_screen(self, center=True)
        self.generated_view.connect(self._received_view)
        if project_file:
            self._set_project(project_file)
        else:
            self._load_library()

    def _build_ui(self):
        file_menu = self.menuBar().addMenu("&File")
        self.new_action = file_menu.addAction("New Character…", self._new_character, "Ctrl+N")
        self.open_action = file_menu.addAction("Open Project…", self._open_project, "Ctrl+O")
        self.save_action = file_menu.addAction("Save Character", self._save, "Ctrl+S")
        add_quit_action(self, file_menu, budget_root=lambda: self.project_paths.root if self.project_paths else None)
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Character Editor",
                       "Create, edit and manage reusable character reference images in global and project libraries.")
        self.library_combo = QComboBox()
        self.library_combo.addItem("Global Library", "global")
        self.library_combo.currentIndexChanged.connect(self._switch_library)
        self.project_button = QPushButton("Open Project…")
        self.project_button.clicked.connect(self._open_project)
        self.library_location = QLabel()
        self.library_location.setWordWrap(True)
        self.character_list = QListWidget()
        self.character_list.currentRowChanged.connect(self._select_character)
        self.new_button = QPushButton("New Character")
        self.new_button.clicked.connect(self._new_character)
        self.reload_button = QPushButton("Reload")
        self.reload_button.clicked.connect(self._reload)
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self._delete)
        self.copy_button = QPushButton("Copy to Other Library")
        self.copy_button.clicked.connect(self._copy_character)
        library = QWidget()
        library.setMinimumWidth(220)
        library_layout = QVBoxLayout(library)
        library_layout.addWidget(QLabel("Character library"))
        library_layout.addWidget(self.library_combo)
        library_layout.addWidget(self.project_button)
        library_layout.addWidget(self.library_location)
        library_layout.addWidget(self.character_list, 1)
        library_layout.addWidget(self.new_button)
        library_layout.addWidget(self.copy_button)
        library_actions = QHBoxLayout()
        library_actions.addWidget(self.reload_button)
        library_actions.addWidget(self.delete_button)
        library_layout.addLayout(library_actions)

        self.name_edit = QLineEdit()
        self.single_image = QCheckBox("Single image")
        self.single_image.setToolTip("Use one image for an object or character. Switch back to restore side and back views.")
        self.single_image.toggled.connect(self._layout_changed)
        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText("Appearance, age, clothing, distinguishing features…")
        self.description_edit.setFixedHeight(86)
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText("Art direction, visual style, materials, lighting…")
        self.prompt_edit.setFixedHeight(86)
        details = QFormLayout()
        name_row = QHBoxLayout()
        name_row.addWidget(self.name_edit, 1)
        name_row.addWidget(self.single_image)
        details.addRow("Name", name_row)
        details.addRow("Description", self.description_edit)
        details.addRow("Generation prompt", self.prompt_edit)
        for field in (self.name_edit, self.description_edit, self.prompt_edit):
            field.textChanged.connect(self._update_controls)

        self.api_key_edit = api_key_field(get_venice_api_key)
        self.text_model = QComboBox()
        self.edit_model = QComboBox()
        for combo, default, cls in ((self.text_model, DEFAULT_TEXT_MODEL, TextImageModel),
                                    (self.edit_model, DEFAULT_REFERENCE_MODEL, EditModel)):
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.NoInsert)
            model_id = self.preferences.value(f"models/{default}", default, str)
            combo.addItem(model_id, cls(model_id, model_id))
            combo.currentTextChanged.connect(self._update_controls)
        self.refresh_models_button = QPushButton("Refresh Models")
        self.refresh_models_button.setToolTip("Reload both lists. [Uncensored] indicates a flag reported by Venice.")
        self.refresh_models_button.clicked.connect(self._refresh_models)
        self.aspect = QComboBox()
        self.aspect.addItems(["9:16", "2:3", "3:4", "1:1", "16:9"])
        self.aspect.setCurrentText(self.preferences.value("aspect", "9:16", str))
        self.aspect.currentTextChanged.connect(self._update_controls)
        self.resolution = QComboBox()
        self.resolution.addItem("Model default", None)
        for tier in ("1K", "2K", "4K"):
            self.resolution.addItem(tier, tier)
        self.resolution.setCurrentText(self.preferences.value("resolution", "Model default", str))
        self.resolution.currentTextChanged.connect(self._update_controls)
        self.text_model.currentTextChanged.connect(self._update_resolutions)
        self.safe_mode = QCheckBox("Safe mode")
        self.safe_mode.setChecked(self.preferences.value("safe_mode", False, bool))
        self.safe_mode.setToolTip("Ask Venice to blur images it classifies as adult content.")
        self.verbatim_prompt = QCheckBox()
        self.verbatim_prompt.toggled.connect(self._update_controls)
        self.cost_label = QLabel()
        self.cost_label.setWordWrap(True)
        self.cost_label.setToolTip("Base prices from Refresh Models. Extra input charges and retries are excluded.")
        self.api_key_edit.textChanged.connect(self._update_controls)
        options = QFormLayout()
        credentials = QHBoxLayout()
        credentials.addWidget(self.api_key_edit, 1)
        credentials.addWidget(self.refresh_models_button)
        options.addRow("API key", credentials)
        options.addRow("Text-to-image model", self.text_model)
        options.addRow("Image-to-image model", self.edit_model)
        framing = QHBoxLayout()
        framing.addWidget(self.aspect)
        self.resolution_label = QLabel("Front resolution")
        framing.addWidget(self.resolution_label)
        framing.addWidget(self.resolution)
        framing.addWidget(self.safe_mode)
        framing.addWidget(self.verbatim_prompt)
        framing.addStretch()
        options.addRow("Aspect ratio", framing)
        options.addRow("Estimated cost (USD)", self.cost_label)
        generation = QGroupBox("View generation")
        generation.setLayout(options)

        self.previews = {}
        self.blank_views = set()
        self.view_groups = {}
        self.view_actions = {}
        self.remote_buttons = {}
        view_layout = QHBoxLayout()
        for view in VIEWS:
            group = QGroupBox()
            self.view_groups[view] = group
            layout = QVBoxLayout(group)
            preview = ImagePreview("No image")
            preview.setMinimumHeight(230)
            self.previews[view] = preview
            layout.addWidget(preview, 1)
            actions = QHBoxLayout()
            buttons = []
            for label, callback in (("Import…", self._import_view), ("Edit…", self._edit_view), ("Clear", self._clear_view)):
                button = QPushButton(label)
                button.clicked.connect(partial(callback, view))
                actions.addWidget(button)
                buttons.append(button)
            remote = QPushButton("MediaMan…")
            remote.clicked.connect(partial(self._import_remote, view))
            self.remote_buttons[view] = remote
            actions.insertWidget(1, remote)
            full_screen_button = QPushButton("Full Screen")
            full_screen_button.clicked.connect(partial(self._show_full_screen, view))
            reference_button = QPushButton("Generate from Image…")
            reference_button.clicked.connect(partial(self._generate_from_image, view))
            view_buttons = QHBoxLayout()
            view_buttons.addWidget(full_screen_button)
            view_buttons.addWidget(reference_button, 1)
            layout.addLayout(view_buttons)
            self.view_actions[view] = [*buttons, reference_button, full_screen_button]
            layout.addLayout(actions)
            view_layout.addWidget(group, 1)

        self.storage_button = QPushButton("Save views to MediaMan…")
        self.storage_button.clicked.connect(self._choose_destination)
        self.storage_label = QLabel()
        self.storage_label.setTextFormat(Qt.PlainText)
        self.storage_label.setWordWrap(True)
        storage = QHBoxLayout()
        storage.addWidget(self.storage_button)
        storage.addWidget(self.storage_label, 1)

        self.generate_front_button = QPushButton()
        self.generate_front_button.clicked.connect(partial(self._generate, False, front_only=True))
        self.generate_button = QPushButton("Generate All 3 Views")
        self.generate_button.clicked.connect(partial(self._generate, False))
        self.complete_button = QPushButton("Generate Missing Views")
        self.complete_button.clicked.connect(partial(self._generate, True))
        self.save_button = QPushButton("Save Character")
        self.save_button.clicked.connect(self._save)
        actions = QHBoxLayout()
        actions.addWidget(self.generate_front_button)
        actions.addWidget(self.generate_button)
        actions.addWidget(self.complete_button)
        actions.addStretch()
        actions.addWidget(self.save_button)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()

        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        editor_layout.addLayout(details)
        editor_layout.addWidget(generation)
        editor_layout.addLayout(view_layout, 1)
        editor_layout.addLayout(storage)
        editor_layout.addLayout(actions)
        editor_layout.addWidget(self.progress)
        editor_scroll = QScrollArea()
        editor_scroll.setWidgetResizable(True)
        editor_scroll.setFrameShape(QScrollArea.NoFrame)
        editor_scroll.setWidget(editor)
        editor_scroll.setMinimumSize(0, 0)
        editor_scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        splitter = QSplitter()
        splitter.addWidget(library)
        splitter.addWidget(editor_scroll)
        splitter.setSizes([255, 1125])
        self.setCentralWidget(splitter)

    def set_theme(self, theme):
        """Apply the shared light or dark application palette and remember the choice."""
        self._apply_theme(theme)

    @property
    def library_path(self):
        """Return the selected global or project-local character definitions path."""
        return self.project_paths.character_library if self.scope == "project" else self.global_library

    def _budget(self):
        if self.scope == "project":
            return ProjectBudget(self.project_paths.root, "Character Editor")
        return None

    def _draft(self):
        return Character(self.name_edit.text().strip(), self.description_edit.toPlainText().strip(),
                         self.paths["Front"], self.prompt_edit.toPlainText().strip(),
                         self.paths["Side"], self.paths["Back"], self.scope, self.media_destination,
                         single_image=self.single_image.isChecked())

    def _active_views(self):
        return ("Front",) if self.single_image.isChecked() else tuple(VIEWS)

    def _view_label(self, view):
        return "Image" if self.single_image.isChecked() else f"{view} view"

    def _layout_changed(self, single):
        self.resolution_label.setText("Resolution" if single else "Front resolution")
        self.verbatim_prompt.setText("Use prompt as written" if single else "Use front prompt as written")
        self.verbatim_prompt.setToolTip("Send only the Generation prompt, without added instructions.")
        self.generate_front_button.setText("Generate Image" if single else "Generate Front")
        self.generate_front_button.setToolTip(
            "Generate one image from the current description and prompt." if single
            else "Generate only the front from the current description and prompt."
        )
        self.generate_button.setVisible(not single)
        self.complete_button.setVisible(not single)
        self.storage_button.setText("Save image to MediaMan…" if single else "Save views to MediaMan…")
        for view, group in self.view_groups.items():
            active = view in self._active_views()
            group.setVisible(active)
            if active:
                self._preview(view)
        self._show_destination()
        self._update_controls()

    def _dirty(self):
        return self.draft_active and self._draft() != (self.original or Character("", scope=self.scope))

    def _confirm_leave(self):
        if not self._dirty():
            return True
        answer = QMessageBox.question(self, "Unsaved character", "Save changes to this character?",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        return (answer == QMessageBox.Discard or (answer == QMessageBox.Save and self._save()))

    def _show_draft(self, character, *, new=False):
        self.original = None if new else character
        self.draft_active = character is not None
        value = character or Character("")
        self.media_destination = value.media_destination
        self.remote_errors.clear()
        self.view_server = next((mediaman.parse(path)[0] for _, path in value.reference_views
                                 if mediaman.remote(path)), "")
        self.name_edit.setText(value.name)
        self.description_edit.setPlainText(value.description)
        self.prompt_edit.setPlainText(value.generation_prompt)
        self.paths = {view: getattr(value, field) for view, field in VIEWS.items()}
        with QSignalBlocker(self.single_image):
            self.single_image.setChecked(value.single_image)
        self._layout_changed(value.single_image)

    def _load_library(self, selected_name=None):
        try:
            self.characters = load_characters(self.library_path)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Character library error", str(exc))
            self.characters = []
        self.library_location.setText(str(self.library_path))
        with QSignalBlocker(self.character_list):
            self.character_list.clear()
            self.character_list.addItems([character.name for character in self.characters])
            row = next((i for i, item in enumerate(self.characters) if item.name == selected_name), 0)
            row = row if self.characters else -1
            self.character_list.setCurrentRow(row)
        self._show_draft(self.characters[row] if row >= 0 else None)
        self.statusBar().showMessage(f"{len(self.characters)} characters in the {self.scope} library.")

    def _select_character(self, row):
        if self.worker or row < 0:
            return
        name = self.characters[row].name
        if not self._confirm_leave():
            with QSignalBlocker(self.character_list):
                self.character_list.setCurrentRow(next((i for i, item in enumerate(self.characters)
                                                       if self.original and item.name == self.original.name), -1))
            return
        row = next((i for i, item in enumerate(self.characters) if item.name == name), -1)
        with QSignalBlocker(self.character_list):
            self.character_list.setCurrentRow(row)
        self._show_draft(self.characters[row] if row >= 0 else None)

    def _new_character(self):
        if not self._confirm_leave():
            return
        with QSignalBlocker(self.character_list):
            self.character_list.setCurrentRow(-1)
        self._show_draft(Character("", scope=self.scope), new=True)
        self.name_edit.setFocus()

    def _show_destination(self):
        """Display the base name used for new and revised views."""
        if self.media_destination:
            server, folder, filename = mediaman.parse(self.media_destination, output=True, suffix=".png")
            target = filename if self.single_image.isChecked() else f"{Path(filename).stem}-[front, side, back].png"
            self.storage_label.setText(f"{server}/{folder}  ·  {target}")
        elif self.view_server:
            self.storage_label.setText("MediaMan references selected. Choose a destination for new images.")
        else:
            self.storage_label.setText("Save images in the local character library.")

    def _server(self):
        """Start the picker on the server already used by this character, if any."""
        if self.media_destination:
            return mediaman.parse(self.media_destination, output=True, suffix=".png")[0]
        return self.view_server

    def _choose_destination(self):
        """Choose a folder and base name for views to publish with Save Character."""
        try:
            name = project_slug(self.name_edit.text()) if self.name_edit.text().strip() else "character"
            choices = mediaman.pick(self, filename=f"{name}.png", current=self.media_destination,
                                    server=self._server())
        except (RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "MediaMan destination", str(exc))
            return False
        if not choices:
            return False
        self.media_destination = choices[0]
        self._show_destination()
        return True

    def _publish_views(self):
        """Keep verified receipts in the draft so retrying skips successful uploads."""
        pending = [view for view in self._active_views() if self.paths[view] and not mediaman.remote(self.paths[view])]
        if not pending:
            return True
        if not self.media_destination:
            if not self._server():
                return True
            if not self._choose_destination():
                return False
        sources = {}
        for view in pending:
            source = Path(self.paths[view])
            image = EditImage.from_file(source)
            if image.format != "PNG" or source.suffix.lower() != ".png":
                source = image.save(Path(self.temporary.name) / f"{uuid.uuid4().hex}.png")
            sources[view] = source
        for view, source in sources.items():
            destination = (self.media_destination if self.single_image.isChecked()
                           else mediaman.view_destination(self.media_destination, view))
            receipt = mediaman.upload(self, destination, source, suffix=".png")
            self.local_views[receipt] = str(source)
            self.paths[view] = receipt
            self._preview(view)
        return True

    def _save(self):
        if not self.draft_active or self.worker:
            return False
        try:
            if not self.name_edit.text().strip():
                raise ValueError("Enter a character name.")
            if not self._publish_views():
                return False
            saved = update_character(self.original, self._draft(), self.library_path)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Save character", str(exc))
            return False
        self._load_library(saved.name)
        self.statusBar().showMessage(f"Saved {saved.name} to the {self.scope} library.")
        return True

    def _delete(self):
        if self.original is None or not self._confirm_leave():
            return
        character = self.original
        if QMessageBox.question(self, "Delete character", f"Delete {character.name!r} from the {self.scope} library?\n"
                                "Projects using this character may need their selections updated.") != QMessageBox.Yes:
            return
        try:
            update_character(character, None, self.library_path)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Delete character", str(exc))
            return
        self._load_library()

    def _reload(self):
        if self._confirm_leave():
            self._load_library(self.original.name if self.original else None)

    def _switch_library(self):
        requested = self.library_combo.currentData()
        if requested == self.scope:
            return
        if not self._confirm_leave():
            with QSignalBlocker(self.library_combo):
                self.library_combo.setCurrentIndex(self.library_combo.findData(self.scope))
            return
        self.scope = requested
        self._load_library()

    def _open_project(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Open Project Library", str(project_directory()),
                                                 "Venice and Suno projects (*.json)")
        if filename and self._confirm_leave():
            try:
                self._set_project(filename)
            except (OSError, ValueError, RuntimeError) as exc:
                QMessageBox.warning(self, "Open project", str(exc))

    def _set_project(self, filename):
        paths = character_project_paths(filename)
        self.project_file = Path(filename).resolve()
        self.project_paths = paths
        with QSignalBlocker(self.library_combo):
            self.library_combo.clear()
            self.library_combo.addItem("Global Library", "global")
            self.library_combo.addItem(f"Project: {paths.root.name}", "project")
            self.library_combo.setCurrentIndex(1)
        self.scope = "project"
        self._load_library()

    def _copy_character(self):
        if not self.original or not self._confirm_leave():
            return
        character = replace(self.original)
        self.scope = "project" if self.scope == "global" else "global"
        with QSignalBlocker(self.library_combo):
            self.library_combo.setCurrentIndex(self.library_combo.findData(self.scope))
        self._load_library()
        with QSignalBlocker(self.character_list):
            self.character_list.setCurrentRow(-1)
        character.scope = self.scope
        self._show_draft(character, new=True)
        self.statusBar().showMessage("Review the copy and save it to this library.")

    def _local_view(self, view):
        """Resolve a view for preview, editing or generation without changing the saved reference."""
        path = self.paths[view]
        if mediaman.remote(path):
            if path not in self.local_views:
                self.local_views[path] = mediaman.download(self, path, Path(self.temporary.name))
            return self.local_views[path]
        return path

    def _preview(self, view):
        preview = self.previews[view]
        path = self.paths[view]
        preview.placeholder = "No image"
        image = None
        self.remote_errors.pop(view, None)
        if path:
            try:
                image = EditImage.from_file(self._local_view(view))
            except (OSError, ValueError, RuntimeError) as exc:
                preview.placeholder = "Missing or unreadable image"
                if mediaman.remote(path):
                    self.remote_errors[view] = str(exc)
                    preview.placeholder = "MediaMan view unavailable. Reload to retry."
        preview.set_image(image)
        preview.setToolTip(self.remote_errors.get(view, path))
        suffix = " — primary reference" if view == "Front" else ""
        if mediaman.remote(path):
            suffix = " — MediaMan"
        self.blank_views.discard(view)
        if image is not None and not character_image_has_detail(image):
            self.blank_views.add(view)
            suffix = " — no visible detail"
            preview.setToolTip(f"{path}\nImport or regenerate this view to replace the image.")
        label = self._view_label(view)
        self.view_groups[view].setTitle(f"{label}{suffix}")
        self.remote_buttons[view].setToolTip(f"Use an existing MediaMan image for the {label.lower()}.")
        self.view_actions[view][3].setToolTip(f"Generate the {label.lower()} from a reference image.")
        self.view_actions[view][4].setToolTip(f"View the {label.lower()} full screen. Press Esc to return.")

    def _show_full_screen(self, view):
        source = self.previews[view].source
        if source.isNull():
            return
        # GNOME confines dialog-type windows to the work area even in full screen.
        # Keep QDialog's Escape handling but request a normal top-level window.
        dialog = QDialog(self, Qt.Window | Qt.FramelessWindowHint)
        dialog.setWindowTitle(f"{self._view_label(view)} — Esc to return")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setScreen(self.screen())
        dialog.setGeometry(self.screen().geometry())
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        preview = ImagePreview("")
        preview.setStyleSheet("background: black;")
        preview.set_pixmap(source)
        layout.addWidget(preview)
        dialog.showFullScreen()

    def _stage_image(self, view, image):
        try:
            prefix = project_slug(self.name_edit.text())
        except ValueError:
            prefix = "character"
        suffix = "image" if self.single_image.isChecked() else view.lower()
        target = Path(self.temporary.name) / f"{prefix}-{suffix}-{uuid.uuid4().hex[:10]}.png"
        image.save(target)
        self.paths[view] = str(target)
        self._show_destination()
        self._preview(view)
        self._update_controls()

    def _import_view(self, view):
        filename, _ = QFileDialog.getOpenFileName(self, f"Import {self._view_label(view)}", self.paths[view], IMAGE_FILTER)
        if filename:
            try:
                # Snapshot the file so changes to the original cannot affect the draft.
                self._stage_image(view, EditImage.from_file(filename))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Import image", str(exc))

    def _import_remote(self, view):
        """Attach a MediaMan ID only after the chosen image has been decoded."""
        try:
            choices = mediaman.pick(self, current=self.paths[view], server=self._server())
            if not choices:
                return
            value = choices[0]
            local = mediaman.download(self, value, Path(self.temporary.name))
            EditImage.from_file(local)
            self.local_views[value] = local
            self.view_server = mediaman.parse(value)[0]
            self.paths[view] = value
            self._preview(view)
            self._show_destination()
            self._update_controls()
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Import from MediaMan", str(exc))

    def _clear_view(self, view):
        self.paths[view] = ""
        self._show_destination()
        self._preview(view)
        self._update_controls()

    def _choose_reference_path(self, view):
        other_views = [source for source in self._active_views() if source != view]
        sources = {self._view_label(source): self._local_view(source) for source in (*other_views, view)
                   if not self.previews[source].source.isNull()}
        if sources:
            reference, accepted = QInputDialog.getItem(
                self, f"Generate {self._view_label(view)} from Image", "Reference image",
                [*sources, "Image file…"], 0, False,
            )
            if not accepted:
                return ""
            if reference in sources:
                return sources[reference]
        filename, _ = QFileDialog.getOpenFileName(self, f"Choose Reference for {self._view_label(view)}", "", IMAGE_FILTER)
        return filename

    def _generate_from_image(self, view):
        path = self._choose_reference_path(view)
        if not path:
            return
        try:
            reference = EditImage.from_file(path)
            reference.validate_input()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Reference image", str(exc))
            return
        operation = partial(generate_character_view, self._draft(), view, reference,
                            selected_image_model(self.edit_model, EditModel), self.api_key_edit.text().strip(),
                            aspect_ratio=self.aspect.currentText(), safe_mode=self.safe_mode.isChecked(),
                            budget=self._budget())
        self._start_request(operation, partial(self._single_view_finished, view),
                            f"Generating {self._view_label(view).lower()} from reference image…")

    def _single_view_finished(self, view, image):
        if self._accept_view(view, image):
            self.statusBar().showMessage(f"{self._view_label(view)} generated. Review the image and Save Character.")

    def _edit_view(self, view):
        try:
            path = self._local_view(view)
            EditImage.from_file(path).validate_input()
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Edit view", str(exc))
            return
        model = selected_image_model(self.edit_model, EditModel)
        self.view_editor = CharacterViewEditor(self, view, path, self.api_key_edit.text().strip(),
                                               model, partial(self._accept_view, view))
        self.view_editor.destroyed.connect(self._view_editor_closed)
        self.view_editor.show()
        self._update_controls()

    def _accept_view(self, view, image):
        try:
            self._stage_image(view, image)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Store character view", str(exc))
            return False
        return True

    def _view_editor_closed(self):
        self.view_editor = None
        self._update_controls()

    def _refresh_models(self):
        self._start_request(partial(fetch_image_models, self.api_key_edit.text().strip()), self._models_loaded,
                            "Loading Venice image models…")

    def _models_loaded(self, result):
        text_models, edit_models = result
        text_id = selected_image_model(self.text_model, TextImageModel).model_id
        edit_id = selected_image_model(self.edit_model, EditModel).model_id
        populate_image_models(self.text_model, text_models, text_id)
        populate_image_models(self.edit_model, edit_models, edit_id)
        self._update_resolutions()
        self.statusBar().showMessage(
            f"Loaded {len(text_models)} text-to-image and {len(edit_models)} image-to-image models."
        )

    def _update_resolutions(self):
        model = selected_image_model(self.text_model, TextImageModel)
        tiers = (model.constraints.get("resolutions") or model.pricing.get("resolutions")
                 or model.pricing.get("quality") or ())
        if not model.constraints and not model.pricing:
            tiers = ("1K", "2K", "4K")
        previous = self.resolution.currentText()
        with QSignalBlocker(self.resolution):
            self.resolution.clear()
            self.resolution.addItem("Model default", None)
            for tier in tiers:
                self.resolution.addItem(tier, tier)
            self.resolution.setCurrentIndex(max(0, self.resolution.findText(previous)))
        self._update_controls()

    def _missing_views(self):
        return {view for view in self._active_views()
                if self.previews[view].source.isNull() or view in self.blank_views}

    def _generate(self, missing_only, *, front_only=False):
        front_only = front_only or self.single_image.isChecked()
        if missing_only and self.remote_errors:
            QMessageBox.warning(self, "MediaMan views unavailable", "Reload the character before generating missing views.")
            return
        if not missing_only and not front_only and any(self.paths.values()):
            if QMessageBox.question(self, "Regenerate turnaround", "Generate a new front, side and back view? "
                                    "Save the character after reviewing the new images.") != QMessageBox.Yes:
                return
        existing = {}
        if missing_only:
            missing = self._missing_views()
            for view, path in self.paths.items():
                if view not in missing:
                    try:
                        existing[view] = EditImage.from_file(self._local_view(view))
                    except (OSError, ValueError):
                        continue
        self.replace_turnaround = not missing_only and not front_only
        self.failed_staging = False
        text_model = selected_image_model(self.text_model, TextImageModel)
        edit_model = selected_image_model(self.edit_model, EditModel)
        front_prompt = self.prompt_edit.toPlainText() if self.verbatim_prompt.isChecked() else None
        operation = partial(generate_character_views, self._draft(), text_model, edit_model, self.api_key_edit.text().strip(),
                            aspect_ratio=self.aspect.currentText(), existing=existing, front_only=front_only,
                            resolution=self.resolution.currentData(), safe_mode=self.safe_mode.isChecked(),
                            front_prompt=front_prompt, on_view=self.generated_view.emit, budget=self._budget())
        message = f"Generating {self._view_label('Front').lower()}…" if front_only else "Generating character views…"
        self._start_request(operation, self._generation_finished, message)

    @Slot(str, object)
    def _received_view(self, view, image):
        try:
            self._stage_image(view, image)
            if view == "Front" and self.replace_turnaround:
                self._clear_view("Side")
                self._clear_view("Back")
        except (OSError, ValueError) as exc:
            self.failed_staging = True
            QMessageBox.warning(self, "Store generated view", str(exc))
            return
        self.statusBar().showMessage(f"{self._view_label(view)} generated.")

    def _generation_finished(self, result):
        if self.failed_staging:
            self.statusBar().showMessage("Some generated views could not be stored. Review the available images.")
        elif self.single_image.isChecked():
            self.statusBar().showMessage("Review the image and Save Character.")
        elif result.keys() == {"Front"}:
            self.statusBar().showMessage("Review the front view. Generate again, complete missing views, or save.")
        else:
            self.statusBar().showMessage("Generation complete. Review the views and Save Character.")

    def _start_request(self, operation, callback, message):
        if self.worker:
            return
        self.worker = RequestWorker(operation, self)
        self.request_callback = callback
        self.worker.result_ready.connect(self._request_succeeded)
        self.worker.failed.connect(self._request_failed)
        self.worker.finished.connect(self._request_finished)
        self.progress.show()
        self.statusBar().showMessage(message)
        self._update_controls()
        self.worker.start()

    @Slot(object)
    def _request_succeeded(self, result):
        self.request_callback(result)

    @Slot(str)
    def _request_failed(self, message):
        if self.request_callback == self._models_loaded:
            self.statusBar().showMessage("Model refresh failed. The previous model lists are still available.")
        else:
            self.statusBar().showMessage("Generation stopped. Review the available views before continuing.")
        QMessageBox.warning(self, "Venice request failed", message)

    @Slot()
    def _request_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.request_callback = None
        self.progress.hide()
        self._update_controls()

    def _update_controls(self, *_args):
        if not hasattr(self, "save_button"):
            return
        ready = self.worker is None and self.view_editor is None
        active = ready and self.draft_active
        for widget in (self.library_combo, self.project_button, self.character_list, self.new_button, self.reload_button,
                       self.new_action, self.open_action, self.api_key_edit, self.text_model, self.edit_model, self.aspect,
                       self.resolution, self.safe_mode, self.verbatim_prompt):
            widget.setEnabled(ready)
        for widget in (self.name_edit, self.description_edit, self.prompt_edit, self.single_image):
            widget.setEnabled(active)
        self.delete_button.setEnabled(active and self.original is not None)
        self.copy_button.setEnabled(active and self.original is not None and self.project_paths is not None)
        self.save_button.setEnabled(active and bool(self.name_edit.text().strip()))
        self.save_action.setEnabled(self.save_button.isEnabled())
        self.storage_button.setEnabled(active)
        has_key = has_venice_credentials(self.api_key_edit.text().strip())
        self.refresh_models_button.setEnabled(ready and has_key)
        has_prompt = bool(self.prompt_edit.toPlainText().strip())
        if not self.verbatim_prompt.isChecked():
            has_prompt = bool(self.name_edit.text().strip() and (has_prompt or self.description_edit.toPlainText().strip()))
        can_generate_from_text = active and has_key and has_prompt and bool(self.text_model.currentText().strip())
        can_generate_from_image = active and has_key and bool(self.edit_model.currentText().strip())
        self.generate_front_button.setEnabled(can_generate_from_text)
        single = self.single_image.isChecked()
        self.generate_button.setEnabled(not single and can_generate_from_text and can_generate_from_image)
        missing = self._missing_views()
        self._update_cost(missing)
        self.complete_button.setEnabled(not single and active and has_key and bool(missing) and not self.remote_errors
                                        and ("Front" not in missing or can_generate_from_text)
                                        and (not missing.intersection(("Side", "Back")) or can_generate_from_image))
        for view, (import_button, edit_button, clear_button, reference_button, full_screen_button) in self.view_actions.items():
            enabled = active and view in self._active_views()
            has_image = enabled and not self.previews[view].source.isNull()
            import_button.setEnabled(enabled)
            self.remote_buttons[view].setEnabled(enabled)
            edit_button.setEnabled(has_image)
            full_screen_button.setEnabled(has_image)
            clear_button.setEnabled(enabled and bool(self.paths[view]))
            reference_button.setEnabled(enabled and can_generate_from_image)

    def _update_cost(self, missing):
        text_model = selected_image_model(self.text_model, TextImageModel)
        edit_model = selected_image_model(self.edit_model, EditModel)
        if not text_model.pricing and not edit_model.pricing:
            self.cost_label.setText("Select Refresh Models to load prices.")
            return
        costs = estimate_character_costs(text_model, edit_model, self.aspect.currentText(), missing,
                                         resolution=self.resolution.currentData())
        prices = [f"${cost:.4f}" if cost is not None else "unavailable" for cost in costs]
        if self.single_image.isChecked():
            self.cost_label.setText(f"Image {prices[0]}")
        else:
            self.cost_label.setText(f"Front {prices[0]}   ·   All 3 {prices[1]}   ·   Missing {prices[2]}")

    def closeEvent(self, event):
        """Allow closing after generation and unsaved changes have been resolved."""
        if self.worker or self.view_editor or not self._confirm_leave():
            event.ignore()
            return
        text_id = selected_image_model(self.text_model, TextImageModel).model_id
        edit_id = selected_image_model(self.edit_model, EditModel).model_id
        self.preferences.setValue(f"models/{DEFAULT_TEXT_MODEL}", text_id)
        self.preferences.setValue(f"models/{DEFAULT_REFERENCE_MODEL}", edit_id)
        self.preferences.setValue("aspect", self.aspect.currentText())
        self.preferences.setValue("resolution", self.resolution.currentText())
        self.preferences.setValue("safe_mode", self.safe_mode.isChecked())
        self.temporary.cleanup()
        super().closeEvent(event)


def main(argv=None):
    """Start the standalone character editor, optionally opening a project's local library."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", help="Existing video, slideshow or Suno project JSON file")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv[:1])
    try:
        window = CharacterEditorWindow(args.project)
    except (OSError, ValueError, RuntimeError) as exc:
        QMessageBox.critical(None, "Could not open character editor", str(exc))
        return 1
    window.show()
    return app.exec()
