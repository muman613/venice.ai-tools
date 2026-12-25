"""Linux Secret Service operations for the dedicated Venice AI API keyring."""

from contextlib import closing, contextmanager

from modules.venice_credentials import (
    COLLECTION_LABEL, ITEM_ATTRIBUTES, ITEM_LABEL, UNLOCK_TIMEOUT, CredentialError,
)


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


def read(*, unlock=True):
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


def store(api_key):
    """Create or update the dedicated Secret Service entry and relock it."""
    with _service() as (service, connection):
        collection = _collection(service, connection, create=True)
        _unlock(collection)
        try:
            collection.create_item(ITEM_LABEL, ITEM_ATTRIBUTES, api_key.strip().encode("utf-8"), replace=True)
        finally:
            _lock(collection)


def lock():
    """Lock the dedicated Venice collection without affecting other keyrings."""
    with _service() as (service, connection):
        _lock(_collection(service, connection))


def unlock():
    """Ask Secret Service to unlock the dedicated Venice collection."""
    with _service() as (service, connection):
        _unlock(_collection(service, connection))


def delete():
    """Delete only the Venice API key and relock the collection, retaining keyring mode."""
    with _service() as (service, connection):
        collection = _collection(service, connection)
        _unlock(collection)
        try:
            _item(collection).delete()
        finally:
            _lock(collection)


def is_locked():
    """Check the dedicated collection's lock state without unlocking or reading secrets."""
    with _service() as (service, connection):
        return _collection(service, connection).is_locked()
