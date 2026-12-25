"""Shared Venice API credential resolution using the native secure store for each platform."""

import os
import sys
from pathlib import Path
import tempfile

from requests.auth import AuthBase


COLLECTION_LABEL = "Venice AI API Keys"
ITEM_LABEL = "Venice API key"
ITEM_ATTRIBUTES = {"application": "venice-ai-tools", "credential": "venice-api-key"}
SOURCE_VARIABLE = "VENICE_CREDENTIAL_SOURCE"
UNLOCK_TIMEOUT = 120


class CredentialError(RuntimeError):
    """Raised when the selected Venice credential source cannot supply a key."""


def credential_source_path():
    """Return the path of the per-user, non-secret credential source preference."""
    configured = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if configured.is_absolute():
        config = configured
    elif sys.platform == "win32":
        appdata = Path(os.environ.get("LOCALAPPDATA", ""))
        config = appdata if appdata.is_absolute() else Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        config = Path.home() / "Library" / "Application Support"
    else:
        config = Path.home() / ".config"
    return config / "venice-ai-tools" / "credential-source"


def credential_source():
    """Return keyring or environment, honoring an explicit per-process override."""
    source = os.environ.get(SOURCE_VARIABLE)
    if source is None:
        try:
            path = credential_source_path()
            try:
                source = path.read_text(encoding="utf-8").strip()
            except FileNotFoundError:
                # Retain preferences created by the Linux-first release on other platforms.
                legacy = Path.home() / ".config" / "venice-ai-tools" / "credential-source"
                if path == legacy or Path(os.environ.get("XDG_CONFIG_HOME", "")).is_absolute():
                    raise
                source = legacy.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            source = "environment"
        except (OSError, UnicodeError) as exc:
            raise CredentialError("Cannot read the Venice credential source preference.") from exc
    if source not in ("keyring", "environment"):
        raise CredentialError(f"Choose keyring or environment for {SOURCE_VARIABLE}.")
    return source


def set_credential_source(source):
    """Save the credential source preference atomically, without storing any credentials."""
    if source not in ("keyring", "environment"):
        raise ValueError("Credential source must be keyring or environment.")
    path = credential_source_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False) as staged:
            temporary = Path(staged.name)
            try:
                staged.write(source + "\n")
                staged.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
    except OSError as exc:
        raise CredentialError("Cannot save the Venice credential source preference.") from exc


def keyring_enabled():
    """Return whether Venice should obtain its API key from the native secure store."""
    return credential_source() == "keyring"


def has_venice_credentials(api_key=None):
    """Check whether a credential source is configured without opening an unlock prompt."""
    return keyring_enabled() or bool(api_key)


def keyring_provider_name():
    """Return the name of the current platform's secure credential provider."""
    return {"linux": "GNOME Keyring", "win32": "Windows Credential Manager",
            "darwin": "macOS Keychain"}.get(sys.platform, "Secure Keyring")


def _keyring_backend():
    if sys.platform == "linux":
        from modules import venice_credentials_linux as backend
    elif sys.platform == "win32":
        from modules import venice_credentials_windows as backend
    elif sys.platform == "darwin":
        from modules import venice_credentials_macos as backend
    else:
        raise CredentialError("Secure keyring storage is not available on this platform. Select environment mode explicitly.")
    return backend


def read_keyring_api_key(*, unlock=True):
    """Retrieve the stored API key from the native provider, prompting only when permitted."""
    return _keyring_backend().read(unlock=unlock)


def store_keyring_api_key(api_key):
    """Store or replace the API key, lock the native store and select keyring mode."""
    if not isinstance(api_key, str) or not api_key.strip():
        raise CredentialError("Enter a non-empty Venice API key.")
    _keyring_backend().store(api_key.strip())
    set_credential_source("keyring")


def migrate_environment_api_key():
    """Copy the existing environment or local-file API key into the secure store."""
    key = get_environment_api_key()
    if not key:
        raise CredentialError("No VENICE_API_KEY was found in the environment or local credential files.")
    store_keyring_api_key(key)


def lock_keyring():
    """Lock the dedicated Venice credential store."""
    _keyring_backend().lock()


def unlock_keyring():
    """Ask the native credential provider to unlock the dedicated Venice store."""
    _keyring_backend().unlock()


def delete_keyring_api_key():
    """Delete only the stored Venice credential, relock the store and preserve its source."""
    _keyring_backend().delete()


def keyring_is_locked():
    """Check the credential store's lock state without unlocking it."""
    return _keyring_backend().is_locked()


def env_file_candidates():
    """Return likely local env files without requiring python-dotenv."""
    project_root = Path(__file__).resolve().parent.parent
    return (Path.cwd() / ".env", Path.cwd() / "venice.env",
            project_root / ".env", project_root / "venice.env")


def read_env_file_value(env_file, key):
    """Read one KEY=value setting from a shell-style env file."""
    if not env_file.is_file():
        return None
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        name, separator, value = line.partition("=")
        if separator and name.strip() == key:
            return value.strip().strip("\"'")
    return None


def get_environment_api_key(api_key=None):
    """Return an explicit key, environment variable, or supported local file value."""
    if api_key:
        return api_key
    api_key = os.environ.get("VENICE_API_KEY")
    if api_key:
        return api_key
    for env_file in env_file_candidates():
        loaded_key = read_env_file_value(env_file, "VENICE_API_KEY")
        if loaded_key:
            return loaded_key
    return None


def get_venice_api_key(api_key=None, *, unlock=True):
    """Resolve a Venice credential using the selected source, with no keyring fallback."""
    if keyring_enabled():
        return read_keyring_api_key(unlock=unlock)
    return get_environment_api_key(api_key)


def require_venice_api_key(api_key=None, *, unlock=True):
    """Return the selected API key or raise an actionable credential error."""
    key = get_venice_api_key(api_key, unlock=unlock)
    if not key:
        raise CredentialError("Set up the Venice keyring or configure VENICE_API_KEY.")
    return key


class VeniceRequestAuth(AuthBase):
    """Resolve bearer authentication for each prepared Venice API request."""

    def __init__(self, api_key=None, *, unlock=True):
        self.api_key = api_key
        self.unlock = unlock

    def __call__(self, request):
        """Attach the currently accessible key without caching it in the HTTP session."""
        request.headers["Authorization"] = f"Bearer {require_venice_api_key(self.api_key, unlock=self.unlock)}"
        return request
