"""Manage a dedicated, independently lockable macOS Keychain through Security.framework."""

from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import threading

from modules.venice_credentials import COLLECTION_LABEL, CredentialError


SERVICE = b"org.venice-ai-tools.credentials"
ACCOUNT = b"venice-api-key"
KEYCHAIN_FILENAME = f"{COLLECTION_LABEL}.keychain-db"
ERR_USER_CANCELED = -128
ERR_AUTH_FAILED = -25293
ERR_NO_SUCH_KEYCHAIN = -25294
ERR_DUPLICATE_ITEM = -25299
ERR_ITEM_NOT_FOUND = -25300
ERR_INTERACTION_NOT_ALLOWED = -25308
ERR_INTERACTION_REQUIRED = -25315
UNLOCK_STATE = 1
_INTERACTION_LOCK = threading.RLock()


def keychain_path():
    """Return the path of the dedicated, per-user Venice keychain file."""
    return Path.home() / "Library" / "Keychains" / KEYCHAIN_FILENAME


def _check(status, operation):
    if status == 0:
        return
    if status == ERR_USER_CANCELED:
        raise CredentialError("Venice keychain setup or unlock was canceled.")
    if status == ERR_AUTH_FAILED:
        raise CredentialError("Authentication of the Venice keychain failed. Unlock it and retry.")
    if status in (ERR_INTERACTION_NOT_ALLOWED, ERR_INTERACTION_REQUIRED):
        raise CredentialError("The Venice keychain is locked or requires user interaction. Unlock it in a desktop session.")
    if status == ERR_ITEM_NOT_FOUND:
        raise CredentialError("No Venice API key is stored. Run venice-ai-keyring store to add it.")
    if status == ERR_NO_SUCH_KEYCHAIN:
        raise CredentialError("The Venice macOS keychain is missing. Run venice-ai-keyring store to set it up.")
    if status == ERR_DUPLICATE_ITEM:
        raise CredentialError("The Venice API key was saved by another process. Retry the operation.")
    raise CredentialError(f"macOS Keychain could not {operation} (OSStatus {status}).")


