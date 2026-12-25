"""Password-protected Venice credentials in Windows Credential Manager.

The persistent credential is an authenticated ciphertext. Unlocking verifies
the passphrase and writes a derived key to a session-only Windows credential.
All Venice processes read that session credential at request time.
"""

import base64
import binascii
from contextlib import contextmanager
import hashlib
import hmac
import os

from modules.venice_credentials import CredentialError, COLLECTION_LABEL

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
except ImportError as exc:
    raise CredentialError("Install cryptography from requirements.txt to use the Windows keyring.") from exc


RECORD_TARGET = "VeniceAITools/ApiKey/Encrypted/v1"
SESSION_TARGET = "VeniceAITools/ApiKey/UnlockedSession/v1"
PROMPT_TARGET = "VeniceAITools/ApiKey/Unlock"
MUTEX_NAME = r"Local\VeniceAITools.ApiKey.v1"
RECORD_VERSION = b"VENICE-WIN-V1\0"
SALT_SIZE = 16
NONCE_SIZE = 12
KEY_SIZE = 32
TAG_SIZE = 16
SCRYPT_N = 2 ** 17
MIN_PASSPHRASE_LENGTH = 12
MAX_CREDENTIAL_BLOB = 5 * 512
ERROR_NOT_FOUND = 1168
ERROR_CANCELLED = 1223


class WindowsCredentialManager:
    """Use the Windows generic credential API and a native non-persisting password prompt."""

    def __init__(self):
        try:
            import pywintypes
            import win32cred
            import win32event
        except ImportError as exc:
            raise CredentialError("Install pywin32 from requirements.txt to use the Windows keyring.") from exc
        self.cred = win32cred
        self.event = win32event
        self.error = pywintypes.error

    @contextmanager
    def transaction(self):
        """Serialize credential changes among applications in the Windows login session."""
        handle = None
        acquired = False
        try:
            handle = self.event.CreateMutex(None, False, MUTEX_NAME)
            result = self.event.WaitForSingleObject(handle, 30_000)
            # A mutex abandoned by a stopped process is also acquired by this caller.
            if result not in (0, 0x80):
                raise CredentialError("The Windows keyring is busy. Retry the credential operation.")
            acquired = True
            yield
        except self.error:
            raise CredentialError("Cannot synchronize Windows Credential Manager access.") from None
        finally:
            if handle is not None:
                try:
                    if acquired:
                        self.event.ReleaseMutex(handle)
                finally:
                    handle.Close()

    def read(self, target, *, session=False):
        """Read a private generic credential and check its required persistence scope."""
        try:
            entry = self.cred.CredRead(target, self.cred.CRED_TYPE_GENERIC, 0)
        except self.error as exc:
            if exc.winerror == ERROR_NOT_FOUND:
                return None
            raise CredentialError("Cannot read Windows Credential Manager in this login session.") from None
        if entry is None:
            return None
        persistence = self.cred.CRED_PERSIST_SESSION if session else self.cred.CRED_PERSIST_LOCAL_MACHINE
        if entry["Persist"] != persistence:
            raise CredentialError("The Windows credential has an unexpected persistence scope. Lock the keyring and retry.")
        try:
            return base64.b64decode(entry["CredentialBlob"].decode("utf-16-le"), validate=True)
        except (UnicodeError, binascii.Error, TypeError, AttributeError, KeyError):
            raise CredentialError("The Windows credential record is invalid.") from None

    def write(self, target, data, *, session=False):
        """Write encoded binary data with session-only or local-machine persistence."""
        encoded = base64.b64encode(data).decode("ascii")
        if len(encoded) * 2 > MAX_CREDENTIAL_BLOB:
            raise CredentialError("The Venice API key is too large for Windows Credential Manager.")
        persistence = self.cred.CRED_PERSIST_SESSION if session else self.cred.CRED_PERSIST_LOCAL_MACHINE
        try:
            self.cred.CredWrite({"Type": self.cred.CRED_TYPE_GENERIC, "TargetName": target,
                                 "UserName": "Venice AI Tools", "CredentialBlob": encoded,
                                 "Persist": persistence}, 0)
        except self.error:
            raise CredentialError("Cannot save the Windows credential with the required persistence scope.") from None

    def delete(self, target):
        """Remove a specific credential, accepting an already absent entry."""
        try:
            self.cred.CredDelete(target, self.cred.CRED_TYPE_GENERIC, 0)
        except self.error as exc:
            if exc.winerror != ERROR_NOT_FOUND:
                raise CredentialError("Cannot remove the Windows credential. Retry the keyring operation.") from None

    def prompt(self, message):
        """Request the Venice passphrase through Windows CredUI without saving it."""
        flags = (self.cred.CREDUI_FLAGS_GENERIC_CREDENTIALS | self.cred.CREDUI_FLAGS_ALWAYS_SHOW_UI |
                 self.cred.CREDUI_FLAGS_DO_NOT_PERSIST | self.cred.CREDUI_FLAGS_KEEP_USERNAME |
                 self.cred.CREDUI_FLAGS_EXCLUDE_CERTIFICATES)
        try:
            _, password, _ = self.cred.CredUIPromptForCredentials(
                TargetName=PROMPT_TARGET, UserName=COLLECTION_LABEL, Save=False, Flags=flags,
                UiInfo={"CaptionText": "Venice AI API Keyring", "MessageText": message})
        except self.error as exc:
            if exc.winerror == ERROR_CANCELLED:
                raise CredentialError("Venice keyring unlock or setup was canceled.") from None
            raise CredentialError("Cannot display the Windows keyring password prompt. Use an interactive desktop session.") from None
        return password


