"""Directory queue and review panel for the Image to Text desktop application."""

from collections import defaultdict
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QFile, QElapsedTimer, QSignalBlocker, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from modules.image_catalog import (
    DATABASE_NAME, CatalogSuggestion, apply_catalog, catalog_image_file, read_catalog, scan_directory,
    suggest_image, unique_suggestion,
)
from modules.qt_worker import RequestWorker
from modules.image_edit_gui import ImagePreview
from modules.image_to_text import load_image


_INCLUDE_COLUMN = 0
_DELETE_COLUMN = 5


@dataclass
class _QueueImage:
    source: Path
    suggestion: CatalogSuggestion | None = None
    error: str = ""
    applied: bool = False
    analyzing: bool = False
    original_name: str = ""

    @property
    def path(self):
        """Return the image's current on-disk path, including an approved rename."""
        return self.source.with_name(self.suggestion.filename) if self.applied else self.source


def _scan_queue(directory):
    root = Path(directory).expanduser().resolve(strict=True)
    database = root / DATABASE_NAME
    if database.is_symlink() or (database.exists() and not database.is_file()):
        raise ValueError(f"Cannot use database path: {database}")
    records = {}
    if database.exists():
        _, saved = read_catalog(database)
        records = {record.image_path: record for record in saved}

    # Only paths found by the recursive scan can enter the queue. Missing files
    # and excluded project trees may still have records in the database.
    cataloged, new = [], []
    for path in scan_directory(root):
        record = records.get(path.relative_to(root).as_posix())
        if record is None:
            new.append(_QueueImage(path))
        else:
            suggestion = CatalogSuggestion(path, path.name, record.description, record.sha256, record.model)
            cataloged.append(_QueueImage(path, suggestion, applied=True, original_name=record.original_name))
    return root, cataloged + new


def _move_images_to_trash(directory, paths):
    failures = {}
    for index, path in paths.items():
        try:
            catalog_image_file(directory, path.relative_to(directory).as_posix())
            file = QFile(str(path))
            if not file.moveToTrash():
                raise OSError(file.errorString())
        except (OSError, ValueError) as exc:
            failures[index] = str(exc)
    return failures


class _SuggestionWorker(QThread):
    """Generate one suggestion at a time and signal the result for each queue row."""

    row_started = Signal(int)
    row_ready = Signal(int, object, str)
    completed = Signal()

    def __init__(self, directory, rows, occupied, generation, parent):
        super().__init__(parent)
        self.directory = directory
        self.rows = rows
        self.occupied = occupied
        self.generation = generation

    def run(self):
        """Continue through per-image request failures until the queue is finished or stopped."""
        scanned_folders = set()
        for index, source in self.rows:
            if self.isInterruptionRequested():
                break
            self.row_started.emit(index)
            try:
                catalog_image_file(self.directory, source.relative_to(self.directory).as_posix())
                occupied = self.occupied[source.parent]
                if source.parent not in scanned_folders:
                    occupied.update(path.name for path in source.parent.iterdir())
                    scanned_folders.add(source.parent)
                suggestion = unique_suggestion(suggest_image(source, **self.generation), occupied)
                occupied.add(suggestion.filename)
                self.row_ready.emit(index, suggestion, "")
            except Exception as exc:
                self.row_ready.emit(index, None, str(exc))
        self.completed.emit()


