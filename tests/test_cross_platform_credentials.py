"""Credential backend tests using disposable Windows and macOS provider fixtures."""

from collections import deque
from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import requests

from modules import venice_credentials as credentials
from modules import venice_credentials_macos as macos
from modules import venice_credentials_windows as windows


PASSWORD = "venice fixture passphrase"
API_KEY = "venice-fixture-api-key"


class MemoryCredentialManager:
    """Model two Windows persistence scopes without touching the real credential manager."""

    def __init__(self, answers=()):
        self.records = {}
        self.answers = deque(answers)
        self.prompts = []

    @contextmanager
    def transaction(self):
        """Represent one serialized provider transaction."""
        yield

    def read(self, target, *, session=False):
        """Return a fixture entry only within its expected persistence scope."""
        entry = self.records.get(target)
        if entry is None:
            return None
        stored_session, data = entry
        if stored_session != session:
            raise credentials.CredentialError("Unexpected persistence scope.")
        return data

    def write(self, target, data, *, session=False):
        """Save an encrypted record or an ephemeral unlock credential."""
        self.records[target] = (session, data)

    def delete(self, target):
        """Remove a fixture entry."""
        self.records.pop(target, None)

    def prompt(self, message):
        """Return the next fixture passphrase, or simulate a canceled prompt."""
        self.prompts.append(message)
        if not self.answers or self.answers[0] is None:
            raise credentials.CredentialError("Venice keyring unlock was canceled.")
        return self.answers.popleft()


class WindowsVaultTests(unittest.TestCase):
    """Exercise the actual scrypt and authenticated encryption implementation."""

    def setUp(self):
        """Create a fresh password-protected fixture record."""
        self.manager = MemoryCredentialManager([PASSWORD, PASSWORD])
        self.vault = windows.WindowsKeyring(self.manager)
        self.vault.store(API_KEY)

    def test_persistent_record_is_encrypted_and_session_unlock_is_shared(self):
        """Two application instances share only a session-scoped unlock key."""
        persistent, record = self.manager.records[windows.RECORD_TARGET]
        self.assertFalse(persistent)
        self.assertNotIn(API_KEY.encode(), record)
        self.assertNotIn(PASSWORD.encode(), record)
        self.assertTrue(self.vault.is_locked())
        self.assertNotIn(windows.SESSION_TARGET, self.manager.records)
        self.manager.answers.append(PASSWORD)
        self.assertEqual(self.vault.read(), API_KEY)
        session, token = self.manager.records[windows.SESSION_TARGET]
        self.assertTrue(session)
        self.assertNotIn(API_KEY.encode(), token)
        self.assertNotIn(PASSWORD.encode(), token)
        other = windows.WindowsKeyring(self.manager)
        self.assertEqual(other.read(unlock=False), API_KEY)
        self.assertEqual(len(self.manager.prompts), 3)
        other.lock()
        with self.assertRaisesRegex(credentials.CredentialError, "locked"):
            self.vault.read(unlock=False)
        self.assertEqual(len(self.manager.prompts), 3)

    def test_wrong_or_canceled_unlock_creates_no_session_credential(self):
        """A failed or canceled passphrase cannot create any decrypting session key."""
        self.manager.answers.append("incorrect fixture passphrase")
        with self.assertRaisesRegex(credentials.CredentialError, "incorrect"):
            self.vault.unlock()
        self.assertNotIn(windows.SESSION_TARGET, self.manager.records)
        with self.assertRaisesRegex(credentials.CredentialError, "canceled"):
            self.vault.read()
        self.assertTrue(self.vault.is_locked())

    def test_replacement_and_deletion_require_authentication_and_relock(self):
        """Replacing the credential invalidates older unlock tokens; deletion needs unlock."""
        self.manager.answers.append(PASSWORD)
        self.vault.unlock()
        previous_token = self.manager.records[windows.SESSION_TARGET]
        self.vault.store("replacement-fixture-key")
        self.assertTrue(self.vault.is_locked())
        self.manager.records[windows.SESSION_TARGET] = previous_token
        self.assertTrue(self.vault.is_locked())
        self.manager.answers.append(PASSWORD)
        self.assertEqual(self.vault.read(), "replacement-fixture-key")
        self.vault.lock()
        with self.assertRaisesRegex(credentials.CredentialError, "canceled"):
            self.vault.delete()
        self.assertIn(windows.RECORD_TARGET, self.manager.records)
        self.manager.answers.append(PASSWORD)
        self.vault.delete()
        self.assertFalse(self.manager.records)

    def test_tampered_ciphertext_is_rejected_even_with_correct_password(self):
        """A modified encrypted record cannot authenticate or produce a key."""
        _, record = self.manager.records[windows.RECORD_TARGET]
        self.manager.records[windows.RECORD_TARGET] = (False, record[:-1] + bytes([record[-1] ^ 1]))
        self.manager.answers.append(PASSWORD)
        with self.assertRaisesRegex(credentials.CredentialError, "invalid"):
            self.vault.read()
        self.assertNotIn(windows.SESSION_TARGET, self.manager.records)

    def test_unlock_rejects_a_session_key_with_incorrect_persistence(self):
        """A provider that writes the unlock credential durably must fail and remove the token."""
        self.manager.answers.append(PASSWORD)
        original_write = self.manager.write

        def wrong_persistence(target, data, *, session=False):
            original_write(target, data, session=False)

        with patch.object(self.manager, "write", side_effect=wrong_persistence):
            with self.assertRaisesRegex(credentials.CredentialError, "persistence"):
                self.vault.unlock()
        self.assertNotIn(windows.SESSION_TARGET, self.manager.records)

    def test_setup_rejects_short_and_unconfirmed_passwords(self):
        """Require a usable separate passphrase and confirmation before the first write."""
        for answers, message in ((["short"], "at least"), ([PASSWORD, "different password"], "do not match")):
            with self.subTest(message=message):
                manager = MemoryCredentialManager(answers)
                with self.assertRaisesRegex(credentials.CredentialError, message):
                    windows.WindowsKeyring(manager).store(API_KEY)
                self.assertFalse(manager.records)


