"""Desktop manager for the dedicated Venice AI API keyring."""

from functools import partial
import sys

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

from modules.image_edit_gui import RequestWorker
from modules.qt_menus import add_about_menu, add_full_screen_menu, add_quit_action
from modules.qt_theme import add_theme_menu
from modules.qt_window import fit_window_to_available_screen
from modules.venice_credentials import (
    COLLECTION_LABEL, CredentialError, credential_source, delete_keyring_api_key,
    keyring_is_locked, keyring_provider_name, lock_keyring, migrate_environment_api_key, set_credential_source,
    store_keyring_api_key, unlock_keyring,
)


class KeyringWindow(QMainWindow):
    """Save, migrate, replace and manage a Venice key without displaying its stored value."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Venice AI API Keyring")
        self.resize(620, 260)
        add_quit_action(self)
        add_full_screen_menu(self)
        add_about_menu(self, self.windowTitle(), "Store, unlock and lock the shared Venice API key.")
        add_theme_menu(self, QSettings("VeniceAI", "Keyring"))
        self.worker = None
        self.source = QLabel()
        self.lock_state = QLabel()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Enter a new Venice API key")
        self.store_button = QPushButton("Store or Replace Key")
        self.import_button = QPushButton("Import Existing Key")
        self.unlock_button = QPushButton("Unlock")
        self.lock_button = QPushButton("Lock")
        self.delete_button = QPushButton("Delete Stored Key")
        self.environment_button = QPushButton("Use Environment")
        self.refresh_button = QPushButton("Refresh Status")

        content = QWidget(self)
        self.setCentralWidget(content)
        layout = QVBoxLayout(content)
        details = QFormLayout()
        details.addRow("Storage provider", QLabel(keyring_provider_name()))
        details.addRow("Collection", QLabel(COLLECTION_LABEL))
        details.addRow("Credential source", self.source)
        details.addRow("Keyring state", self.lock_state)
        entry = QHBoxLayout()
        entry.addWidget(self.key_edit, 1)
        entry.addWidget(self.store_button)
        details.addRow("API key", entry)
        layout.addLayout(details)
        if sys.platform == "win32":
            description = "Choose a separate Venice keyring passphrase of at least 12 characters in the Windows credential prompt."
        else:
            description = "Choose a non-empty password in the system keyring prompt, separate from your login password."
        explanation = QLabel(f"{description} Reopen the Venice tools after changing the credential source.")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        actions = QHBoxLayout()
        for button in (self.import_button, self.unlock_button, self.lock_button, self.refresh_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        management = QHBoxLayout()
        management.addWidget(self.delete_button)
        management.addWidget(self.environment_button)
        management.addStretch()
        layout.addLayout(management)
        layout.addStretch()
        layout.addWidget(self.status)

        self.key_edit.textChanged.connect(self._update_controls)
        self.store_button.clicked.connect(self._store)
        self.import_button.clicked.connect(lambda: self._start(migrate_environment_api_key, "Importing existing credential…"))
        self.unlock_button.clicked.connect(lambda: self._start(unlock_keyring, "Waiting for keyring unlock…"))
        self.lock_button.clicked.connect(lambda: self._start(lock_keyring, "Locking keyring…"))
        self.refresh_button.clicked.connect(self.refresh_status)
        self.delete_button.clicked.connect(self._delete)
        self.environment_button.clicked.connect(self._use_environment)
        self._update_controls()
        fit_window_to_available_screen(self, center=True)
        QTimer.singleShot(0, self.refresh_status)

    def _update_controls(self, *_args):
        idle = self.worker is None
        for control in (self.key_edit, self.import_button, self.unlock_button, self.lock_button,
                        self.delete_button, self.environment_button, self.refresh_button):
            control.setEnabled(idle)
        self.store_button.setEnabled(idle and bool(self.key_edit.text().strip()))

    def _store(self):
        key = self.key_edit.text().strip()
        self.key_edit.clear()
        self._start(partial(store_keyring_api_key, key), "Saving key and locking keyring…")

    def _delete(self):
        if QMessageBox.question(self, "Delete stored Venice key", "Remove the API key from the Venice keyring?",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self._start(delete_keyring_api_key, "Deleting stored key…")

    def _use_environment(self):
        if QMessageBox.question(self, "Change credential source", "Use environment or local-file credentials for Venice applications?",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self._start(partial(set_credential_source, "environment"), "Selecting environment credentials…")

    @staticmethod
    def _state(operation=None):
        if operation is not None:
            operation()
        source = credential_source()
        try:
            state = "Locked" if keyring_is_locked() else "Unlocked"
            message = "Keyring status updated."
        except CredentialError as exc:
            state = "Unavailable"
            message = str(exc)
        return source, state, message

    def refresh_status(self):
        """Read the credential source and lock state without unlocking the collection."""
        self._start(None, "Checking keyring status…")

    def _start(self, operation, message):
        if self.worker is not None:
            return
        self.status.setText(message)
        self.worker = RequestWorker(partial(self._state, operation), self)
        self.worker.result_ready.connect(self._show_state)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self._update_controls()
        self.worker.start()

    def _show_state(self, result):
        source, state, message = result
        self.source.setText(keyring_provider_name() if source == "keyring" else "Environment or local file")
        self.lock_state.setText(state)
        self.status.setText(message)

    def _finished(self):
        self.worker.operation = None
        self.worker.deleteLater()
        self.worker = None
        self._update_controls()

    def closeEvent(self, event):
        """Keep the manager alive while the native credential provider is completing an operation."""
        if self.worker is not None:
            event.ignore()
            return
        self.key_edit.clear()
        super().closeEvent(event)


def main():
    """Launch the keyring manager in the current desktop session."""
    app = QApplication(sys.argv)
    window = KeyringWindow()
    window.show()
    return app.exec()
