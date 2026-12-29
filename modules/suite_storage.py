"""Shared project and standalone output locations for the desktop suite."""

from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths

from modules.document_queue import create_project_root

DIRECTORIES = {
    "projects": "Projects",
    "video": "Video",
    "audio": "Audio",
    "images": "Images",
    "markdown": "Markdown",
    "html": "HTML",
}


def settings_path():
    """Locate the same INI file regardless of the calling application's name."""
    config = QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation)
    return Path(config) / "venice-ai-tools" / "settings.ini"


def _settings():
    return QSettings(str(settings_path()), QSettings.IniFormat)


def directories():
    """Read the current suite directories, supplying defaults for missing keys."""
    settings = _settings()
    base = Path.home() / "Venice AI"
    paths = {}
    for key, label in DIRECTORIES.items():
        fallback = base / label
        path = Path(settings.value(f"directories/{key}", str(fallback), str)).expanduser()
        paths[key] = path if path.is_absolute() else fallback
    return paths


def save_directories(values):
    """Validate and persist the complete set of locations in one atomic INI update."""
    paths = {}
    for key, label in DIRECTORIES.items():
        value = str(values[key]).strip()
        path = Path(value).expanduser()
        if not value or not path.is_absolute():
            raise ValueError(f"Choose an absolute directory for {label}.")
        path = path.resolve()
        if path.exists() and not path.is_dir():
            raise NotADirectoryError(path)
        paths[key] = path
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    settings = _settings()
    for key, path in paths.items():
        settings.setValue(f"directories/{key}", str(path))
    settings.sync()
    if settings.status() != QSettings.NoError:
        raise OSError(f"Could not save {settings_path()}")


def project_directory(*, create=False):
    """Return the global project parent, creating it for a new project on request."""
    root = directories()["projects"]
    if create:
        if not settings_path().exists():
            save_directories(directories())
        root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def output_directory(kind):
    """Return the default standalone output directory for a supported asset type."""
    return directories()[kind]


def project_destination(root, directory):
    """Check that a local generation destination stays in its project folder."""
    directory = Path(directory).expanduser().resolve()
    if not directory.is_relative_to(Path(root).resolve()):
        raise ValueError("Choose a destination inside the project folder.")
    return directory


def new_project_file(name, suffix):
    """Reserve a fresh named project directory and return its manifest path."""
    root = create_project_root(project_directory(create=True), name)
    return root / (root.name + suffix)