class WindowsNativeAdapterTests(unittest.TestCase):
    """Verify native Windows adapter calls and persistence without real user credentials."""

    def test_native_calls_and_prompt_flags(self):
        """Use only generic credentials and a Windows password prompt that never saves the passphrase."""
        cred = Mock(CRED_TYPE_GENERIC=1, CRED_PERSIST_SESSION=1, CRED_PERSIST_LOCAL_MACHINE=2,
                    CREDUI_FLAGS_GENERIC_CREDENTIALS=0x40000, CREDUI_FLAGS_ALWAYS_SHOW_UI=0x80,
                    CREDUI_FLAGS_DO_NOT_PERSIST=2, CREDUI_FLAGS_KEEP_USERNAME=0x100000,
                    CREDUI_FLAGS_EXCLUDE_CERTIFICATES=8)
        event = Mock()
        event.WaitForSingleObject.return_value = 0
        with patch.dict(sys.modules, {"win32cred": cred, "win32event": event,
                                      "pywintypes": SimpleNamespace(error=OSError)}):
            manager = windows.WindowsCredentialManager()
            with manager.transaction():
                manager.write("fixture-record", b"fixture ciphertext")
            entry = cred.CredWrite.call_args.args[0]
            self.assertEqual(entry["Persist"], 2)
            cred.CredRead.return_value = {"Persist": 2, "CredentialBlob": entry["CredentialBlob"].encode("utf-16-le")}
            self.assertEqual(manager.read("fixture-record"), b"fixture ciphertext")
            manager.write("fixture-session", b"fixture-derived-key", session=True)
            self.assertEqual(cred.CredWrite.call_args.args[0]["Persist"], 1)
            cred.CredUIPromptForCredentials.return_value = ("Venice", PASSWORD, False)
            self.assertEqual(manager.prompt("Fixture unlock prompt"), PASSWORD)
            parameters = cred.CredUIPromptForCredentials.call_args.kwargs
            self.assertFalse(parameters["Save"])
            self.assertTrue(parameters["Flags"] & cred.CREDUI_FLAGS_DO_NOT_PERSIST)
            self.assertTrue(parameters["Flags"] & cred.CREDUI_FLAGS_ALWAYS_SHOW_UI)
            event.ReleaseMutex.assert_called_once()
            event.CreateMutex.return_value.Close.assert_called_once()