class MacOSKeychain:
    """Use an explicit Keychain file and a Security.framework reference for each operation."""

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else keychain_path()
        try:
            self.security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
            self.core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            self._configure()
        except (OSError, AttributeError):
            raise CredentialError("The macOS Keychain APIs required for a dedicated password-protected keychain are unavailable.") from None

    def _configure(self):
        pointer = ctypes.c_void_p
        pointer_out = ctypes.POINTER(pointer)
        length = ctypes.c_uint32
        length_out = ctypes.POINTER(length)
        boolean = ctypes.c_ubyte
        text = ctypes.c_char_p
        functions = {
            "SecKeychainOpen": (text, pointer_out),
            "SecKeychainCreate": (text, length, pointer, boolean, pointer, pointer_out),
            "SecKeychainGetStatus": (pointer, length_out),
            "SecKeychainLock": (pointer,),
            "SecKeychainUnlock": (pointer, length, pointer, boolean),
            "SecKeychainGetUserInteractionAllowed": (ctypes.POINTER(boolean),),
            "SecKeychainSetUserInteractionAllowed": (boolean,),
            "SecKeychainFindGenericPassword": (pointer, length, text, length, text, length_out, pointer_out, pointer_out),
            "SecKeychainAddGenericPassword": (pointer, length, text, length, text, length, pointer, pointer_out),
            "SecKeychainItemModifyAttributesAndData": (pointer, pointer, length, pointer),
            "SecKeychainItemDelete": (pointer,),
            "SecKeychainItemFreeContent": (pointer, pointer),
        }
        for name, arguments in functions.items():
            function = getattr(self.security, name)
            function.argtypes = arguments
            function.restype = ctypes.c_int32
        self.core.CFRelease.argtypes = (pointer,)
        self.core.CFRelease.restype = None

    @contextmanager
    def _interaction(self, allowed):
        # The Security.framework interaction preference is process-wide. Serialize
        # calls and restore it so automatic background queries cannot trigger UI.
        with _INTERACTION_LOCK:
            previous = ctypes.c_ubyte()
            _check(self.security.SecKeychainGetUserInteractionAllowed(ctypes.byref(previous)), "read interaction settings")
            _check(self.security.SecKeychainSetUserInteractionAllowed(allowed), "set interaction settings")
            try:
                yield
            finally:
                _check(self.security.SecKeychainSetUserInteractionAllowed(previous.value), "restore interaction settings")

    @contextmanager
    def _keychain(self, *, create=False):
        reference = ctypes.c_void_p()
        path = os.fsencode(self.path)
        if self.path.is_symlink():
            raise CredentialError("The dedicated Venice keychain path must be a regular keychain file.")
        try:
            if self.path.is_file():
                status = self.security.SecKeychainOpen(path, ctypes.byref(reference))
                _check(status, "open the dedicated keychain")
            elif create and not self.path.exists():
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                except OSError:
                    raise CredentialError("Cannot create the dedicated Venice keychain directory.") from None
                # Security.framework displays its own password creation dialog.
                status = self.security.SecKeychainCreate(path, 0, None, True, None, ctypes.byref(reference))
                _check(status, "create the dedicated keychain")
            else:
                raise CredentialError("The Venice macOS keychain is missing. Run venice-ai-keyring store to set it up.")
            if not reference.value:
                raise CredentialError("macOS did not return a dedicated Venice keychain reference.")
            yield reference
        finally:
            if reference.value:
                self.core.CFRelease(reference)

    def _is_locked(self, reference):
        status = ctypes.c_uint32()
        _check(self.security.SecKeychainGetStatus(reference, ctypes.byref(status)), "read the Venice keychain state")
        return not bool(status.value & UNLOCK_STATE)

    def _lock(self, reference):
        _check(self.security.SecKeychainLock(reference), "lock the Venice keychain")
        if not self._is_locked(reference):
            raise CredentialError("macOS could not lock the dedicated Venice keychain.")

    def _unlock(self, reference):
        if self._is_locked(reference):
            _check(self.security.SecKeychainUnlock(reference, 0, None, False), "unlock the Venice keychain")
            if self._is_locked(reference):
                raise CredentialError("The Venice keychain is still locked.")

    def _verify_password_protection(self, reference):
        # Verify that a collection password is actually required before storing a
        # secret. An empty-password collection can otherwise unlock silently.
        self._lock(reference)
        with self._interaction(False):
            empty_password = ctypes.create_string_buffer(1)
            status = self.security.SecKeychainUnlock(reference, 0, empty_password, True)
            if status == 0 or not self._is_locked(reference):
                self._lock(reference)
                raise CredentialError("Choose a non-empty password for the dedicated Venice keychain in Keychain Access before storing a key.")
            if status != ERR_AUTH_FAILED:
                _check(status, "verify the separate keychain password")

    @contextmanager
    def _item(self, reference):
        item = ctypes.c_void_p()
        try:
            status = self.security.SecKeychainFindGenericPassword(
                reference, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT, None, None, ctypes.byref(item))
            if status == ERR_ITEM_NOT_FOUND:
                yield None
            else:
                _check(status, "find the Venice API key")
                if not item.value:
                    raise CredentialError("macOS did not return the Venice API key entry.")
                yield item
        finally:
            if item.value:
                self.core.CFRelease(item)

    def is_locked(self):
        """Check the dedicated keychain's lock state without prompting."""
        with self._interaction(False), self._keychain() as reference:
            return self._is_locked(reference)

    def unlock(self):
        """Request the macOS Keychain password if the dedicated keychain is locked."""
        with self._interaction(True), self._keychain() as reference:
            self._unlock(reference)

    def lock(self):
        """Lock the dedicated macOS Keychain without touching the login keychain."""
        with self._interaction(False), self._keychain() as reference:
            self._lock(reference)

    def read(self, *, unlock=True):
        """Read the dedicated API key using Keychain's access control and lock state."""
        with self._interaction(unlock), self._keychain() as reference:
            if unlock:
                self._unlock(reference)
            elif self._is_locked(reference):
                raise CredentialError("The Venice keychain is locked. Unlock it and retry.")
            size = ctypes.c_uint32()
            data = ctypes.c_void_p()
            try:
                status = self.security.SecKeychainFindGenericPassword(
                    reference, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT,
                    ctypes.byref(size), ctypes.byref(data), None)
                _check(status, "read the Venice API key")
                if not size.value or not data.value:
                    raise CredentialError("The stored Venice API key is empty.")
                try:
                    key = ctypes.string_at(data, size.value).decode("utf-8").strip()
                except UnicodeError:
                    raise CredentialError("The stored Venice API key is invalid.") from None
                if not key:
                    raise CredentialError("The stored Venice API key is empty.")
                return key
            finally:
                if data.value:
                    ctypes.memset(data, 0, size.value)
                    self.security.SecKeychainItemFreeContent(None, data)

    def store(self, api_key):
        """Create or update the dedicated macOS credential and lock it after saving."""
        with self._interaction(True), self._keychain(create=True) as reference:
            self._verify_password_protection(reference)
            self._unlock(reference)
            encoded = api_key.encode("utf-8")
            data = ctypes.create_string_buffer(encoded)
            try:
                with self._item(reference) as item:
                    if item is None:
                        _check(self.security.SecKeychainAddGenericPassword(
                            reference, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT, len(encoded), data, None),
                            "store the Venice API key")
                    else:
                        _check(self.security.SecKeychainItemModifyAttributesAndData(item, None, len(encoded), data),
                               "replace the Venice API key")
            finally:
                ctypes.memset(data, 0, ctypes.sizeof(data))
                self._lock(reference)

    def delete(self):
        """Remove the Venice entry after unlocking and relock the dedicated keychain."""
        with self._interaction(True), self._keychain() as reference:
            self._unlock(reference)
            try:
                with self._item(reference) as item:
                    if item is None:
                        _check(ERR_ITEM_NOT_FOUND, "delete the Venice API key")
                    _check(self.security.SecKeychainItemDelete(item), "delete the Venice API key")
            finally:
                self._lock(reference)


def read(*, unlock=True):
    """Resolve the macOS API credential."""
    return MacOSKeychain().read(unlock=unlock)


def store(api_key):
    """Store or replace the macOS API credential and lock it."""
    MacOSKeychain().store(api_key)


def lock():
    """Lock the dedicated macOS Keychain."""
    MacOSKeychain().lock()


def unlock():
    """Unlock the dedicated macOS Keychain."""
    MacOSKeychain().unlock()


def delete():
    """Delete the stored Venice API key and relock its keychain."""
    MacOSKeychain().delete()


def is_locked():
    """Return whether the dedicated macOS Keychain is locked."""
    return MacOSKeychain().is_locked()