class ImageCatalogWidget(QWidget):
    """Scan a directory tree, generate suggestions in order, and review before applying."""

    busy_changed = Signal()
    selected_entry_changed = Signal()
    applied = Signal(object)
    trashed = Signal(object)

    def __init__(self, settings, generation_settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.generation_settings = generation_settings
        self.directory = None
        self.rows = []
        self.worker = None
        self._scan_rows = ()
        self._populate_timer = QTimer(self)
        self._populate_timer.setInterval(1)
        self._populate_timer.timeout.connect(self._populate_rows)
        self._generation_timer = QTimer(self)
        self._generation_timer.setInterval(1000)
        self._generation_timer.timeout.connect(self._update_generation_status)
        self._generation_elapsed = QElapsedTimer()
        self._active_index = None
        self._generation_completed = 0
        self._generation_ready_count = 0
        self._generation_failed_count = 0
        self._available = True
        self._has_key = False
        self.directory_label = QLabel("Choose a directory of images.")
        self.directory_label.setTextFormat(Qt.TextFormat.PlainText)
        self.directory_label.setWordWrap(True)
        self.scan_button = QPushButton("Scan Directory…")
        self.additional_instructions = QPlainTextEdit()
        self.additional_instructions.setAccessibleName("Additional instructions")
        self.additional_instructions.setPlaceholderText("Optional guidance for the filename or description")
        self.additional_instructions.setMaximumHeight(64)
        self.generate_button = QPushButton("Generate Suggestions")
        self.stop_button = QPushButton("Stop After Current")
        self.apply_button = QPushButton("Approve && Apply…")
        self.unselect_failed_action = QAction("Unselect failed items", self)
        self.unselect_failed_action.triggered.connect(self._unselect_failed)
        self.delete_selected_action = QAction("Delete selected items", self)
        self.delete_selected_action.triggered.connect(self._delete_selected)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Include", "Original path", "Suggested filename", "Description", "Status", "Delete"])
        self.table.horizontalHeaderItem(_DELETE_COLUMN).setToolTip(
            "Mark images to move to Trash using Edit → Delete selected items.")
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(_INCLUDE_COLUMN, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(_DELETE_COLUMN, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(1, 190)
        self.table.setColumnWidth(2, 210)
        self.table.verticalHeader().hide()
        self.preview = ImagePreview("Select an image in the queue.")
        self.filename_edit = QLineEdit()
        self.filename_edit.setAccessibleName("Suggested filename")
        self.fingerprint_edit = QLineEdit()
        self.fingerprint_edit.setAccessibleName("SHA-256 fingerprint")
        self.fingerprint_edit.setReadOnly(True)
        self.fingerprint_edit.setToolTip("SHA-256 digest of the original image bytes.")
        self.description_edit = QPlainTextEdit()
        self.description_edit.setAccessibleName("Suggested description")
        self.detail_label = QLabel()
        self.detail_label.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_label.setWordWrap(True)
        self.status = QLabel("Scan a directory and its subdirectories for PNG, JPEG, and WebP images.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        directory_row = QHBoxLayout()
        directory_row.addWidget(self.directory_label, 1)
        directory_row.addWidget(self.scan_button)
        layout.addLayout(directory_row)
        instructions = QFormLayout()
        instructions.addRow("Additional instructions", self.additional_instructions)
        layout.addLayout(instructions)
        actions = QHBoxLayout()
        actions.addWidget(self.generate_button)
        actions.addWidget(self.stop_button)
        actions.addStretch()
        actions.addWidget(self.apply_button)
        layout.addLayout(actions)
        panels = QSplitter(Qt.Orientation.Vertical)
        panels.addWidget(self.table)
        details = QSplitter()
        details.addWidget(self.preview)
        editor = QWidget()
        form = QFormLayout(editor)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow(self.detail_label)
        form.addRow("Suggested filename", self.filename_edit)
        form.addRow("SHA-256 fingerprint", self.fingerprint_edit)
        form.addRow("Description", self.description_edit)
        details.addWidget(editor)
        details.setSizes([320, 640])
        panels.addWidget(details)
        panels.setSizes([260, 300])
        panels.setChildrenCollapsible(False)
        layout.addWidget(panels, 1)
        layout.addWidget(self.status)

        self.scan_button.clicked.connect(self.choose_directory)
        self.generate_button.clicked.connect(self._generate)
        self.stop_button.clicked.connect(self._stop)
        self.apply_button.clicked.connect(self._apply)
        self.table.currentCellChanged.connect(self._selection_changed)
        self.table.itemSelectionChanged.connect(self.selected_entry_changed)
        self.table.itemChanged.connect(self._update_controls)
        self.table.customContextMenuRequested.connect(self._row_context_menu)
        self.filename_edit.textChanged.connect(self._edit_suggestion)
        self.description_edit.textChanged.connect(self._edit_suggestion)
        self._update_controls()

    @property
    def busy(self):
        """Indicate whether scanning, generation, applying, or trashing is in progress."""
        return self.worker is not None or self._populate_timer.isActive()

    @property
    def selected_saved_entry(self):
        """Return the selected approved description and current file path, or None."""
        index = self.table.currentRow()
        if not 0 <= index < len(self.rows) or not self.table.item(index, 1).isSelected():
            return None
        row = self.rows[index]
        if row.applied and row.suggestion.description.strip():
            return replace(row.suggestion, source=row.path)
        return None

    def set_available(self, available, has_key):
        """Synchronize the panel with the main window's shared request controls."""
        self._available = available
        self._has_key = has_key
        self._update_controls()

    def choose_directory(self):
        """Open the directory picker and replace the queue after a successful scan."""
        directory = QFileDialog.getExistingDirectory(self, "Scan Image Directory",
                                                      self.settings.value("paths/catalog", "", str))
        if not directory or not self.confirm_discard():
            return
        self.scan(directory)

    def confirm_discard(self):
        """Confirm before leaving a queue containing unapplied suggestions."""
        return not any(row.suggestion and not row.applied for row in self.rows) or QMessageBox.question(
            self, "Unapplied suggestions", "Discard the unapplied directory catalog suggestions?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def scan(self, directory):
        """Start a background scan, replacing the queue after successful discovery."""
        if self.busy or not self._available:
            return
        self.worker = RequestWorker(partial(_scan_queue, directory), self)
        self.worker.result_ready.connect(self._scan_ready)
        self.worker.failed.connect(self._scan_failed)
        self.worker.finished.connect(self._finished)
        self.status.setText(f"Scanning directory: {directory}…")
        self._start_worker()

    def _scan_ready(self, result):
        self.directory, self._scan_rows = result
        self.settings.setValue("paths/catalog", str(self.directory))
        self.directory_label.setText(str(self.directory))
        self.rows = []
        with QSignalBlocker(self.table):
            self.table.setRowCount(0)
        self.status.setText(f"Loading {len(self._scan_rows)} image(s)…")
        self._populate_timer.start()
        self._selection_changed()

    def _populate_rows(self):
        # Build the table in small batches so Qt can repaint and process input
        # between batches, even when the directory contains many images.
        start = len(self.rows)
        total = len(self._scan_rows)
        end = min(start + 100, total)
        self.rows.extend(self._scan_rows[start:end])
        with QSignalBlocker(self.table):
            self.table.setRowCount(end)
            for index in range(start, end):
                for column in (_INCLUDE_COLUMN, _DELETE_COLUMN):
                    item = QTableWidgetItem()
                    item.setCheckState(Qt.CheckState.Checked if column == _INCLUDE_COLUMN else Qt.CheckState.Unchecked)
                    self.table.setItem(index, column, item)
                self._render_row(index)
        if end < total:
            self.status.setText(f"Loaded {end} of {total} image(s)…")
            return
        self._populate_timer.stop()
        self._scan_rows = ()
        if self.rows:
            with QSignalBlocker(self.table):
                self.table.selectRow(0)
        self._selection_changed()
        saved = sum(row.applied for row in self.rows)
        self.status.setText(f"{saved} saved · {total - saved} queued · {total} total.")
        self._update_controls()
        self.busy_changed.emit()

    def _scan_failed(self, error):
        self.status.setText(f"Could not scan directory: {error}")

    def _relative(self, path):
        return path.relative_to(self.directory).as_posix()

    def _render_row(self, index):
        row = self.rows[index]
        suggestion = row.suggestion
        if row.analyzing:
            state = "Analyzing…"
        else:
            state = "Saved" if row.applied else "Ready" if suggestion else "Failed" if row.error else "Queued"
        original = self._relative(row.source)
        if row.original_name:
            # The database's original name is display text only. File operations use the scanned path.
            original = original[:-len(row.source.name)] + row.original_name
        with QSignalBlocker(self.table):
            for column, value in enumerate((original, suggestion.filename if suggestion else "",
                                            suggestion.description if suggestion else "", state), 1):
                item = QTableWidgetItem(value)
                item.setToolTip(row.error if column == 4 and row.error else value)
                self.table.setItem(index, column, item)
            if row.applied:
                item = self.table.item(index, _INCLUDE_COLUMN)
                item.setCheckState(Qt.CheckState.Unchecked)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)

    def _included(self):
        return [index for index, row in enumerate(self.rows)
                if not row.applied and self.table.item(index, _INCLUDE_COLUMN).checkState() == Qt.CheckState.Checked]

    def _unselect_failed(self):
        with QSignalBlocker(self.table):
            for index in self._included():
                if self.rows[index].error:
                    self.table.item(index, _INCLUDE_COLUMN).setCheckState(Qt.CheckState.Unchecked)
        self._update_controls()

    def _delete_selected(self):
        indices = [index for index in range(len(self.rows))
                   if self.table.item(index, _DELETE_COLUMN).checkState() == Qt.CheckState.Checked]
        self._trash_rows(indices)

    def _selection_changed(self, *_args):
        index = self.table.currentRow()
        row = self.rows[index] if 0 <= index < len(self.rows) else None
        self.preview.set_image(None)
        self.detail_label.setText((row.error or self._relative(row.source)) if row else "")
        if row:
            path = row.path
            try:
                self.preview.set_image(load_image(catalog_image_file(self.directory, self._relative(path))))
            except (OSError, ValueError) as exc:
                self.detail_label.setText(f"Could not preview {path.name}: {exc}")
        self._show_suggestion(row)
        self._update_controls()

    def _row_context_menu(self, position):
        index = self.table.indexAt(position).row()
        if not 0 <= index < len(self.rows):
            return
        self.table.setCurrentCell(index, 1)
        menu = QMenu(self.table)
        open_action = menu.addAction("Open in Image Viewer")
        trash_action = menu.addAction("Move to Trash…")
        trash_action.setEnabled(self._available and not self.busy)
        selected = menu.exec(self.table.viewport().mapToGlobal(position))
        menu.deleteLater()
        if selected is open_action:
            self._open_in_viewer(self.rows[index].path)
        elif selected is trash_action:
            self._trash_rows([index])

    def _open_in_viewer(self, path):
        try:
            catalog_image_file(self.directory, self._relative(path))
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                raise OSError(f"Could not open {path.name} in the default image viewer.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Open in Image Viewer", str(exc))

    def _trash_rows(self, indices):
        if self.busy or not self._available or not indices:
            return
        paths = {index: self.rows[index].path for index in indices}
        names = [self._relative(path) for path in paths.values()]
        message = f"Move {len(paths)} image(s) to the system Trash?\n\n" + "\n".join(names[:8])
        if len(names) > 8:
            message += f"\n… and {len(names) - 8} more."
        if any(self.rows[index].suggestion and not self.rows[index].applied for index in indices):
            message += "\n\nUnapplied suggestions for moved images will be discarded."
        if QMessageBox.question(self, "Move to Trash", message,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.worker = RequestWorker(partial(_move_images_to_trash, self.directory, paths), self)
        self.worker.result_ready.connect(partial(self._trash_completed, paths))
        self.worker.failed.connect(self._trash_failed)
        self.worker.finished.connect(self._finished)
        self.status.setText(f"Moving {len(paths)} image(s) to Trash…")
        self._start_worker()

    def _trash_completed(self, paths, failures):
        moved = [index for index in paths if index not in failures]
        with QSignalBlocker(self.table):
            for index in reversed(moved):
                self.rows.pop(index)
                self.table.removeRow(index)
            if moved and self.rows and self.table.currentRow() < 0:
                self.table.setCurrentCell(min(moved[0], len(self.rows) - 1), 1)
        self._selection_changed()
        for index in moved:
            self.trashed.emit(paths[index])
        message = f"Moved {len(moved)} image(s) to Trash. {len(self.rows)} image(s) in the queue."
        if failures:
            index = next(iter(failures))
            message += (f" Could not move image to Trash ({len(failures)} failed): "
                        f"{self._relative(paths[index])} — {failures[index]}")
        self.status.setText(message)

    def _trash_failed(self, error):
        self.status.setText(f"Could not move image to Trash: {error}")

    def _show_suggestion(self, row):
        suggestion = row.suggestion if row else None
        with QSignalBlocker(self.filename_edit), QSignalBlocker(self.description_edit):
            self.filename_edit.setText(suggestion.filename if suggestion else "")
            self.description_edit.setPlainText(suggestion.description if suggestion else "")
        self.fingerprint_edit.setText(suggestion.sha256 if suggestion else "")

    def _edit_suggestion(self, *_args):
        index = self.table.currentRow()
        if 0 <= index < len(self.rows) and self.rows[index].suggestion and not self.rows[index].applied:
            row = self.rows[index]
            row.suggestion = replace(row.suggestion, filename=self.filename_edit.text(),
                                     description=self.description_edit.toPlainText())
            self._render_row(index)
            self._update_controls()

    def _update_controls(self, *_args):
        idle = self._available and not self.busy
        generating = isinstance(self.worker, _SuggestionWorker)
        included = self._included() if idle else []
        self.scan_button.setEnabled(idle)
        self.additional_instructions.setReadOnly(not idle)
        self.table.setEnabled(idle or generating)
        self.unselect_failed_action.setEnabled(any(self.rows[i].error for i in included))
        self.delete_selected_action.setEnabled(idle and any(
            self.table.item(i, _DELETE_COLUMN).checkState() == Qt.CheckState.Checked for i in range(len(self.rows))))
        self.generate_button.setEnabled(idle and self._has_key and any(not self.rows[i].suggestion for i in included))
        self.stop_button.setEnabled(generating and not self.worker.isInterruptionRequested())
        self.apply_button.setEnabled(idle and bool(included) and all(self.rows[i].suggestion for i in included))
        index = self.table.currentRow()
        editable = idle and 0 <= index < len(self.rows) and bool(self.rows[index].suggestion) and not self.rows[index].applied
        self.filename_edit.setReadOnly(not editable)
        self.description_edit.setReadOnly(not editable)

    def _generate(self):
        rows = [(index, self.rows[index].source) for index in self._included() if not self.rows[index].suggestion]
        occupied = defaultdict(set)
        for row in self.rows:
            if row.suggestion:
                occupied[row.source.parent].add(row.suggestion.filename)
        generation = {
            **self.generation_settings(),
            "additional_instructions": self.additional_instructions.toPlainText(),
        }
        self.worker = _SuggestionWorker(self.directory, rows, occupied, generation, self)
        self._active_index = None
        self._generation_completed = 0
        self._generation_ready_count = sum(row.suggestion is not None and not row.applied for row in self.rows)
        self._generation_failed_count = sum(bool(row.error) for row in self.rows)
        self.worker.row_started.connect(self._row_started)
        self.worker.row_ready.connect(self._row_ready)
        self.worker.completed.connect(self._generation_finished)
        self.worker.finished.connect(self._finished)
        self._set_checkable(False)
        self._generation_elapsed.start()
        self._generation_timer.start()
        self._update_generation_status()
        self._start_worker()

    def _set_checkable(self, checkable):
        # Keep row selection available during generation while freezing both checkboxes.
        with QSignalBlocker(self.table):
            for index, row in enumerate(self.rows):
                for column in (_INCLUDE_COLUMN, _DELETE_COLUMN):
                    item = self.table.item(index, column)
                    flags = item.flags() & ~(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                    if checkable:
                        flags |= Qt.ItemFlag.ItemIsEnabled
                    if checkable and (column == _DELETE_COLUMN or not row.applied):
                        flags |= Qt.ItemFlag.ItemIsUserCheckable
                    item.setFlags(flags)

    def _row_started(self, index):
        row = self.rows[index]
        if row.error:
            self._generation_failed_count -= 1
        row.analyzing = True
        row.error = ""
        self._active_index = index
        self._generation_elapsed.restart()
        self._render_row(index)
        if index == self.table.currentRow():
            self.detail_label.setText(self._relative(row.source))
        self._update_generation_status()

    def _row_ready(self, index, suggestion, error):
        row = self.rows[index]
        row.analyzing = False
        row.suggestion, row.error = suggestion, error
        self._active_index = None
        self._generation_completed += 1
        self._generation_ready_count += int(suggestion is not None)
        self._generation_failed_count += int(bool(error))
        self._render_row(index)
        if index == self.table.currentRow():
            self.detail_label.setText(error or self._relative(row.source))
            self._show_suggestion(row)
        self._update_generation_status()

    def _update_generation_status(self):
        if not isinstance(self.worker, _SuggestionWorker):
            return
        total = len(self.worker.rows)
        elapsed = self._generation_elapsed.elapsed() // 1000
        if self._active_index is not None:
            source = self.rows[self._active_index].source
            activity = f"Analyzing {self._generation_completed + 1} of {total}: {self._relative(source)} ({elapsed}s elapsed)"
        elif self._generation_completed:
            activity = f"Analyzed {self._generation_completed} of {total} image(s)"
        else:
            activity = f"Preparing suggestions for {total} image(s) ({elapsed}s elapsed)"
        if self.worker.isInterruptionRequested():
            activity = f"Stopping after current request · {activity}"
        self.status.setText(f"{activity} · {self._generation_ready_count} ready · "
                            f"{self._generation_failed_count} failed · {len(self.rows)} total")

    def _stop(self):
        if isinstance(self.worker, _SuggestionWorker):
            self.worker.requestInterruption()
            self.stop_button.setEnabled(False)
            self._update_generation_status()

    def _generation_finished(self):
        self._generation_timer.stop()
        ready = sum(row.suggestion is not None and not row.applied for row in self.rows)
        failed = sum(bool(row.error) for row in self.rows)
        queued = sum(row.suggestion is None and not row.error for row in self.rows)
        message = f"{ready} ready for review · {failed} failed · {queued} queued."
        if any(not self.rows[index].suggestion for index in self._included()):
            message += " Retry unfinished included images or uncheck them before approval."
        self.status.setText(message)

    def _apply(self):
        indices = self._included()
        suggestions = [self.rows[index].suggestion for index in indices]
        if QMessageBox.question(self, "Approve image catalog",
                                f"Apply the reviewed filenames and store {len(suggestions)} description(s) in\n"
                                f"{self.directory / DATABASE_NAME}?",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.worker = RequestWorker(partial(apply_catalog, self.directory, suggestions), self)
        self.worker.result_ready.connect(partial(self._applied, indices))
        self.worker.failed.connect(self._apply_failed)
        self.worker.finished.connect(self._finished)
        self.status.setText("Applying approved filenames and saving descriptions…")
        self._start_worker()

    def _start_worker(self):
        self._update_controls()
        self.busy_changed.emit()
        self.worker.start()

    def _applied(self, indices, database):
        renames = {}
        for index in indices:
            row = self.rows[index]
            row.applied = True
            renames[row.source] = row.path
            self._render_row(index)
        self._selection_changed()
        self.status.setText(f"Saved {len(indices)} image description(s) in {database}.")
        self.applied.emit(renames)

    def _apply_failed(self, error):
        self.status.setText(f"Could not apply catalog: {error}")

    def _finished(self):
        if isinstance(self.worker, _SuggestionWorker):
            self._generation_timer.stop()
            self._set_checkable(True)
        self.worker.deleteLater()
        self.worker = None
        self._update_controls()
        self.busy_changed.emit()
