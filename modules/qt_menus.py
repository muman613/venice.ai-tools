"""Provide consistent File and Help menu actions for the desktop suite."""

from html import escape
import json
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QMenu, QMessageBox,
    QPushButton,
)

from modules import suite_storage
from modules.document_queue import project_type


def launch_app(command, *arguments):
    """Start a suite editor with separate arguments in the current Python environment."""
    app = Path(__file__).resolve().parents[1]
    script = app / f"{command}.py"
    if not script.is_file():
        raise FileNotFoundError(f"Application is unavailable: {script}")
    # Installed launchers keep the release locked across upgrades.
    launcher = app.parent / "bin" / command
    if app.name == "app" and launcher.is_file():
        started, _ = QProcess.startDetached(str(launcher), list(map(str, arguments)))
    else:
        started, _ = QProcess.startDetached(sys.executable, [str(script), *map(str, arguments)])
    if not started:
        raise RuntimeError(f"Could not launch {command}.")


def open_startup_project(app, handler):
    """Open the browser's explicit --project argument through the app's usual handler."""
    arguments = app.arguments()[1:]
    if len(arguments) == 2 and arguments[0] == "--project":
        handler(path=Path(arguments[1]))


def choose_project_name(parent, title):
    """Let the user enter a new folder name or select an exact existing one."""
    try:
        names = [path.name for path in suite_storage.project_folders()]
    except OSError as exc:
        QMessageBox.warning(parent, title, str(exc))
        return "", False
    return QInputDialog.getItem(parent, title, "Project name (type a name or select a folder)",
                                ["", *names], 0, True)


class RecentProjects:
    """Keep five project documents in the application's settings, newest first."""

    KEY = "projects/recent"
    LIMIT = 5

    def __init__(self, file_menu, settings, open_action, opener, *, kind):
        """Insert Recent Projects after the open action and call opener(path=Path(...))."""
        self.settings = settings
        self.open_action = open_action
        self.opener = opener
        self.kind = kind
        self.menu = QMenu("Recent Projects", file_menu)
        self.menu.setToolTipsVisible(True)
        actions = file_menu.actions()
        index = actions.index(open_action) + 1
        if index < len(actions):
            file_menu.insertMenu(actions[index], self.menu)
        else:
            file_menu.addMenu(self.menu)
        open_action.changed.connect(self._update_enabled)
        self._update_enabled()
        self.menu.aboutToShow.connect(self._refresh)
        self._refresh()

    def _update_enabled(self):
        self.menu.setEnabled(self.open_action.isEnabled())

    def _matches(self, path):
        if not path.is_absolute():
            return False
        try:
            with path.open(encoding="utf-8") as stream:
                return project_type(json.load(stream)) == self.kind
        except (OSError, ValueError, RecursionError):
            return False

    def _refresh(self, current=None):
        # Other windows of this application may have opened projects since our last read.
        self.settings.sync()
        saved = self.settings.value(self.KEY, [], type=list) or []
        paths = [current] if current else []
        for value in saved:
            if len(paths) == self.LIMIT:
                break
            if not isinstance(value, str) or value in paths:
                continue
            path = Path(value)
            if self._matches(path):
                paths.append(value)
        if paths != saved:
            self.settings.setValue(self.KEY, paths)
            self.settings.sync()

        self.menu.clear()
        if not paths:
            self.menu.addAction("No recent projects").setEnabled(False)
        for value in paths:
            path = Path(value)
            label = f"{path.parent.name} / {path.name}" if path.parent.name else path.name
            action = self.menu.addAction(label.replace("&", "&&"))
            action.setToolTip(value)
            action.triggered.connect(lambda checked=False, path=path: self._open(path))

    def _open(self, path):
        if not self.open_action.isEnabled():
            return
        if not self._matches(path):
            self._refresh()
            QMessageBox.warning(self.menu.parentWidget(), "Recent Projects",
                                f"The project is missing or has changed format.\n{path}")
            return
        self.opener(path=path)

    def remember(self, path):
        """Promote a successfully opened or created project document to the top."""
        if path:
            path = Path(path).resolve()
            if self._matches(path):
                self._refresh(str(path))