def _record_parts(record):
    offset = len(RECORD_VERSION)
    if not isinstance(record, bytes) or not record.startswith(RECORD_VERSION) or len(record) <= offset + SALT_SIZE + NONCE_SIZE + TAG_SIZE:
        raise CredentialError("The encrypted Windows keyring record is invalid.")
    return (record[offset:offset + SALT_SIZE], record[offset + SALT_SIZE:offset + SALT_SIZE + NONCE_SIZE],
            record[offset + SALT_SIZE + NONCE_SIZE:])


def _derive(password, salt):
    return Scrypt(salt=salt, length=KEY_SIZE, n=SCRYPT_N, r=8, p=1).derive(password.encode("utf-8"))


def _encrypt(api_key, key, salt):
    nonce = os.urandom(NONCE_SIZE)
    header = RECORD_VERSION + salt
    ciphertext = AESGCM(key).encrypt(nonce, api_key.encode("utf-8"), header)
    return header + nonce + ciphertext


def _decrypt(record, key):
    salt, nonce, ciphertext = _record_parts(record)
    try:
        api_key = AESGCM(key).decrypt(nonce, ciphertext, RECORD_VERSION + salt).decode("utf-8")
    except (InvalidTag, UnicodeError, ValueError):
        raise CredentialError("The Venice keyring password is incorrect or its encrypted credential is invalid.") from None
    if not api_key.strip():
        raise CredentialError("The encrypted Venice API key is empty.")
    return api_key


