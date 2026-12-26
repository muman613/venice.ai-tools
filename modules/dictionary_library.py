"""Store shared highlighting dictionaries and resolve their stable UUIDs."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

from PySide6.QtCore import QLockFile

from modules.colorizer import DEFAULT_DICTIONARY, compile_config
from modules.video_project import save_project


SAMPLE_UUID = "6b5ce6c2-c5d5-4e83-a601-fe76340a8476"


@dataclass(frozen=True)
class DictionaryEntry:
    """A managed dictionary's display name, stable identity, local JSON path and comment."""

    name: str
    uuid: str
    path: str
    comment: str


class DictionaryLibrary:
    """Manage the per-user dictionary manifest and selection shared by desktop apps."""

    def __init__(self, directory=None):
        configured = Path(os.environ.get("XDG_DATA_HOME", ""))
        base = configured if configured.is_absolute() else Path.home() / ".local" / "share"
        self.directory = Path(directory).absolute() if directory else base / "venice-ai-tools" / "dictionaries"
        self.manifest = self.directory / "manifest.json"

    @contextmanager
    def _locked(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self.directory / ".dictionaries.lock"))
        if not lock.tryLock(3000):
            raise RuntimeError("Another window is updating the dictionary library. Try again.")
        try:
            yield
        finally:
            lock.unlock()

    def _path(self, identifier):
        if str(UUID(identifier)) != identifier:
            raise ValueError("Invalid dictionary UUID.")
        path = self.directory / f"{identifier}.json"
        if path.is_symlink():
            raise ValueError("Dictionary files cannot be symbolic links.")
        return path

    def _save(self, entries, active):
        save_project(self.manifest, {"version": 1, "active_uuid": active,
                                    "dictionaries": [asdict(entry) for entry in entries.values()]})

    def _read(self):
        if self.manifest.is_symlink():
            raise ValueError("The dictionary manifest cannot be a symbolic link.")
        if not self.manifest.exists():
            sample = DictionaryEntry("Sample", SAMPLE_UUID, str(self._path(SAMPLE_UUID)), "Bundled word patterns")
            if not Path(sample.path).exists():
                save_project(sample.path, json.loads(DEFAULT_DICTIONARY.read_text(encoding="utf-8")))
            self._save({SAMPLE_UUID: sample}, SAMPLE_UUID)
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        try:
            if data["version"] != 1 or not isinstance(data["dictionaries"], list):
                raise ValueError("Unsupported dictionary manifest.")
            entries = {}
            for item in data["dictionaries"]:
                entry = DictionaryEntry(**item)
                if (not all(isinstance(value, str) for value in item.values())
                        or not entry.name.strip() or entry.uuid in entries
                        or entry.path != str(self._path(entry.uuid))):
                    raise ValueError("Invalid dictionary entry.")
                entries[entry.uuid] = entry
            active = data["active_uuid"]
            if SAMPLE_UUID not in entries or active not in entries:
                raise ValueError("The dictionary manifest is missing a required entry.")
            return entries, active
        except (TypeError, KeyError, AttributeError) as exc:
            raise ValueError("Invalid dictionary manifest.") from exc

    def snapshot(self):
        """Return the managed entries and the currently selected entry."""
        # The manifest is atomically replaced. Only first-time initialization writes it.
        if self.manifest.exists():
            entries, active = self._read()
        else:
            with self._locked():
                entries, active = self._read()
        return tuple(entries.values()), entries[active]

    def store(self, name, comment, text, *, identifier=None):
        """Validate JSON and create or edit a dictionary, selecting new entries automatically."""
        name = name.strip()
        if not name or not name.isprintable():
            raise ValueError("Enter a short dictionary name.")
        config = json.loads(text)
        compile_config(config)
        with self._locked():
            entries, active = self._read()
            if identifier is not None and (identifier == SAMPLE_UUID or identifier not in entries):
                raise ValueError("Select an existing custom dictionary to edit.")
            if any(entry.name.casefold() == name.casefold() and entry.uuid != identifier
                   for entry in entries.values()):
                raise ValueError("A dictionary already uses that name.")
            key = identifier or str(uuid4())
            path = self._path(key)
            previous = path.read_bytes() if identifier and path.exists() else None
            if identifier is None and path.exists():
                raise FileExistsError("The new dictionary path is already in use.")
            entry = DictionaryEntry(name, key, str(path), comment.strip())
            save_project(path, config)
            entries[key] = entry
            try:
                self._save(entries, active if identifier else key)
            except BaseException:
                if previous is None:
                    path.unlink(missing_ok=True)
                else:
                    save_project(path, json.loads(previous))
                raise
        return entry

    def select(self, identifier):
        """Set the shared active dictionary by UUID."""
        with self._locked():
            entries, active = self._read()
            if identifier not in entries:
                raise ValueError("This dictionary is no longer available.")
            if identifier != active:
                self._save(entries, identifier)

    def delete(self, identifier):
        """Remove a managed dictionary and revert to Sample if it was active."""
        with self._locked():
            entries, active = self._read()
            if identifier == SAMPLE_UUID or identifier not in entries:
                raise ValueError("Select an existing custom dictionary to delete.")
            entry = entries.pop(identifier)
            self._save(entries, SAMPLE_UUID if active == identifier else active)
            try:
                Path(entry.path).unlink(missing_ok=True)
            except OSError:
                entries[identifier] = entry
                self._save(entries, active)
                raise
