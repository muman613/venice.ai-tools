"""Offline checks for shared Venice keyring management and API credential gates."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

if sys.platform == "linux":
    import secretstorage
    from secretstorage.exceptions import SecretServiceNotAvailableException

from modules import image_to_text, venice_credentials as credentials


@unittest.skipUnless(sys.platform == "linux", "Linux Secret Service regression coverage.")
class CredentialTests(unittest.TestCase):
    """Use a disposable source preference and a mocked, stateful Secret Service."""

    @classmethod
    def setUpClass(cls):
        """Keep the Qt application available for the desktop credential tests."""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        """Set up credential fixtures without touching the desktop keyring."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {"XDG_CONFIG_HOME": directory.name,
                                                  "VENICE_API_KEY": "legacy-fixture"}))
        os.environ.pop(credentials.SOURCE_VARIABLE, None)
        self.stack.enter_context(patch.object(credentials, "env_file_candidates", return_value=(self.root / ".env",)))
        self.connection = Mock()
        self.collection = Mock()
        self.collection.get_label.return_value = credentials.COLLECTION_LABEL
        self.locked = True
        self.collection.is_locked.side_effect = lambda: self.locked

        def unlock(**_kwargs):
            self.locked = False
            return False

        def lock():
            self.locked = True

        self.collection.unlock.side_effect = unlock
        self.collection.lock.side_effect = lock
        self.item = Mock()
        self.item.is_locked.return_value = False
        self.item.get_secret.return_value = b"keyring-fixture"
        self.collection.search_items.return_value = [self.item]
        self.other = Mock()
        self.other.get_label.return_value = "Login"
        self.connect = self.stack.enter_context(patch.object(secretstorage, "dbus_init", return_value=self.connection))
        self.collections = self.stack.enter_context(patch.object(secretstorage, "get_all_collections",
                                                           return_value=[self.other, self.collection]))
        self.create = self.stack.enter_context(patch.object(secretstorage, "create_collection", return_value=self.collection))

    def test_store_creates_dedicated_collection_and_locks_it(self):
        """Store the secret only in the dedicated collection and select keyring mode."""
        self.collections.return_value = [self.other]
        credentials.store_keyring_api_key("new-fixture")
        self.create.assert_called_once_with(self.connection, credentials.COLLECTION_LABEL)
        self.collection.create_item.assert_called_once_with(
            credentials.ITEM_LABEL, credentials.ITEM_ATTRIBUTES, b"new-fixture", replace=True)
        self.collection.lock.assert_called_once_with()
        self.assertTrue(self.locked)
        self.assertEqual(credentials.credential_source_path().read_text(), "keyring\n")
        self.other.create_item.assert_not_called()
        self.connection.close.assert_called_once_with()

    def test_store_replaces_item_without_creating_another_collection(self):
        """An existing Venice collection is reused for subsequent saves."""
        credentials.store_keyring_api_key("replacement-fixture")
        self.create.assert_not_called()
        self.assertEqual(self.collection.create_item.call_args.args[2], b"replacement-fixture")
        self.assertTrue(self.collection.create_item.call_args.kwargs["replace"])

    def test_lock_requires_another_unlock_before_retrieval(self):
        """Read the key only after unlock and repeat the check after relocking."""
        credentials.set_credential_source("keyring")
        self.assertEqual(credentials.get_venice_api_key(), "keyring-fixture")
        credentials.lock_keyring()
        self.assertEqual(credentials.get_venice_api_key(), "keyring-fixture")
        self.assertEqual(self.collection.unlock.call_count, 2)
        self.assertEqual(self.item.get_secret.call_count, 2)

    def test_canceled_unlock_does_not_fall_back_or_call_venice(self):
        """A canceled OS prompt prevents a network request even with an existing key."""
        credentials.set_credential_source("keyring")
        self.collection.unlock.side_effect = None
        self.collection.unlock.return_value = True
        with patch.object(image_to_text.requests, "get") as get:
            with self.assertRaisesRegex(credentials.CredentialError, "unlock was canceled"):
                image_to_text.fetch_vision_models(api_key="explicit-legacy-fixture")
        get.assert_not_called()
        self.item.get_secret.assert_not_called()
        self.connection.close.assert_called_once_with()

    def test_invalid_preference_fails_closed(self):
        """Reject a damaged source preference even when an environment key exists."""
        credentials.set_credential_source("keyring")
        credentials.credential_source_path().write_bytes(b"\xff")
        with self.assertRaisesRegex(credentials.CredentialError, "source preference"):
            credentials.get_venice_api_key()
        self.connect.assert_not_called()

    def test_background_check_never_prompts(self):
        """Automatic account and price refreshes can defer until the collection is open."""
        credentials.set_credential_source("keyring")
        with self.assertRaisesRegex(credentials.CredentialError, "locked"):
            credentials.require_venice_api_key(unlock=False)
        self.collection.unlock.assert_not_called()
        self.item.get_secret.assert_not_called()

    def test_missing_service_and_item_fail_closed(self):
        """A missing Secret Service or stored item cannot expose a legacy fallback."""
        credentials.set_credential_source("keyring")
        self.connect.side_effect = SecretServiceNotAvailableException("fixture")
        with self.assertRaisesRegex(credentials.CredentialError, "Linux Secret Service"):
            credentials.get_venice_api_key()
        self.connect.side_effect = None
        self.collection.search_items.return_value = []
        with self.assertRaisesRegex(credentials.CredentialError, "No Venice API key is stored"):
            credentials.get_venice_api_key()

    def test_delete_retains_keyring_mode(self):
        """Deleting the credential cannot silently select a different credential source."""
        credentials.set_credential_source("keyring")
        credentials.delete_keyring_api_key()
        self.item.delete.assert_called_once_with()
        self.assertTrue(self.locked)
        self.assertEqual(credentials.credential_source(), "keyring")

    def test_legacy_sources_and_explicit_environment_override(self):
        """Maintain existing explicit, environment and env-file resolution for automation."""
        self.assertEqual(credentials.get_venice_api_key("explicit-fixture"), "explicit-fixture")
        self.assertEqual(credentials.get_venice_api_key(), "legacy-fixture")
        credentials.set_credential_source("keyring")
        os.environ[credentials.SOURCE_VARIABLE] = "environment"
        os.environ.pop("VENICE_API_KEY")
        (self.root / ".env").write_text('export VENICE_API_KEY="file-fixture"\n')
        self.assertEqual(credentials.get_venice_api_key(), "file-fixture")
        self.connect.assert_not_called()

    def test_http_session_re_resolves_key_for_each_request(self):
        """The requests auth adapter puts the key on each request rather than the session."""
        credentials.set_credential_source("keyring")
        with requests.Session() as session:
            session.auth = credentials.VeniceRequestAuth("old-fixture")
            request = requests.Request("GET", "https://api.venice.ai/api/v1/models")
            prepared = session.prepare_request(request)
            self.assertEqual(prepared.headers["Authorization"], "Bearer keyring-fixture")
            self.assertNotIn("Authorization", session.headers)
            credentials.lock_keyring()
            self.collection.unlock.side_effect = None
            self.collection.unlock.return_value = True
            with self.assertRaises(credentials.CredentialError):
                session.prepare_request(request)

    def test_migration_command_does_not_print_credential(self):
        """Migrate an old key through the CLI without exposing it in command output."""
        path = Path(__file__).resolve().parent.parent / "venice-ai-keyring.py"
        spec = importlib.util.spec_from_file_location("keyring_cli", path)
        command = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(command)
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(command.main(["store", "--from-environment"]), 0)
        self.assertNotIn("legacy-fixture", output.getvalue() + errors.getvalue())
        self.assertEqual(self.collection.create_item.call_args.args[2], b"legacy-fixture")

    def test_image_to_text_desktop_prompts_only_for_a_requested_operation(self):
        """The GUI keeps the key field empty while an explicit refresh resolves the key."""
        from modules.image_to_text_gui import ImageToTextWindow

        credentials.set_credential_source("keyring")
        window = ImageToTextWindow()
        self.addCleanup(window.close)
        self.app.processEvents()
        self.assertTrue(window.key_edit.isReadOnly())
        self.assertEqual(window.key_edit.text(), "")
        self.assertTrue(window.refresh_button.isEnabled())
        self.connect.assert_not_called()
        response = requests.Response()
        response.status_code = 200
        response._content = b'{"data": []}'
        with patch.object(image_to_text.requests, "get", return_value=response) as get:
            window.refresh_button.click()
            for _ in range(200):
                if window.worker is None:
                    break
                QTest.qWait(10)
            self.assertIsNone(window.worker)
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer keyring-fixture")
        self.collection.unlock.assert_called_once()
        self.assertEqual(window.key_edit.text(), "")

    def test_desktop_manager_stores_and_clears_the_input(self):
        """The manager saves on a worker thread and displays the selected source and lock state."""
        from modules.keyring_gui import KeyringWindow

        window = KeyringWindow()
        self.addCleanup(window.close)
        for _ in range(200):
            if window.worker is None and window.source.text():
                break
            QTest.qWait(10)
        self.assertEqual(window.source.text(), "Environment or local file")
        self.collection.unlock.assert_not_called()
        window.key_edit.setText("desktop-fixture")
        window.store_button.click()
        for _ in range(200):
            if window.worker is None:
                break
            QTest.qWait(10)
        self.app.processEvents()
        self.assertIsNone(window.worker)
        self.assertEqual(window.source.text(), "GNOME Keyring")
        self.assertEqual(window.lock_state.text(), "Locked")
        self.assertEqual(window.key_edit.text(), "")
        self.assertEqual(self.collection.create_item.call_args.args[2], b"desktop-fixture")


if __name__ == "__main__":
    unittest.main()
