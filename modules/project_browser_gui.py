"""Browse saved projects, inspect their references and launch their native editors."""

from datetime import datetime
import sys
from functools import partial

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QPushButton,
    QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from modules.project_browser import ProjectDocument, ProjectFile, scan_projects
from modules.qt_menus import add_about_menu, add_full_screen_menu, add_quit_action, launch_app
from modules.qt_theme import add_theme_menu
from modules.qt_window import fit_window_to_available_screen
from modules.qt_worker import RequestWorker
from modules.suite_storage import project_directory


class ProjectBrowserWindow(QMainWindow):
    """Find editors and files in the configured Projects directory."""

    is_project_browser = True

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Venice.ai Project Browser")
        self.resize(1050, 650)
        self.settings = QSettings("VeniceAI", "ProjectBrowser")
        self.projects = []
        self.worker = None
        self._rescan = False
        self._closing = False
        self._build()
        for table in (self.folders, self.editors, self.outputs, self.inputs):
            table.setStyleSheet("QTreeWidget::item { padding: 5px 6px; }")
        menu = self.menuBar().addMenu("&File")
        self.refresh_action = menu.addAction("Refresh", self.refresh, "F5")
        add_quit_action(self, menu, budget_root=lambda: self._folder().root if self._folder() else None)
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Project Browser",
                       "Find project documents, check linked files and open the saved work in its editor.")
        add_theme_menu(self, self.settings)
        fit_window_to_available_screen(self, center=True)

    def _build(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(12)
        toolbar = QHBoxLayout()
        self.location = QLabel()
        self.location.setTextFormat(Qt.PlainText)
        self.location.setTextInteractionFlags(Qt.TextSelectableByMouse)
        toolbar.addWidget(self.location, 1)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_button)
        layout.addLayout(toolbar)

        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        sidebar = QWidget()
        left = QVBoxLayout(sidebar)
        left.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a project or editor")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        left.addWidget(self.search)
        self.folders = QTreeWidget()
        self.folders.setHeaderLabels(["Project", "Issues"])
        self.folders.header().setStretchLastSection(False)
        self.folders.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.folders.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.folders.setRootIsDecorated(False)
        self.folders.setAlternatingRowColors(True)
        self.folders.currentItemChanged.connect(self._select_folder)
        left.addWidget(self.folders)
        self.folder_button = QPushButton("Open Project Folder")
        self.folder_button.clicked.connect(self._open_folder)
        left.addWidget(self.folder_button)
        splitter.addWidget(sidebar)

        details = QWidget()
        right = QVBoxLayout(details)
        right.setContentsMargins(8, 0, 0, 0)
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        font = self.title.font()
        font.setPointSize(16)
        font.setBold(True)
        self.title.setFont(font)
        right.addWidget(self.title)
        self.tabs = QTabWidget()
        self.editors = self._table("Editors", ["Application", "Project document"])
        self.outputs = self._table("Outputs", ["File", "Modified", "Status"])
        self.inputs = self._table("References", ["File", "Status"])
        self.tabs.currentChanged.connect(self._update_buttons)
        right.addWidget(self.tabs)
        actions = QHBoxLayout()
        actions.addStretch()
        self.reveal_button = QPushButton("Show in Folder")
        self.reveal_button.clicked.connect(self._reveal)
        actions.addWidget(self.reveal_button)
        self.open_button = QPushButton("Open")
        self.open_button.clicked.connect(self._open)
        actions.addWidget(self.open_button)
        right.addLayout(actions)
        splitter.addWidget(details)
        splitter.setSizes([300, 720])
        layout.addWidget(splitter)
        self._select_folder(None)

    def _table(self, title, columns):
        table = QTreeWidget()
        table.setHeaderLabels(columns)
        table.header().setStretchLastSection(False)
        table.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for index in range(1, len(columns)):
            table.header().setSectionResizeMode(index, QHeaderView.ResizeToContents)
        table.setRootIsDecorated(False)
        table.setAlternatingRowColors(True)
        table.currentItemChanged.connect(self._update_buttons)
        table.itemActivated.connect(self._open)
        self.tabs.addTab(table, title)
        return table

    def showEvent(self, event):
        """Start discovery when the window first becomes visible."""
        super().showEvent(event)
        if not self.projects and self.worker is None:
            self.refresh()

    def refresh_storage_defaults(self):
        """Reload the folder list when Storage Settings changes."""
        self.refresh()

    def refresh(self):
        """Scan in a worker, coalescing subsequent refreshes into one fresh scan."""
        if self.worker is not None:
            self._rescan = True
            return
        root = project_directory()
        self.location.setText(str(root))
        self.location.setToolTip(str(root))
        self.statusBar().showMessage("Scanning projects…")
        self.refresh_button.setEnabled(False)
        self.refresh_action.setEnabled(False)
        self.worker = RequestWorker(partial(scan_projects, root), self)
        self.worker.result_ready.connect(self._loaded)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _failed(self, message):
        self.projects = []
        self._filter()
        self.statusBar().showMessage(message)

    def _loaded(self, projects):
        if self._rescan or self._closing:
            return
        self.projects = projects
        self._filter()
        self.statusBar().showMessage(
            f"{len(projects)} project folders" if projects else
            "No project folders found. Choose a directory in File → Storage Settings…"
        )

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.refresh_button.setEnabled(True)
        self.refresh_action.setEnabled(True)
        if self._closing:
            QTimer.singleShot(0, self.close)
        elif self._rescan:
            self._rescan = False
            self.refresh()

    def _filter(self):
        current = self._folder()
        query = self.search.text().casefold().strip()
        self.folders.clear()
        selected = None
        for project in self.projects:
            if query not in project.root.name.casefold() and not any(
                    query in document.name.casefold() for document in project.documents):
                continue
            row = QTreeWidgetItem([project.root.name, str(project.problems) if project.problems else ""])
            row.setData(0, Qt.UserRole, project)
            row.setToolTip(0, str(project.root))
            self.folders.addTopLevelItem(row)
            if current and project.root == current.root:
                selected = row
        self.folders.setCurrentItem(selected or self.folders.topLevelItem(0))

    def _folder(self):
        item = self.folders.currentItem()
        return item.data(0, Qt.UserRole) if item else None

    def _select_folder(self, item, *_):
        project = self._folder()
        self.title.setText(project.root.name if project else "Select a project")
        self.folder_button.setEnabled(bool(project))
        for table in (self.editors, self.outputs, self.inputs):
            table.clear()
        if project:
            for document in project.documents:
                path = str(document.path.relative_to(project.root))
                row = QTreeWidgetItem([document.name, path])
                row.setToolTip(1, str(document.path))
                row.setData(0, Qt.UserRole, document)
                self.editors.addTopLevelItem(row)
            for path, message in project.errors.items():
                row = QTreeWidgetItem([path.name, "Could not read"])
                row.setToolTip(0, message)
                row.setToolTip(1, message)
                row.setData(0, Qt.UserRole, path)
                self.editors.addTopLevelItem(row)
            for output in sorted(project.outputs.values(), key=lambda entry: -entry.modified):
                self._add_file(self.outputs, output, project.root)
            for reference in sorted(project.inputs.values(), key=lambda entry: entry.status == "Local"):
                self._add_file(self.inputs, reference, project.root)
        for index, name in enumerate(("Editors", "Outputs", "References")):
            table = self.tabs.widget(index)
            self.tabs.setTabText(index, f"{name} ({table.topLevelItemCount()})")
            table.setCurrentItem(table.topLevelItem(0))
        self._update_buttons()

    def _add_file(self, table, entry, root):
        path = entry.path
        label = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
        columns = [label]
        if table is self.outputs:
            columns.append(datetime.fromtimestamp(entry.modified).strftime("%Y-%m-%d %H:%M") if entry.modified else "")
        row = QTreeWidgetItem([*columns, entry.status])
        row.setData(0, Qt.UserRole, entry)
        row.setToolTip(0, str(path))
        table.addTopLevelItem(row)

    def _selected(self):
        item = self.tabs.currentWidget().currentItem()
        return item.data(0, Qt.UserRole) if item else None

    def _update_buttons(self, *_):
        selected = self._selected()
        editor = isinstance(selected, ProjectDocument)
        self.open_button.setText("Open Editor" if editor else "Open File")
        self.open_button.setEnabled(editor or (isinstance(selected, ProjectFile)
                                               and selected.status in ("Local", "External")))
        self.reveal_button.setEnabled(bool(selected))

    def _open(self, *_):
        selected = self._selected()
        if not self.open_button.isEnabled():
            return
        if isinstance(selected, ProjectDocument):
            try:
                if not selected.path.is_file():
                    raise FileNotFoundError(f"Project document is missing: {selected.path}")
                launch_app(selected.command, *selected.arguments)
                self.statusBar().showMessage(f"Opening {selected.name}…")
            except (OSError, RuntimeError) as exc:
                self.statusBar().showMessage(str(exc))
        else:
            self._open_path(selected.path)

    def _open_folder(self):
        self._open_path(self._folder().root)

    def _reveal(self):
        selected = self._selected()
        path = selected.path if isinstance(selected, (ProjectDocument, ProjectFile)) else selected
        self._open_path(path.parent)

    def _open_path(self, path):
        if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.statusBar().showMessage(f"Could not open {path}")

    def closeEvent(self, event):
        """Allow a running scan to finish before releasing the worker."""
        if self.worker is not None:
            self._closing = True
            event.ignore()
            return
        super().closeEvent(event)


def main():
    """Start the desktop Project Browser."""
    app = QApplication(sys.argv)
    app.setApplicationName("Venice.ai Project Browser")
    window = ProjectBrowserWindow()
    window.show()
    return app.exec()
