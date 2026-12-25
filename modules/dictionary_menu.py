"""Shared dictionary management and selection for desktop tools."""

from functools import partial
import json
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QSettings, Signal
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox,
)

from modules.colorizer import DEFAULT_DICTIONARY, compile_config, load_config
from modules.dictionary_editor import DictionaryEditor
from modules.dictionary_library import DictionaryLibrary, SAMPLE_UUID


_ERRORS = (OSError, ValueError, RuntimeError, OverflowError)


class DictionaryMenu(QMenu):
    """Offer a common dictionary library and notify the window when its selection changes."""

    changed = Signal()

    def __init__(self, window, *, project_selection=False):
        super().__init__("&Dictionary", window)
        window.menuBar().addMenu(self)
        self.library = DictionaryLibrary()
        self._project_selection = project_selection
        self._identifier = None
        self.entries = ()
        self.active = None
        self.groups = load_config(DEFAULT_DICTIONARY)
        self.new_action = self.addAction("New Dictionary…", self._new)
        self.import_action = self.addAction("Import Dictionary…", self._import)
        self.edit_action = self.addAction("Edit Dictionary…", self._edit)
        self.delete_action = self.addAction("Delete Dictionary…", self._delete)
        self.addSeparator()
        self.use_menu = self.addMenu("Use Dictionary")
        self.use_menu.setToolTipsVisible(True)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._refresh)
        if not project_selection:
            self._migrate_preference()
        self._refresh()

    def set_project_dictionary(self, identifier):
        """Restore a project's UUID, or use the shared selection for a new project."""
        self._identifier = identifier
        self._refresh()

    def _migrate_preference(self):
        settings = QSettings("VeniceAI", "ImageToText")
        previous = settings.value("paths/highlight_dictionary", "", str)
        if not previous:
            return
        path = Path(previous)
        try:
            if path != DEFAULT_DICTIONARY:
                self.library.store(path.stem, "Imported from Image to Text", path.read_text(encoding="utf-8-sig"))
        except _ERRORS as exc:
            self.parent().statusBar().showMessage(f"Could not import the previous dictionary: {exc}")
            return
        settings.remove("paths/highlight_dictionary")
        settings.sync()

    def _refresh(self):
        try:
            self.entries, selected = self.library.snapshot()
            if self._project_selection and self._identifier:
                selected = next((entry for entry in self.entries if entry.uuid == self._identifier), None)
                if selected is None:
                    raise ValueError("The project dictionary is unavailable. Choose a dictionary.")
            self.groups = load_config(selected.path)
            self.active = selected
            if self._project_selection:
                self._identifier = selected.uuid
        except _ERRORS as exc:
            self.active = None
            if self._project_selection:
                self.groups = []
                self.parent().statusBar().showMessage(str(exc))
            else:
                self.groups = load_config(DEFAULT_DICTIONARY)
                self.parent().statusBar().showMessage(f"Using the sample dictionary. {exc}")
        manifest = str(self.library.manifest)
        if self.library.manifest.is_file() and manifest not in self._watcher.files():
            self._watcher.addPath(manifest)
        self.use_menu.clear()
        for entry in self.entries:
            action = self.use_menu.addAction(entry.name.replace("&", "&&"), partial(self._select, entry.uuid))
            action.setCheckable(True)
            action.setChecked(entry == self.active or (self.active is None and not self._project_selection
                                                        and entry.uuid == SAMPLE_UUID))
            action.setToolTip(entry.comment or entry.path)
        has_custom = any(entry.uuid != SAMPLE_UUID for entry in self.entries)
        self.edit_action.setEnabled(has_custom)
        self.delete_action.setEnabled(has_custom)
        self.changed.emit()

    def _select(self, identifier):
        try:
            if self._project_selection:
                self._identifier = identifier
            else:
                self.library.select(identifier)
        except _ERRORS as exc:
            QMessageBox.warning(self.parent(), "Use Dictionary", str(exc))
        self._refresh()

    def _choose(self, title):
        custom = [entry for entry in self.entries if entry.uuid != SAMPLE_UUID]
        if not custom:
            return None
        selected = custom.index(self.active) if self.active in custom else 0
        name, accepted = QInputDialog.getItem(
            self.parent(), title, "Dictionary", [entry.name for entry in custom], selected, False)
        if accepted:
            return next(entry for entry in custom if entry.name == name)
        return None

    def _editor(self, name, comment, text=None, identifier=None):
        config = None
        if text is not None:
            try:
                config = json.loads(text)
                compile_config(config)
            except _ERRORS as exc:
                QMessageBox.warning(self.parent(), "Open Dictionary", str(exc))
                return
        dialog = DictionaryEditor(self.parent(), name, comment, config)
        while dialog.exec() == QDialog.Accepted:
            try:
                entry = self.library.store(dialog.name.text(), dialog.comment.text(), json.dumps(dialog.config),
                                           identifier=identifier)
                if self._project_selection and identifier is None:
                    self._identifier = entry.uuid
            except _ERRORS as exc:
                QMessageBox.warning(dialog, "Save Dictionary", str(exc))
                continue
            self._refresh()
            break
        dialog.deleteLater()

    def _new(self):
        self._editor("", "")

    def _import(self):
        filename, _ = QFileDialog.getOpenFileName(self.parent(), "Import Dictionary", "", "JSON dictionaries (*.json)")
        if filename:
            path = Path(filename)
            try:
                text = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                QMessageBox.warning(self.parent(), "Import Dictionary", str(exc))
                return
            self._editor(path.stem, "", text)

    def _edit(self):
        entry = self._choose("Edit Dictionary")
        if entry:
            try:
                text = Path(entry.path).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                QMessageBox.warning(self.parent(), "Edit Dictionary", str(exc))
                return
            self._editor(entry.name, entry.comment, text, entry.uuid)

    def _delete(self):
        entry = self._choose("Delete Dictionary")
        if not entry:
            return
        message = f"Delete the managed copy of {entry.name}?"
        if entry == self.active:
            message += "\nThe sample dictionary will become active."
        if QMessageBox.question(self.parent(), "Delete Dictionary", message,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.library.delete(entry.uuid)
            if self._project_selection and entry == self.active:
                self._identifier = SAMPLE_UUID
        except _ERRORS as exc:
            QMessageBox.warning(self.parent(), "Delete Dictionary", str(exc))
        self._refresh()