class FakeMacSecurity:
    """Implement the Security.framework call shapes with in-memory keychain fixtures."""

    def __init__(self):
        self.locked = True
        self.allowed = True
        self.empty_password = False
        self.canceled = False
        self.secret = None
        self.buffer = None
        self.security = Mock()
        self.core = Mock()
        bindings = {
            "SecKeychainOpen": self._open, "SecKeychainCreate": self._create,
            "SecKeychainGetStatus": self._status, "SecKeychainLock": self._lock,
            "SecKeychainUnlock": self._unlock, "SecKeychainGetUserInteractionAllowed": self._get_interaction,
            "SecKeychainSetUserInteractionAllowed": self._set_interaction,
            "SecKeychainFindGenericPassword": self._find,
            "SecKeychainAddGenericPassword": self._add, "SecKeychainItemModifyAttributesAndData": self._replace,
            "SecKeychainItemDelete": self._delete,
        }
        for name, operation in bindings.items():
            getattr(self.security, name).side_effect = operation
        self.security.SecKeychainItemFreeContent.return_value = 0

    @staticmethod
    def _out(argument, value, ctype):
        ctypes.cast(argument, ctypes.POINTER(ctype))[0] = value

    def _open(self, _path, reference):
        self._out(reference, 100, ctypes.c_void_p)
        return 0

    def _create(self, path, _length, _password, _prompt, _access, reference):
        Path(os.fsdecode(path)).touch()
        self.locked = False
        return self._open(path, reference)

    def _status(self, _reference, status):
        self._out(status, 0 if self.locked else macos.UNLOCK_STATE, ctypes.c_uint32)
        return 0

    def _get_interaction(self, status):
        self._out(status, int(self.allowed), ctypes.c_ubyte)
        return 0

    def _set_interaction(self, allowed):
        self.allowed = bool(allowed)
        return 0

    def _lock(self, _reference):
        self.locked = True
        return 0

    def _unlock(self, _reference, _length, _password, use_password):
        if use_password and not self.empty_password:
            return macos.ERR_AUTH_FAILED
        if not use_password and self.canceled:
            return macos.ERR_USER_CANCELED
        self.locked = False
        return 0

    def _find(self, _reference, _service_length, _service, _account_length, _account, size, data, item):
        if self.locked:
            return macos.ERR_INTERACTION_NOT_ALLOWED
        if self.secret is None:
            return macos.ERR_ITEM_NOT_FOUND
        if size is not None and data is not None:
            self.buffer = ctypes.create_string_buffer(self.secret)
            self._out(size, len(self.secret), ctypes.c_uint32)
            self._out(data, ctypes.addressof(self.buffer), ctypes.c_void_p)
        if item is not None:
            self._out(item, 200, ctypes.c_void_p)
        return 0

    def _add(self, _reference, _service_length, _service, _account_length, _account, size, data, _item):
        self.secret = ctypes.string_at(data, size)
        return 0

    def _replace(self, _item, _attributes, size, data):
        self.secret = ctypes.string_at(data, size)
        return 0

    def _delete(self, _item):
        self.secret = None
        return 0