class StorageDialog(QDialog):
    """Choose the shared parent for named projects."""

    saved = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Storage Settings")
        self.resize(620, 0)
        layout = QFormLayout(self)
        projects = QComboBox()
        projects.setEditable(True)
        projects.setInsertPolicy(QComboBox.NoInsert)
        projects.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        projects.addItems([str(path) for path in suite_storage.recent_project_directories()])
        projects.setEditText(str(suite_storage.project_directory()))
        self.fields = {"projects": projects.lineEdit()}
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(projects, 1)
        row.addWidget(browse)
        layout.addRow("Projects", row)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def _browse(self):
        field = self.fields["projects"]
        directory = QFileDialog.getExistingDirectory(self, "Projects", field.text())
        if directory:
            field.setText(directory)

    def accept(self):
        """Save valid locations and leave the dialog open on errors."""
        try:
            suite_storage.save_directories({"projects": self.fields["projects"].text()})
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Storage Settings", str(exc))
            return
        self.saved.emit()
        super().accept()


def add_quit_action(window, file_menu=None, *, budget_root=None):
    """Add shared File actions, including the budget for windows with a project root getter."""
    if file_menu is None:
        file_menu = window.menuBar().addMenu("&File")
    actions = file_menu.actions()
    if actions and not actions[-1].isSeparator():
        file_menu.addSeparator()
    window.file_menu = file_menu
    if not getattr(window, "is_project_browser", False):
        window.browser_action = file_menu.addAction("Project Browser…")

        def browse_projects():
            try:
                launch_app("venice-ai-project-browser")
            except (OSError, RuntimeError) as exc:
                QMessageBox.warning(window, "Project Browser", str(exc))

        window.browser_action.triggered.connect(browse_projects)
    if budget_root:
        from modules.venice_budget_gui import BudgetDialog

        def show_budget():
            root = budget_root()
            if root is None:
                QMessageBox.information(window, "Project Budget", "Open or select a project first.")
                return
            dialog = BudgetDialog(root, window)
            dialog.exec()
            dialog.deleteLater()

        window.budget_action = file_menu.addAction("Project Budget…", show_budget)
    window.storage_action = file_menu.addAction("Storage Settings…")

    def edit_storage():
        dialog = StorageDialog(window)
        if hasattr(window, "refresh_storage_defaults"):
            dialog.saved.connect(window.refresh_storage_defaults)
        dialog.exec()
        dialog.deleteLater()

    window.storage_action.triggered.connect(edit_storage)
    window.quit_action = QAction("&Quit", window)
    window.quit_action.setShortcuts(QKeySequence.StandardKey.Quit)
    window.quit_action.triggered.connect(window.close)
    file_menu.addAction(window.quit_action)
    return window.quit_action


def add_full_screen_menu(window):
    """Add View → Toggle Full Screen with the suite-wide F11 shortcut."""
    window.view_menu = window.menuBar().addMenu("&View")
    window.full_screen_action = window.view_menu.addAction("Toggle &Full Screen")
    window.full_screen_action.setShortcut(QKeySequence("F11"))
    window.full_screen_action.triggered.connect(
        lambda: window.showNormal() if window.isFullScreen() else window.showFullScreen()
    )
    return window.full_screen_action


def add_about_menu(window, name, purpose):
    """Add Help → About with an application-specific description and author credit."""
    menu = window.menuBar().addMenu("&Help")
    action = menu.addAction(f"&About {name}…")
    text = f"<h3>{escape(name)}</h3><p>{escape(purpose)}</p><p>Author: Michael Uman</p>"
    action.triggered.connect(lambda: QMessageBox.about(window, f"About {name}", text))
    return action
