"""Shared Venice API credentials backed by a dedicated Linux Secret Service keyring."""

from contextlib import closing, contextmanager
import os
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
    config = configured if configured.is_absolute() else Path.home() / ".config"
    return config / "venice-ai-tools" / "credential-source"


def credential_source():
    """Return keyring or environment, honoring an explicit per-process override."""
    source = os.environ.get(SOURCE_VARIABLE)
    if source is None:
        try:
            source = credential_source_path().read_text(encoding="utf-8").strip()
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
    """Return whether Venice should obtain its API key from Secret Service."""
    return credential_source() == "keyring"


def has_venice_credentials(api_key=None):
    """Check whether a credential source is configured without opening an unlock prompt."""
    return keyring_enabled() or bool(api_key)


@contextmanager
def _service():
    """Connect to Secret Service for one operation and close the D-Bus socket."""
    try:
        import secretstorage
        from jeepney.wrappers import DBusErrorResponse
        from secretstorage.exceptions import (LockedException, PromptDismissedException,
                                              SecretStorageException)
    except ImportError as exc:
        raise CredentialError("Install SecretStorage from requirements.txt to use the Venice keyring.") from exc
    try:
        with closing(secretstorage.dbus_init()) as connection:
            yield secretstorage, connection
    except PromptDismissedException:
        raise CredentialError("Venice keyring setup or unlock was canceled.") from None
    except LockedException:
        raise CredentialError("The Venice keyring is locked. Unlock it and retry.") from None
    except TimeoutError:
        raise CredentialError("The Venice keyring unlock timed out. Unlock it and retry.") from None
    except (SecretStorageException, DBusErrorResponse, OSError):
        raise CredentialError("Cannot access the Linux Secret Service. Start GNOME Keyring in your desktop session.") from None


def _collection(service, connection, *, create=False):
    matches = [collection for collection in service.get_all_collections(connection)
               if collection.get_label() == COLLECTION_LABEL]
    if len(matches) > 1:
        raise CredentialError(f"More than one keyring is named {COLLECTION_LABEL}. Rename the duplicate in Passwords and Keys.")
    if matches:
        return matches[0]
    if create:
        return service.create_collection(connection, COLLECTION_LABEL)
    raise CredentialError(f"The {COLLECTION_LABEL} keyring is missing. Run venice-ai-keyring store to set it up.")


def _unlock(collection):
    if collection.is_locked():
        if collection.unlock(timeout=UNLOCK_TIMEOUT) or collection.is_locked():
            raise CredentialError("Venice keyring unlock was canceled or the keyring is still locked.")


def _lock(collection):
    collection.lock()
    if not collection.is_locked():
        raise CredentialError("The Venice keyring could not be locked. Choose a password-protected keyring in Passwords and Keys.")


def _item(collection):
    items = list(collection.search_items(ITEM_ATTRIBUTES))
    if not items:
        raise CredentialError("No Venice API key is stored. Run venice-ai-keyring store to add it.")
    if len(items) > 1:
        raise CredentialError("Multiple Venice API key entries were found. Remove the duplicate in Passwords and Keys.")
    return items[0]


def read_keyring_api_key(*, unlock=True):
    """Retrieve the Venice API key, prompting only when a locked collection needs it."""
    with _service() as (service, connection):
        collection = _collection(service, connection)
        if unlock:
            _unlock(collection)
        elif collection.is_locked():
            raise CredentialError("The Venice keyring is locked. Unlock it and retry.")
        item = _item(collection)
        if item.is_locked():
            raise CredentialError("The Venice API key entry is locked. Unlock it in Passwords and Keys.")
        try:
            key = item.get_secret().decode("utf-8").strip()
        except UnicodeError:
            raise CredentialError("The stored Venice API key is invalid. Replace it with venice-ai-keyring store.") from None
        if not key:
            raise CredentialError("The stored Venice API key is empty. Replace it with venice-ai-keyring store.")
        return key


def store_keyring_api_key(api_key):
    """Create or update the shared keyring entry, lock it, and select keyring mode."""
    if not isinstance(api_key, str) or not api_key.strip():
        raise CredentialError("Enter a non-empty Venice API key.")
    with _service() as (service, connection):
        collection = _collection(service, connection, create=True)
        _unlock(collection)
        try:
            collection.create_item(ITEM_LABEL, ITEM_ATTRIBUTES, api_key.strip().encode("utf-8"), replace=True)
        finally:
            _lock(collection)
    set_credential_source("keyring")


def migrate_environment_api_key():
    """Copy the existing environment or local-file API key into the dedicated keyring."""
    key = get_environment_api_key()
    if not key:
        raise CredentialError("No VENICE_API_KEY was found in the environment or local credential files.")
    store_keyring_api_key(key)


def lock_keyring():
    """Lock the dedicated Venice collection without affecting other keyrings."""
    with _service() as (service, connection):
        _lock(_collection(service, connection))


def unlock_keyring():
    """Ask Secret Service to unlock the dedicated Venice collection."""
    with _service() as (service, connection):
        _unlock(_collection(service, connection))


def delete_keyring_api_key():
    """Delete only the Venice API key and relock the collection, retaining keyring mode."""
    with _service() as (service, connection):
        collection = _collection(service, connection)
        _unlock(collection)
        try:
            _item(collection).delete()
        finally:
            _lock(collection)


def keyring_is_locked():
    """Check the dedicated collection's lock state without unlocking or reading secrets."""
    with _service() as (service, connection):
        return _collection(service, connection).is_locked()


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
