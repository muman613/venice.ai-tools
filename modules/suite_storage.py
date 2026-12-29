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

_OUTPUT_FOLDERS = {
    "video": "videos",
    "audio": "audio",
    "images": "images",
    "markdown": "text",
    "html": "output",
}


def settings_path():
    """Locate the same INI file regardless of the calling application's name."""
    config = QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation)
    return Path(config) / "venice-ai-tools" / "settings.ini"


def _settings():
    return QSettings(str(settings_path()), QSettings.IniFormat)


def directories(projects=None):
    """Derive the suite paths from the saved Projects root or a proposed root."""
    if projects is None:
        fallback = Path.home() / "Venice AI" / "Projects"
        projects = _settings().value("directories/projects", str(fallback), str)
        if not Path(projects).expanduser().is_absolute():
            projects = fallback
    root = Path(projects).expanduser()
    if not root.is_absolute():
        raise ValueError("Choose an absolute directory for Projects.")
    root = root.resolve()
    paths = {"projects": root}
    for kind, folder in _OUTPUT_FOLDERS.items():
        paths[kind] = root / "Standalone" / folder
    return paths


def save_directories(values):
    """Create the derived locations and persist only the Projects root."""
    paths = directories(str(values["projects"]).strip())
    for path in paths.values():
        if path.exists() and not path.is_dir():
            raise NotADirectoryError(path)
        if not path.resolve().is_relative_to(paths["projects"]):
            raise ValueError(f"Choose a directory inside Projects: {path}")
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    settings = _settings()
    # Older settings stored independent output paths. Preserve unrelated preferences.
    for key in _OUTPUT_FOLDERS:
        settings.remove(f"directories/{key}")
    settings.setValue("directories/projects", str(paths["projects"]))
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