class WindowsKeyring:
    """Manage a password-encrypted API key with session-scoped Windows unlocking."""

    def __init__(self, manager=None):
        self.manager = manager if manager is not None else WindowsCredentialManager()

    def _record(self):
        record = self.manager.read(RECORD_TARGET)
        if record is None:
            raise CredentialError("No Venice API key is stored. Run venice-ai-keyring store to add it.")
        _record_parts(record)
        return record

    def _session_key(self, record):
        token = self.manager.read(SESSION_TARGET, session=True)
        if token is None or len(token) != hashlib.sha256().digest_size + KEY_SIZE:
            return None
        fingerprint = hashlib.sha256(record).digest()
        if not hmac.compare_digest(token[:-KEY_SIZE], fingerprint):
            return None
        return token[-KEY_SIZE:]

    def _require_session_key(self, record):
        key = self._session_key(record)
        if key is None:
            raise CredentialError("The Venice keyring is locked. Unlock it and retry.")
        return key

    def is_locked(self):
        """Return whether the current Windows session has a matching unlock credential."""
        with self.manager.transaction():
            return self._session_key(self._record()) is None

    def unlock(self):
        """Authenticate the passphrase and enable access for this Windows login session."""
        with self.manager.transaction():
            record = self._record()
            key = self._session_key(record)
            if key is not None:
                _decrypt(record, key)
                return
        password = self.manager.prompt("Enter the separate Venice keyring passphrase you chose when storing the API key.")
        salt, _, _ = _record_parts(record)
        key = _derive(password, salt)
        _decrypt(record, key)
        with self.manager.transaction():
            if not hmac.compare_digest(record, self._record()):
                raise CredentialError("The stored Venice credential changed during unlock. Retry the operation.")
            token = hashlib.sha256(record).digest() + key
            self.manager.write(SESSION_TARGET, token, session=True)
            try:
                stored = self.manager.read(SESSION_TARGET, session=True)
                if stored is None or not hmac.compare_digest(stored, token):
                    raise CredentialError("Windows did not retain the required session-only unlock credential.")
            except CredentialError:
                self.manager.delete(SESSION_TARGET)
                raise

    def read(self, *, unlock=True):
        """Decrypt the API key only with a current session unlock credential."""
        with self.manager.transaction():
            record = self._record()
            key = self._session_key(record)
            if key is not None:
                return _decrypt(record, key)
        if unlock:
            self.unlock()
        with self.manager.transaction():
            record = self._record()
            return _decrypt(record, self._require_session_key(record))

    def _new_passphrase(self):
        password = self.manager.prompt(f"Choose a separate Venice keyring passphrase (at least {MIN_PASSPHRASE_LENGTH} characters).")
        if len(password) < MIN_PASSPHRASE_LENGTH or not password.strip():
            raise CredentialError(f"Choose a Venice keyring passphrase of at least {MIN_PASSPHRASE_LENGTH} characters.")
        confirmation = self.manager.prompt("Confirm your new Venice keyring passphrase.")
        if password != confirmation:
            raise CredentialError("The new Venice keyring passphrases do not match.")
        return password

    def store(self, api_key):
        """Save an encrypted API key and leave the Windows credential locked."""
        with self.manager.transaction():
            existing = self.manager.read(RECORD_TARGET)
        if existing is None:
            salt = os.urandom(SALT_SIZE)
            key = _derive(self._new_passphrase(), salt)
            with self.manager.transaction():
                if self.manager.read(RECORD_TARGET) is not None:
                    raise CredentialError("The Venice credential was created by another process. Retry the operation.")
                self._store_locked(api_key, key, salt)
        else:
            self.unlock()
            with self.manager.transaction():
                record = self._record()
                key = self._require_session_key(record)
                _decrypt(record, key)
                salt, _, _ = _record_parts(record)
                self._store_locked(api_key, key, salt)

    def _store_locked(self, api_key, key, salt):
        record = _encrypt(api_key, key, salt)
        self.manager.delete(SESSION_TARGET)
        self.manager.write(RECORD_TARGET, record)

    def lock(self):
        """Discard the session unlock credential without deleting the encrypted API key."""
        with self.manager.transaction():
            self.manager.delete(SESSION_TARGET)

    def delete(self):
        """Authenticate access, discard the unlock credential and delete the encrypted API key."""
        self.unlock()
        with self.manager.transaction():
            record = self._record()
            _decrypt(record, self._require_session_key(record))
            self.manager.delete(SESSION_TARGET)
            self.manager.delete(RECORD_TARGET)


def read(*, unlock=True):
    """Resolve the Windows API credential."""
    return WindowsKeyring().read(unlock=unlock)


def store(api_key):
    """Store or replace the Windows API credential and lock it."""
    WindowsKeyring().store(api_key)


def lock():
    """Lock the Windows Venice credential for the current login session."""
    WindowsKeyring().lock()


def unlock():
    """Unlock the Windows Venice credential using its separate passphrase."""
    WindowsKeyring().unlock()


def delete():
    """Delete the Windows Venice credential and its session unlock key."""
    WindowsKeyring().delete()


def is_locked():
    """Return whether the Windows credential is locked."""
    return WindowsKeyring().is_locked()
