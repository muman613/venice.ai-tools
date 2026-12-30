"""Shared project and standalone output locations for the desktop suite."""

from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths

from modules.document_queue import project_creation

_RECENT_PROJECTS_KEY = "directories/recent_projects"
_RECENT_LIMIT = 5


def settings_path():
    """Locate the same INI file regardless of the calling application's name."""
    config = QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation)
    return Path(config) / "venice-ai-tools" / "settings.ini"


def _settings():
    return QSettings(str(settings_path()), QSettings.IniFormat)


def directories(projects=None):
    """Return the saved or proposed Projects root without creating any folders."""
    if projects is None:
        fallback = Path.home() / "Venice AI" / "Projects"
        projects = _settings().value("directories/projects", str(fallback), str)
        if not Path(projects).expanduser().is_absolute():
            projects = fallback
    root = Path(projects).expanduser()
    if not root.is_absolute():
        raise ValueError("Choose an absolute directory for Projects.")
    root = root.resolve()
    return {"projects": root}


def recent_project_directories():
    """Return up to five saved Projects roots, newest first, including legacy settings."""
    settings = _settings()
    saved = settings.value(_RECENT_PROJECTS_KEY, [], type=list) or []
    current = settings.value("directories/projects", "", str)
    roots = []
    for value in [current, *saved]:
        if not isinstance(value, str):
            continue
        path = Path(value).expanduser()
        if path.is_absolute() and path not in roots:
            roots.append(path)
            if len(roots) == _RECENT_LIMIT:
                break
    return roots


def save_directories(values):
    """Validate and save the Projects root and its history without initializing a project."""
    root = directories(str(values["projects"]).strip())["projects"]
    if root.exists() and not root.is_dir():
        raise NotADirectoryError(root)
    settings = _settings()
    history = [root, *(path for path in recent_project_directories() if path != root)]
    # Remove obsolete path preferences without touching files in those locations.
    for key in ("video", "audio", "images", "markdown", "html"):
        settings.remove(f"directories/{key}")
    settings.setValue("directories/projects", str(root))
    settings.setValue(_RECENT_PROJECTS_KEY, [str(path) for path in history[:_RECENT_LIMIT]])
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
    """Return the starting location for a standalone save, without creating folders."""
    if kind not in ("video", "audio", "images", "markdown", "html"):
        raise KeyError(kind)
    root = project_directory()
    return root if root.is_dir() else Path.home()


def project_folders(parent=None):
    """List selectable project folders without creating the configured directory."""
    root = project_directory() if parent is None else Path(parent).expanduser()
    if not root.is_dir():
        return []
    return sorted((path for path in root.iterdir()
                   if not path.is_symlink() and path.is_dir() and path.name == path.name.strip()),
                  key=lambda path: (path.name.casefold(), path.name))


def project_destination(root, directory):
    """Check that a local generation destination stays in its project folder."""
    directory = Path(directory).expanduser().resolve()
    if not directory.is_relative_to(Path(root).resolve()):
        raise ValueError("Choose a destination inside the project folder.")
    return directory


def new_project_file(name, suffix, *, matches=None):
    """Prepare the shared project directory and return an unused manifest path."""
    with project_creation(project_directory(create=True), name, suffix=suffix, matches=matches) as root:
        return root / (root.name + suffix)