class MacKeychainTests(unittest.TestCase):
    """Verify isolated Keychain operations, prompt policy and reference cleanup."""

    def setUp(self):
        """Create a fake keychain in a temporary directory."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / macos.KEYCHAIN_FILENAME
        self.native = FakeMacSecurity()
        with patch.object(macos.ctypes, "CDLL", side_effect=[self.native.security, self.native.core]):
            self.vault = macos.MacOSKeychain(self.path)

    def test_store_uses_dedicated_keychain_and_verified_password(self):
        """Create the named keychain, verify its password and save an item before locking."""
        self.vault.store(API_KEY)
        create_args = self.native.security.SecKeychainCreate.call_args.args
        self.assertEqual(create_args[0], os.fsencode(self.path))
        self.assertTrue(create_args[3])
        self.assertEqual(self.native.secret, API_KEY.encode())
        self.assertTrue(self.vault.is_locked())
        self.assertTrue(self.native.allowed)
        self.native.core.CFRelease.assert_called()

    def test_empty_password_keychain_is_refused(self):
        """Refuse to store a secret if an empty password can unlock the keychain."""
        self.native.empty_password = True
        with self.assertRaisesRegex(credentials.CredentialError, "non-empty password"):
            self.vault.store(API_KEY)
        self.native.security.SecKeychainAddGenericPassword.assert_not_called()
        self.assertTrue(self.native.locked)

    def test_unlock_read_lock_and_cancellation(self):
        """Use native authentication on explicit reads and forbid prompts for background access."""
        self.vault.store(API_KEY)
        previous_unlock_calls = self.native.security.SecKeychainUnlock.call_count
        with self.assertRaisesRegex(credentials.CredentialError, "locked"):
            self.vault.read(unlock=False)
        self.assertEqual(self.native.security.SecKeychainUnlock.call_count, previous_unlock_calls)
        self.native.canceled = True
        with self.assertRaisesRegex(credentials.CredentialError, "canceled"):
            self.vault.read()
        self.native.canceled = False
        self.assertEqual(self.vault.read(), API_KEY)
        self.assertEqual(self.native.buffer.raw, b"\0" * len(self.native.buffer.raw))
        self.native.security.SecKeychainItemFreeContent.assert_called_once()
        self.assertEqual(self.vault.read(unlock=False), API_KEY)
        self.vault.lock()
        self.assertTrue(self.vault.is_locked())

    def test_replacement_and_deletion_operate_on_single_entry(self):
        """Update the existing keychain item, retain its access control and authenticate deletion."""
        self.vault.store(API_KEY)
        self.vault.store("replacement-fixture-key")
        self.native.security.SecKeychainAddGenericPassword.assert_called_once()
        self.native.security.SecKeychainItemModifyAttributesAndData.assert_called_once()
        self.assertEqual(self.vault.read(), "replacement-fixture-key")
        self.vault.lock()
        self.native.canceled = True
        with self.assertRaises(credentials.CredentialError):
            self.vault.delete()
        self.native.canceled = False
        self.vault.delete()
        self.assertIsNone(self.native.secret)
        self.assertTrue(self.vault.is_locked())


class CrossPlatformResolverTests(unittest.TestCase):
    """Exercise common application dispatch and source selection on each platform."""

    def test_native_backend_dispatch_and_fail_closed(self):
        """A native unlock error prevents a Venice request despite an explicit legacy credential."""
        for platform, backend, provider in (("darwin", macos, "macOS Keychain"),
                                            ("win32", windows, "Windows Credential Manager")):
            with self.subTest(platform=platform), patch.object(credentials.sys, "platform", platform), \
                    patch.dict(os.environ, {credentials.SOURCE_VARIABLE: "keyring", "VENICE_API_KEY": "old-fixture"}), \
                    patch.object(backend, "read", side_effect=credentials.CredentialError("Unlock canceled.")) as read:
                self.assertEqual(credentials.keyring_provider_name(), provider)
                with self.assertRaisesRegex(credentials.CredentialError, "canceled"):
                    requests.Request("GET", "https://api.venice.ai/api/v1/models",
                                     auth=credentials.VeniceRequestAuth("old-fixture")).prepare()
                read.assert_called_once_with(unlock=True)
                os.environ[credentials.SOURCE_VARIABLE] = "environment"
                self.assertEqual(credentials.get_venice_api_key(), "old-fixture")

    def test_migration_selects_native_mode_and_delete_preserves_it(self):
        """The shared desktop and CLI migration workflow delegates to each provider."""
        for platform, backend in (("darwin", macos), ("win32", windows)):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory() as directory, \
                    patch.object(credentials.sys, "platform", platform), \
                    patch.dict(os.environ, {"XDG_CONFIG_HOME": directory, "VENICE_API_KEY": API_KEY}), \
                    patch.object(backend, "store") as store, patch.object(backend, "delete") as delete:
                os.environ.pop(credentials.SOURCE_VARIABLE, None)
                credentials.migrate_environment_api_key()
                store.assert_called_once_with(API_KEY)
                self.assertEqual(credentials.credential_source(), "keyring")
                self.assertEqual(credentials.credential_source_path().read_text(), "keyring\n")
                credentials.delete_keyring_api_key()
                delete.assert_called_once_with()
                self.assertEqual(credentials.credential_source(), "keyring")

    def test_native_provider_unavailable_is_actionable(self):
        """Missing native libraries fail closed with an actionable credential error."""
        with patch.object(macos.ctypes, "CDLL", side_effect=OSError("fixture unavailable")):
            with self.assertRaisesRegex(credentials.CredentialError, "macOS Keychain APIs"):
                macos.MacOSKeychain()
        with patch.dict(sys.modules, {"win32cred": None}):
            with self.assertRaisesRegex(credentials.CredentialError, "Install pywin32"):
                windows.WindowsCredentialManager()

    def test_desktop_credential_field_labels_match_platform(self):
        """Desktop applications show the secure provider without reading the stored secret."""
        from PySide6.QtWidgets import QApplication
        from modules.qt_credentials import api_key_field

        app = QApplication.instance() or QApplication([])
        for platform, provider in (("darwin", "macOS Keychain"), ("win32", "Windows Credential Manager")):
            with self.subTest(platform=platform), patch.object(credentials.sys, "platform", platform), \
                    patch.dict(os.environ, {credentials.SOURCE_VARIABLE: "keyring"}):
                loader = Mock()
                field = api_key_field(loader)
                self.assertTrue(field.isReadOnly())
                self.assertEqual(field.text(), "")
                self.assertIn(provider, field.placeholderText())
                loader.assert_not_called()
                field.deleteLater()
        app.processEvents()

    def test_source_preference_migrates_and_uses_platform_directory(self):
        """Preserve a prior keyring selection while saving future settings in the platform directory."""
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            legacy = home / ".config" / "venice-ai-tools" / "credential-source"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("keyring\n")
            for platform, expected in (("darwin", home / "Library" / "Application Support"),
                                       ("win32", home / "local-appdata")):
                with self.subTest(platform=platform), patch.object(credentials.sys, "platform", platform), \
                        patch.object(credentials.Path, "home", return_value=home), \
                        patch.dict(os.environ, {"LOCALAPPDATA": str(home / "local-appdata")}):
                    os.environ.pop("XDG_CONFIG_HOME", None)
                    os.environ.pop(credentials.SOURCE_VARIABLE, None)
                    self.assertEqual(credentials.credential_source(), "keyring")
                    credentials.set_credential_source("environment")
                    path = expected / "venice-ai-tools" / "credential-source"
                    self.assertEqual(path.read_text(), "environment\n")
                    self.assertEqual(credentials.credential_source(), "environment")


@unittest.skipUnless(os.environ.get("VENICE_NATIVE_KEYRING_TESTS") == "1" and sys.platform == "win32",
                     "Requires the opt-in Windows native credential test session.")
class WindowsNativeSmokeTests(unittest.TestCase):
    """Use isolated native Windows credential records, never production targets."""

    def test_native_session_persistence_and_encrypted_record(self):
        """Verify storage, retrieval and lock behavior in the native Windows provider."""
        manager = windows.WindowsCredentialManager()
        suffix = uuid4().hex
        with patch.object(windows, "RECORD_TARGET", f"VeniceAITools/TestRecord/{suffix}"), \
                patch.object(windows, "SESSION_TARGET", f"VeniceAITools/TestSession/{suffix}"), \
                patch.object(windows, "MUTEX_NAME", rf"Local\VeniceAITools.CredentialTest.{suffix}"), \
                patch.object(manager, "prompt", return_value=PASSWORD):
            try:
                vault = windows.WindowsKeyring(manager)
                vault.store(API_KEY)
                self.assertTrue(vault.is_locked())
                self.assertNotIn(API_KEY.encode(), manager.read(windows.RECORD_TARGET))
                with patch.object(manager, "prompt", return_value="incorrect test passphrase"):
                    with self.assertRaisesRegex(credentials.CredentialError, "incorrect"):
                        vault.unlock()
                self.assertTrue(vault.is_locked())
                vault.unlock()
                self.assertEqual(windows.WindowsKeyring().read(unlock=False), API_KEY)
                vault.lock()
                with self.assertRaisesRegex(credentials.CredentialError, "locked"):
                    vault.read(unlock=False)
            finally:
                manager.delete(windows.SESSION_TARGET)
                manager.delete(windows.RECORD_TARGET)


@unittest.skipUnless(os.environ.get("VENICE_NATIVE_KEYRING_TESTS") == "1" and sys.platform == "darwin",
                     "Requires the opt-in macOS native keychain test session.")
class MacNativeSmokeTests(unittest.TestCase):
    """Exercise the native Security.framework API using a disposable test keychain."""

    def test_native_keychain_item_and_lock_state(self):
        """Verify actual keychain bindings and unlock behavior without showing system prompts."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Venice-fixture.keychain-db"
            vault = macos.MacOSKeychain(path)
            reference = ctypes.c_void_p()
            password = ctypes.create_string_buffer(PASSWORD.encode())
            try:
                with vault._interaction(False):
                    status = vault.security.SecKeychainCreate(os.fsencode(path), len(PASSWORD.encode()), password,
                                                              False, None, ctypes.byref(reference))
                self.assertEqual(status, 0)
                self.assertTrue(reference.value)

                def unlock_fixture(handle):
                    if vault._is_locked(handle):
                        status = vault.security.SecKeychainUnlock(handle, len(PASSWORD.encode()), password, True)
                        macos._check(status, "unlock the fixture")

                native_interaction = vault._interaction
                with patch.object(vault, "_unlock", side_effect=unlock_fixture), \
                        patch.object(vault, "_interaction", side_effect=lambda _allowed: native_interaction(False)):
                    vault.store(API_KEY)
                    self.assertTrue(vault.is_locked())
                    with self.assertRaisesRegex(credentials.CredentialError, "locked"):
                        vault.read(unlock=False)
                    incorrect = b"incorrect test password"
                    with native_interaction(False):
                        status = vault.security.SecKeychainUnlock(reference, len(incorrect), incorrect, True)
                    self.assertNotEqual(status, 0)
                    self.assertTrue(vault.is_locked())
                    vault.unlock()
                    self.assertEqual(macos.MacOSKeychain(path).read(unlock=False), API_KEY)
                    vault.lock()
                    self.assertTrue(vault.is_locked())
                    vault.delete()
            finally:
                ctypes.memset(password, 0, ctypes.sizeof(password))
                if reference.value:
                    # Remove only the fresh fixture from Apple's keychain list and disk.
                    remove = vault.security.SecKeychainDelete
                    remove.argtypes = (ctypes.c_void_p,)
                    remove.restype = ctypes.c_int32
                    remove(reference)
                    vault.core.CFRelease(reference)


if __name__ == "__main__":
    unittest.main()
