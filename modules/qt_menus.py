"""Provide consistent File and Help menu actions for the desktop suite."""

from html import escape

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QPushButton,
)

from modules import suite_storage


class StorageDialog(QDialog):
    """Choose a Projects root and preview its standalone output paths."""

    saved = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Storage Settings")
        self.resize(720, 0)
        layout = QFormLayout(self)
        self.fields = {}
        for key, path in suite_storage.directories().items():
            label = suite_storage.DIRECTORIES[key]
            field = self.fields[key] = QLineEdit(str(path))
            if key != "projects":
                field.setReadOnly(True)
                layout.addRow(f"Standalone {label}", field)
                continue
            browse = QPushButton("Browse…")
            browse.clicked.connect(lambda _, edit=field, title=label: self._browse(edit, title))
            row = QHBoxLayout()
            row.addWidget(field)
            row.addWidget(browse)
            layout.addRow(label, row)
        self.fields["projects"].textChanged.connect(self._preview_paths)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def _preview_paths(self, value):
        try:
            paths = suite_storage.directories(value.strip())
        except (OSError, ValueError, RuntimeError):
            paths = {}
        for key, field in self.fields.items():
            if key != "projects":
                field.setText(str(paths.get(key, "")))

    def _browse(self, field, title):
        directory = QFileDialog.getExistingDirectory(self, title, field.text())
        if directory:
            field.setText(directory)

    def accept(self):
        """Save valid locations and leave the dialog open on errors."""
        try:
            suite_storage.save_directories({"projects": self.fields["projects"].text()})
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Storage Settings", str(exc))
            return
        self.saved.emit()
        super().accept()


def add_quit_action(window, file_menu=None):
    """Add Quit with the platform shortcut through the window's close handler."""
    if file_menu is None:
        file_menu = window.menuBar().addMenu("&File")
    actions = file_menu.actions()
    if actions and not actions[-1].isSeparator():
        file_menu.addSeparator()
    window.file_menu = file_menu
    window.storage_action = file_menu.addAction("Storage Settings…")

    def edit_storage():
        dialog = StorageDialog(window)
        if hasattr(window, "refresh_storage_defaults"):
            dialog.saved.connect(window.refresh_storage_defaults)
        dialog.exec()
        dialog.deleteLater()

    window.storage_action.triggered.connect(edit_storage)
    window.quit_action = QAction("&Quit", window)
    window.quit_action.setShortcuts(QKeySequence.StandardKey.Quit)
    window.quit_action.triggered.connect(window.close)
    file_menu.addAction(window.quit_action)
    return window.quit_action


def add_full_screen_menu(window):
    """Add View → Toggle Full Screen with the suite-wide F11 shortcut."""
    window.view_menu = window.menuBar().addMenu("&View")
    window.full_screen_action = window.view_menu.addAction("Toggle &Full Screen")
    window.full_screen_action.setShortcut(QKeySequence("F11"))
    window.full_screen_action.triggered.connect(
        lambda: window.showNormal() if window.isFullScreen() else window.showFullScreen()
    )
    return window.full_screen_action


def add_about_menu(window, name, purpose):
    """Add Help → About with an application-specific description and author credit."""
    menu = window.menuBar().addMenu("&Help")
    action = menu.addAction(f"&About {name}…")
    text = f"<h3>{escape(name)}</h3><p>{escape(purpose)}</p><p>Author: Michael Uman</p>"
    action.triggered.connect(lambda: QMessageBox.about(window, f"About {name}", text))
    return action
