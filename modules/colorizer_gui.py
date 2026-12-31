"""Preview typed text and convert queued documents to dictionary-highlighted HTML."""

from collections import deque
from pathlib import Path

from PySide6.QtCore import QLockFile, QSettings, QSignalBlocker, QThread, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from modules.colorizer_project import ColorizerProject, ReportStyle, colorize_document, save_draft
from modules.dictionary_menu import DictionaryMenu
from modules.document_queue import stored_path
from modules.suite_storage import project_directory
from modules.qt_menus import RecentProjects, add_about_menu, add_full_screen_menu, add_quit_action, choose_project_name
from modules.qt_theme import add_theme_menu
from modules.qt_window import fit_window_to_available_screen


TEXT_FILTER = "Plain text (*.txt)"
MARKDOWN_FILTER = "Markdown (*.md)"


class ColorizerWorker(QThread):
    """Render one document off the GUI thread, leaving queue updates to the window."""

    def __init__(self, job, groups, frequencies, parent, *, style=ReportStyle()):
        super().__init__(parent)
        self.job = job
        self.groups = groups
        self.frequencies = frequencies
        self.style = style
        self.error = ""

    def run(self):
        """Render the report or retain the error for the failed queue row."""
        try:
            self.job.render(self.groups, include_frequencies=self.frequencies, style=self.style)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class ColorizerWindow(QMainWindow):
    """Colorize typed passages, manage project queues and view HTML reports."""

    def __init__(self):
        super().__init__()
        self.settings = QSettings("VeniceAI", "TextColorizer")
        self.project = None
        self.project_path = None
        self._lock = None
        self._worker = None
        self._pending = deque()
        self._groups = None
        self._preview_input = None
        self._dirty = False
        self.setWindowTitle("Venice AI Text Colorizer")
        self.resize(960, 580)
        menu = self.menuBar().addMenu("&File")
        self.new_action = menu.addAction("&New Project…", self.new_project, QKeySequence.New)
        self.open_action = menu.addAction("&Open Project…", self.open_project, QKeySequence.Open)
        self.save_action = menu.addAction("&Save Project", self.save_project, QKeySequence.Save)
        add_quit_action(self, menu)
        self.recent_projects = RecentProjects(
            self.file_menu, self.settings, self.open_action, self.open_project, kind="venice-colorizer"
        )
        add_theme_menu(self, self.settings)
        self.dictionary_menu = DictionaryMenu(self, project_selection=True)
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Text Colorizer",
                       "Highlight typed text and local documents and view or export HTML reports.")
        self._build_layout()
        self.dictionary_menu.changed.connect(self._dictionary_changed)
        self._dictionary_changed()
        fit_window_to_available_screen(self)

    def _build_layout(self):
        container = QWidget()
        self.setCentralWidget(container)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(12)
        options = QHBoxLayout()
        options.addWidget(QLabel("Dictionary"))
        self.dictionary_button = QToolButton()
        self.dictionary_button.setPopupMode(QToolButton.InstantPopup)
        self.dictionary_button.setMenu(self.dictionary_menu.use_menu)
        options.addWidget(self.dictionary_button)
        self.frequencies = QCheckBox("Word frequency table")
        self.frequencies.setChecked(True)
        self.frequencies.toggled.connect(self._settings_changed)
        options.addWidget(self.frequencies)
        options.addStretch()
        layout.addLayout(options)

        appearance = QHBoxLayout()
        self.font_combo = QComboBox()
        self.font_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.font_combo.setMinimumContentsLength(18)
        self.font_combo.addItem("Default")
        for family in QFontDatabase.families():
            self.font_combo.addItem(family, family)
        self.font_size = QSpinBox()
        self.font_size.setRange(0, 144)
        self.font_size.setSpecialValueText("Default")
        self.font_size.setSuffix(" pt")
        self.background_combo = QComboBox()
        self.background_combo.addItem("Light", "light")
        self.background_combo.addItem("Dark", "dark")
        for label, widget in (("Font", self.font_combo), ("Size", self.font_size),
                              ("Background", self.background_combo)):
            caption = QLabel(label)
            caption.setBuddy(widget)
            appearance.addWidget(caption)
            appearance.addWidget(widget)
        appearance.addStretch()
        layout.addLayout(appearance)
        self.font_combo.currentIndexChanged.connect(self._settings_changed)
        self.font_size.valueChanged.connect(self._settings_changed)
        self.background_combo.currentIndexChanged.connect(self._settings_changed)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.text_tab = QWidget()
        text_layout = QVBoxLayout(self.text_tab)
        controls = QHBoxLayout()
        self.input_format = QComboBox()
        self.input_format.addItem("Plain text", "text")
        self.input_format.addItem("Markdown (.md)", "markdown")
        format_label = QLabel("Input format")
        format_label.setBuddy(self.input_format)
        controls.addWidget(format_label)
        controls.addWidget(self.input_format)
        controls.addStretch()
        self.save_text_button = QPushButton("Save Text…", clicked=self.save_text)
        controls.addWidget(self.save_text_button)
        self.colorize_button = QPushButton("Colorize Text", clicked=self.colorize_input)
        controls.addWidget(self.colorize_button)
        text_layout.addLayout(controls)
        self.text_input = QPlainTextEdit()
        self.text_input.setPlaceholderText("Type or paste text to colorize.")
        self.text_input.setAccessibleName("Text to colorize")
        self.text_input.textChanged.connect(self._update_text_buttons)
        text_layout.addWidget(self.text_input)
        self.tabs.addTab(self.text_tab, "Text")

        self.queue_tab = QWidget()
        self._build_queue()
        self.tabs.addTab(self.queue_tab, "Queue")
        self.preview = QTextBrowser()
        self.preview.setOpenLinks(False)
        self.preview.setPlaceholderText("Colorize text or choose View colorized text on a completed queue item.")
        self.tabs.addTab(self.preview, "HTML")

    def _build_queue(self):
        layout = QVBoxLayout(self.queue_tab)
        self.project_label = QLabel("Create or open a project to add documents.")
        self.project_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.project_label)
        imports = QHBoxLayout()
        self.add_button = QPushButton("Add Files…", clicked=self.choose_files)
        self.directory_button = QPushButton("Add Directory…", clicked=self.choose_directory)
        imports.addWidget(self.add_button)
        imports.addWidget(self.directory_button)
        imports.addStretch()
        layout.addLayout(imports)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Source", "HTML output", "Status", "Details"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 180)
        self.table.setColumnWidth(2, 100)
        self.table.itemSelectionChanged.connect(self._update_controls)
        self.table.cellDoubleClicked.connect(self._open_report)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.queue_menu)
        layout.addWidget(self.table)

        actions = QHBoxLayout()
        self.remove_button = QPushButton("Remove", clicked=self._remove)
        self.requeue_button = QPushButton("Requeue", clicked=self._requeue)
        self.report_button = QPushButton("Open HTML", clicked=self._open_report)
        self.output_button = QPushButton("Open Output Directory", clicked=self._open_output)
        for button in (self.remove_button, self.requeue_button, self.report_button, self.output_button):
            actions.addWidget(button)
        actions.addStretch()
        self.progress = QProgressBar()
        self.progress.hide()
        actions.addWidget(self.progress)
        self.stop_button = QPushButton("Stop", clicked=self._stop)
        self.start_button = QPushButton("Convert Queue", clicked=self.start_conversion)
        self.regenerate_button = QPushButton("Regenerate All", clicked=lambda: self.start_conversion(regenerate=True))
        self.regenerate_button.setToolTip("Rescan folders and rebuild every HTML report with the current settings.")
        actions.addWidget(self.stop_button)
        actions.addWidget(self.start_button)
        actions.addWidget(self.regenerate_button)
        layout.addLayout(actions)

    def new_project(self):
        """Create a project in a named folder and select the shared default dictionary."""
        name, accepted = choose_project_name(self, "New Project")
        if not accepted or (self._dirty and not self.save_project()):
            return
        try:
            project, path = ColorizerProject.create(project_directory(create=True), name, copy_sources=True)
            self._activate(project, path, new=True)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "New Project", str(exc))

    def open_project(self, *, path=None):
        """Open a saved queue without running it."""
        if path is None:
            filename, _ = QFileDialog.getOpenFileName(
                self, "Open Text Colorizer Project", str(project_directory()),
                "Text Colorizer projects (*.venice-colorizer-project.json);;JSON files (*.json)")
        else:
            filename = str(path)
        if not filename or (self._dirty and not self.save_project()):
            return
        try:
            path = Path(filename).resolve(strict=True)
            if path != self.project_path:
                self._activate(ColorizerProject.load(path), path)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.critical(self, "Open Project", str(exc))

    def _activate(self, project, path, *, new=False):
        lock = QLockFile(str(path) + ".lock")
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise OSError("This project is already open or its folder is read-only.")
        if self._lock:
            self._lock.unlock()
        self._lock = lock
        self.project = project
        self.project_path = path
        self._preview_input = None
        self.preview.clear()
        self.tabs.setCurrentWidget(self.queue_tab)
        self.project_label.setText(f"{path.parent.name}    •    {project.output_dir}")
        self._groups = None
        with QSignalBlocker(self.frequencies), QSignalBlocker(self.font_combo), \
                QSignalBlocker(self.font_size), QSignalBlocker(self.background_combo):
            self.frequencies.setChecked(project.include_frequencies)
            family = project.style.font_family
            if family and self.font_combo.findData(family) < 0:
                self.font_combo.addItem(family, family)
            self.font_combo.setCurrentIndex(self.font_combo.findData(family) if family else 0)
            self.font_size.setValue(project.style.font_size or 0)
            self.background_combo.setCurrentIndex(self.background_combo.findData(project.style.background))
        self.dictionary_menu.set_project_dictionary(None if new else project.dictionary_uuid)
        self.recent_projects.remember(path)

    def save_project(self):
        """Save the current queue, retaining unsaved changes in memory on failure."""
        self._dirty = True
        try:
            self.project.save(self.project_path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Save Project", str(exc))
            return False
        self._dirty = False
        return True

    def _dictionary_changed(self):
        entry = self.dictionary_menu.active
        self.dictionary_button.setText(entry.name if entry else "Choose dictionary…")
        self._settings_changed()

    def _report_style(self):
        return ReportStyle(self.font_combo.currentData(), self.font_size.value() or None,
                           self.background_combo.currentData())

    def _settings_changed(self):
        entry = self.dictionary_menu.active
        # A pending dictionary notification can arrive after the project lock is released.
        if self.project and self._lock and not self._worker:
            rules_changed = False
            if entry:
                groups = self.dictionary_menu.groups
                rules_changed = self._groups is not None and groups != self._groups
                self._groups = groups
            self.project.configure(
                entry.uuid if entry else self.project.dictionary_uuid, self.frequencies.isChecked(),
                rules_changed=rules_changed, style=self._report_style(),
            )
            self._populate()
            self.save_project()
        self._update_controls()
        if self._preview_input is not None and entry and not self._worker:
            self._render_preview()

    def choose_files(self):
        """Append individually selected text, Markdown and HTML files."""
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add Files", str(self.project_path.parent),
            "Documents (*.md *.txt *.html *.htm);;All files (*)")
        if paths:
            self._add(self.project.add_files, paths)

    def choose_directory(self):
        """Append documents found recursively in the selected folder."""
        directory = QFileDialog.getExistingDirectory(self, "Add Directory", str(self.project_path.parent))
        if directory:
            self._add(self.project.add_directory, directory)

    def _add(self, add, paths):
        try:
            count = add(paths)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Add Documents", str(exc))
            return
        self._populate()
        self.save_project()
        self.statusBar().showMessage(f"Added {count} documents. {len(self.project.jobs)} in project.")

    def _populate(self):
        self.table.setRowCount(len(self.project.jobs))
        for row in range(len(self.project.jobs)):
            self._update_row(row)
        self._update_controls()

    def _update_row(self, row):
        job = self.project.jobs[row]
        status = job.status.capitalize()
        if not job.source.is_file() and job.status != "done":
            status = "Missing file"
        source = stored_path(job.source, self.project_path.parent)
        for column, text in enumerate((source, job.output.name, status, job.error)):
            item = QTableWidgetItem(text)
            item.setToolTip((str(job.source), str(job.output), status, job.error)[column])
            self.table.setItem(row, column, item)

    def _selected_rows(self):
        return [index.row() for index in self.table.selectionModel().selectedRows()]

    def _update_text_buttons(self):
        has_text = bool(self.text_input.toPlainText().strip())
        self.save_text_button.setEnabled(has_text)
        self.colorize_button.setEnabled(
            has_text and self._worker is None and self.dictionary_menu.active is not None
        )

    def _update_controls(self):
        idle = self._worker is None
        ready = idle and self.project is not None
        selected = self._selected_rows()
        self.new_action.setEnabled(idle)
        self.open_action.setEnabled(idle)
        self.save_action.setEnabled(ready)
        self.dictionary_menu.setEnabled(idle)
        self.dictionary_button.setEnabled(idle)
        self.frequencies.setEnabled(idle)
        self.font_combo.setEnabled(idle)
        self.font_size.setEnabled(idle)
        self.background_combo.setEnabled(idle)
        self._update_text_buttons()
        self.add_button.setEnabled(ready)
        self.directory_button.setEnabled(ready)
        self.remove_button.setEnabled(ready and bool(selected))
        self.requeue_button.setEnabled(ready and bool(selected))
        self.report_button.setEnabled(len(selected) == 1 and self.project.jobs[selected[0]].output.is_file())
        self.output_button.setEnabled(self.project is not None)
        can_convert = ready and self.dictionary_menu.active is not None
        self.start_button.setEnabled(
            can_convert and (bool(self.project.directories) or any(job.status != "done" for job in self.project.jobs))
        )
        self.regenerate_button.setEnabled(can_convert and any(job.status == "done" for job in self.project.jobs))
        self.stop_button.setEnabled(not idle and bool(self._pending))

    def _remove(self):
        self._remove_rows(self._selected_rows())

    def _remove_rows(self, rows):
        if self._worker or not rows:
            return
        for row in sorted(rows, reverse=True):
            del self.project.jobs[row]
            self.table.removeRow(row)
        self.save_project()
        self._update_controls()

    def queue_menu(self, point):
        """Offer actions for the clicked row independent of the current selection."""
        row = self.table.indexAt(point).row()
        if row < 0:
            return
        job = self.project.jobs[row]
        menu = QMenu(self.table)
        remove = menu.addAction("Remove from queue")
        remove.setEnabled(self._worker is None)
        if job.status == "done" and job.output.is_file():
            menu.addAction("View colorized text", lambda: self.view_report(job.output))
        action = menu.exec(self.table.viewport().mapToGlobal(point))
        menu.deleteLater()
        if action is remove:
            self._remove_rows([row])

    def save_text(self):
        """Save the unrendered passage independently of the project and its queue."""
        if not self.save_text_button.isEnabled():
            return
        markdown = self.input_format.currentData() == "markdown"
        default_filter = MARKDOWN_FILTER if markdown else TEXT_FILTER
        directory = self.project_path.parent if self.project_path else project_directory()
        filename, selected = QFileDialog.getSaveFileName(
            self, "Save Text", str(directory / "draft"), f"{TEXT_FILTER};;{MARKDOWN_FILTER}",
            default_filter, QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".md" if (selected or default_filter) == MARKDOWN_FILTER else ".txt")
        # Confirm the final path, including an extension added after the dialog closes.
        overwrite = path.is_file()
        if overwrite and QMessageBox.question(
            self, "Replace file?", f"Replace the existing file?\n{path}",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        try:
            save_draft(path, self.text_input.toPlainText(), overwrite=overwrite)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save Text", str(exc))
            return
        self.statusBar().showMessage(f"Saved {path}", 5000)

    def colorize_input(self):
        """Preview the entered text with the active dictionary without creating a queue entry."""
        if not self.colorize_button.isEnabled():
            return
        self._preview_input = (self.text_input.toPlainText(), self.input_format.currentData() == "markdown")
        if self._render_preview():
            self.tabs.setCurrentWidget(self.preview)

    def _render_preview(self):
        text, markdown = self._preview_input
        try:
            report = colorize_document(
                "", text, self.dictionary_menu.groups, markdown=markdown,
                include_frequencies=self.frequencies.isChecked(), style=self._report_style(),
            )
        except (ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Colorize Text", str(exc))
            return False
        self.preview.setHtml(report)
        return True

    def view_report(self, path):
        """Display a saved HTML report without regenerating it or changing the queue."""
        try:
            report = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            QMessageBox.warning(self, "View colorized text", str(exc))
            return
        self._preview_input = None
        self.preview.setHtml(report)
        self.tabs.setCurrentWidget(self.preview)

    def _requeue(self):
        for row in self._selected_rows():
            self.project.jobs[row].requeue()
            self._update_row(row)
        self.save_project()
        self._update_controls()

    def _open_report(self):
        rows = self._selected_rows()
        if len(rows) == 1:
            path = self.project.jobs[rows[0]].output
            if path.is_file():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_output(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.output_dir)))

    def start_conversion(self, *, regenerate=False):
        """Process pending reports or regenerate the entire queue with the current dictionary."""
        button = self.regenerate_button if regenerate else self.start_button
        if not button.isEnabled():
            return
        try:
            new_files = self.project.rescan_directories()
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Directory scan failed", str(exc))
            return
        if regenerate:
            for job in self.project.jobs:
                job.requeue()
        if regenerate or new_files:
            self._populate()
        self._pending = deque(row for row, job in enumerate(self.project.jobs) if job.status != "done")
        if not self._pending:
            self.statusBar().showMessage("No new documents found.")
            return
        if not self.save_project():
            return
        self.progress.setRange(0, len(self._pending))
        self.progress.setValue(0)
        self.progress.show()
        self._start_next()

    def _start_next(self):
        self._row = self._pending.popleft()
        job = self.project.jobs[self._row]
        job.status = "running"
        job.error = ""
        self._worker = ColorizerWorker(job, self._groups, self.project.include_frequencies, self,
                                       style=self.project.style)
        self._worker.finished.connect(self._finished)
        self._update_row(self._row)
        self._update_controls()
        self.statusBar().showMessage(f"Converting {job.source.name}")
        self._worker.start()

    def _stop(self):
        self._pending.clear()
        self.stop_button.setEnabled(False)
        self.statusBar().showMessage("Stopping after the current document.")

    def _finished(self):
        job = self._worker.job
        job.error = self._worker.error
        job.status = "failed" if job.error else "done"
        self._worker.deleteLater()
        self._update_row(self._row)
        self.progress.setValue(self.progress.value() + 1)
        if self.save_project() and self._pending:
            self._start_next()
            return
        self._pending.clear()
        self._worker = None
        self.progress.hide()
        if self._groups != self.dictionary_menu.groups:
            self._settings_changed()
        self._update_controls()
        done = sum(job.status == "done" for job in self.project.jobs)
        failed = sum(job.status == "failed" for job in self.project.jobs)
        queued = len(self.project.jobs) - done - failed
        self.statusBar().showMessage(f"{done} completed, {failed} failed, {queued} queued.")

    def closeEvent(self, event):
        """Keep the window open while a report is being written or a save needs retrying."""
        if self._worker:
            self._stop()
            event.ignore()
            return
        if self._dirty and not self.save_project():
            event.ignore()
            return
        if self._lock:
            self._lock.unlock()
            self._lock = None
        super().closeEvent(event)
