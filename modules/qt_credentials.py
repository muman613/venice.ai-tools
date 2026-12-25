"""Common Qt credential field behavior for the Venice desktop applications."""

from PySide6.QtWidgets import QLineEdit

from modules.venice_credentials import keyring_enabled, keyring_provider_name


def api_key_field(load_key):
    """Create a masked legacy key field or a read-only indication of keyring mode."""
    field = QLineEdit()
    field.setEchoMode(QLineEdit.EchoMode.Password)
    if keyring_enabled():
        field.setReadOnly(True)
        field.setPlaceholderText(f"{keyring_provider_name()} (unlock when needed)")
        field.setToolTip("Manage the shared key in Venice AI API Keyring. Restart after changing credential source.")
    else:
        field.setText(load_key() or "")
        field.setPlaceholderText("VENICE_API_KEY")
    return field
