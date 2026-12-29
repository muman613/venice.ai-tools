"""Browse saved Directory Catalog images and descriptions in a standalone Qt window."""

import argparse
from functools import partial
from pathlib import Path
import sys

from PySide6.QtCore import QModelIndex, QSettings, QSignalBlocker, QSize, QSortFilterProxyModel, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QImageReader, QKeySequence, QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListView, QMainWindow,
    QPushButton, QSplitter, QTextBrowser, QVBoxLayout, QWidget,
)

from modules.colorizer import story_html
from modules.dictionary_menu import DictionaryMenu
from modules.image_catalog import DATABASE_NAME, read_catalog, read_production_catalog
from modules.image_edit_gui import ImagePreview
from modules.qt_menus import add_about_menu, add_full_screen_menu, add_quit_action
from modules.qt_theme import add_theme_menu
from modules.qt_worker import RequestWorker
from modules.qt_window import fit_window_to_available_screen


_SEARCH_ROLE = Qt.ItemDataRole.UserRole + 1


def _read_preview(directory, record):
    path = record.image_file(directory)
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if max(size.width(), size.height()) > 1920:
        reader.setScaledSize(size.scaled(QSize(1920, 1920), Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError(f"Could not preview {path.name}: {reader.errorString()}")
    return image


class ImageCatalogBrowserWindow(QMainWindow):
    """Open a read-only catalog, find saved descriptions, and preview linked images."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Venice AI Image Browser")
        self.resize(1100, 760)
        self.settings = QSettings("VeniceAI", "ImageCatalogBrowser")
        self.database = None
        self.records = ()
        self._initial_image = None
        self._catalog_worker = None
        self._preview_worker = None
        self._preview_target = None
        self._preview_inflight = None
        self._close_requested = False

        file_menu = self.menuBar().addMenu("&File")
        self.open_action = file_menu.addAction("&Open Catalog…", self._choose_catalog, QKeySequence.StandardKey.Open)
        self.reload_action = file_menu.addAction("&Reload Catalog", self._reload_catalog, "F5")
        add_quit_action(self, file_menu)
        add_full_screen_menu(self)
        self.dictionary_menu = DictionaryMenu(self)
        add_about_menu(self, "Venice AI Image Browser",
                       "Browse local images and descriptions saved by the Image to Text Directory Catalog.")

        self._records_model = QStandardItemModel(self)
        self._filter_model = QSortFilterProxyModel(self)
        self._filter_model.setSourceModel(self._records_model)
        self._filter_model.setFilterRole(_SEARCH_ROLE)
        self._filter_model.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

        self.open_button = QPushButton("Open Catalog…")
        self.reload_button = QPushButton("Reload")
        self.catalog_label = self._file_label("Open an image descriptions database.")
        self.search_edit = QLineEdit()
        self.search_edit.setAccessibleName("Filter filenames and descriptions")
        self.search_edit.setPlaceholderText("Filter filenames and descriptions")
        self.search_edit.setClearButtonEnabled(True)
        self.image_list = QListView()
        self.image_list.setAccessibleName("Catalog images")
        self.image_list.setModel(self._filter_model)
        self.image_list.setUniformItemSizes(True)
        self.image_list.setAlternatingRowColors(True)
        self.image_list.setSpacing(3)
        self.previous_button = QPushButton("Previous")
        self.next_button = QPushButton("Next")
        self.count_label = QLabel()

        self.filename_label = self._file_label()
        font = self.filename_label.font()
        font.setBold(True)
        self.filename_label.setFont(font)
        self.viewer_button = QPushButton("Open in Image Viewer")
        self.preview = ImagePreview("Select a catalog image.")
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setWordWrap(True)
        self.description_edit = QTextBrowser()
        self.description_edit.setAccessibleName("Saved description")
        self.description_edit.setReadOnly(True)
        self.frequency_checkbox = QCheckBox("Word frequency table")
        self.frequency_checkbox.setChecked(True)
        self.frequency_checkbox.toggled.connect(self._display_description)
        self.dictionary_menu.changed.connect(self._display_description)
        self.original_label = self._file_label()
        self.model_label = self._file_label()
        self.saved_label = self._file_label()
        self.fingerprint_edit = QLineEdit()
        self.fingerprint_edit.setAccessibleName("SHA-256 fingerprint")
        self.fingerprint_edit.setReadOnly(True)

        self._build_layout()
        self.open_button.clicked.connect(self._choose_catalog)
        self.reload_button.clicked.connect(self._reload_catalog)
        self.search_edit.textChanged.connect(self._apply_filter)
        self.image_list.selectionModel().currentChanged.connect(self._selection_changed)
        self.previous_button.clicked.connect(lambda: self._move_selection(-1))
        self.next_button.clicked.connect(lambda: self._move_selection(1))
        self.viewer_button.clicked.connect(self._open_in_viewer)

        self.viewer_button.setEnabled(False)
        self._update_catalog_controls()
        self._update_navigation()
        add_theme_menu(self, self.settings, default="light")
        fit_window_to_available_screen(self, center=True)

    def _file_label(self, text=""):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setWordWrap(True)
        return label

    def _build_layout(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        catalog_bar = QHBoxLayout()
        catalog_bar.addWidget(self.open_button)
        catalog_bar.addWidget(self.reload_button)
        catalog_bar.addWidget(self.catalog_label, 1)
        layout.addLayout(catalog_bar)

        sidebar = QWidget()
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.addWidget(self.search_edit)
        sidebar_layout.addWidget(self.image_list, 1)
        navigation = QHBoxLayout()
        navigation.addWidget(self.previous_button)
        navigation.addWidget(self.next_button)
        navigation.addStretch()
        navigation.addWidget(self.count_label)
        sidebar_layout.addLayout(navigation)

        image_panel = QWidget()
        image_layout = QVBoxLayout(image_panel)
        image_layout.setContentsMargins(0, 0, 0, 0)
        image_bar = QHBoxLayout()
        image_bar.addWidget(self.filename_label, 1)
        image_bar.addWidget(self.viewer_button)
        image_layout.addLayout(image_bar)
        image_layout.addWidget(self.preview, 1)

        information = QWidget()
        form = QFormLayout(information)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Description", self.frequency_checkbox)
        form.addRow(self.description_edit)
        form.addRow("Original filename", self.original_label)
        form.addRow("Vision model", self.model_label)
        form.addRow("Updated (UTC)", self.saved_label)
        form.addRow("SHA-256 fingerprint", self.fingerprint_edit)
        details = QSplitter(Qt.Orientation.Vertical)
        details.setChildrenCollapsible(False)
        details.addWidget(image_panel)
        details.addWidget(information)
        details.setSizes([390, 300])

        panes = QSplitter()
        panes.setChildrenCollapsible(False)
        panes.setHandleWidth(10)
        panes.addWidget(sidebar)
        panes.addWidget(details)
        panes.setSizes([300, 780])
        panes.setStretchFactor(1, 1)
        layout.addWidget(panes, 1)
        self.statusBar()

    def _choose_catalog(self):
        start = str(self.database) if self.database else self.settings.value("paths/catalog_directory", "", str)
        if not start:
            start = QSettings("VeniceAI", "ImageToText").value("paths/catalog", "", str)
        path, _ = QFileDialog.getOpenFileName(self, "Open Image Catalog", start, "Image catalogs (*.sqlite3 *.db *.venice-suite.json)")
        if path:
            self.open_catalog(path)

    def _reload_catalog(self):
        if self.database:
            self.open_catalog(self.database)

    def open_catalog(self, path):
        """Load a catalog file or folder in a worker and keep the previous view on error."""
        if self._catalog_worker is not None or self._close_requested:
            return
        reader = read_production_catalog if Path(path).suffix.lower() == ".json" else read_catalog
        self._catalog_worker = RequestWorker(partial(reader, path), self)
        self._catalog_worker.result_ready.connect(self._catalog_ready)
        self._catalog_worker.failed.connect(self._catalog_failed)
        self._catalog_worker.finished.connect(self._catalog_finished)
        self._update_catalog_controls()
        self.statusBar().showMessage("Opening image catalog…")
        self._catalog_worker.start()

    def _catalog_ready(self, result):
        if self._close_requested:
            return
        database, records = result
        reloading = self.database == database
        previous = self._selected_record() if reloading else None
        self.database, self.records = database, records
        self.catalog_label.setText(str(database))
        if database.suffix.lower() != ".json":
            self.settings.setValue("paths/catalog_directory", str(database.parent))
        with QSignalBlocker(self.image_list.selectionModel()), QSignalBlocker(self.search_edit):
            if not reloading:
                self.search_edit.clear()
            self._filter_model.setFilterFixedString(self.search_edit.text().strip())
            self._records_model.clear()
            previous_index = QModelIndex()
            for record in records:
                item = QStandardItem(record.image_path)
                item.setEditable(False)
                item.setData("\n".join((record.image_path, record.original_name, record.description)), _SEARCH_ROLE)
                self._records_model.appendRow(item)
                if record.image_path == self._initial_image or (previous and previous.image_path == record.image_path):
                    previous_index = item.index()
            self._initial_image = None
            self._select_visible(previous_index)
        self._selection_changed(force=True)
        self.statusBar().clearMessage()

    def _catalog_failed(self, message):
        if not self._close_requested:
            self.statusBar().showMessage(f"Could not open image catalog: {message}")

    def _catalog_finished(self):
        self._catalog_worker.deleteLater()
        self._catalog_worker = None
        self._update_catalog_controls()
        self._finish_close()

    def _update_catalog_controls(self):
        idle = self._catalog_worker is None
        self.open_button.setEnabled(idle)
        self.open_action.setEnabled(idle)
        self.reload_button.setEnabled(idle and self.database is not None)
        self.reload_action.setEnabled(self.reload_button.isEnabled())
        self.search_edit.setEnabled(self.database is not None)

    def _apply_filter(self, text):
        previous_index = self._filter_model.mapToSource(self.image_list.currentIndex())
        with QSignalBlocker(self.image_list.selectionModel()):
            self._filter_model.setFilterFixedString(text.strip())
            self._select_visible(previous_index)
        self._selection_changed()

    def _select_visible(self, source_index):
        index = self._filter_model.mapFromSource(source_index)
        if not index.isValid():
            index = self._filter_model.index(0, 0)
        self.image_list.setCurrentIndex(index)

    def _selected_record(self):
        index = self._filter_model.mapToSource(self.image_list.currentIndex())
        return self.records[index.row()] if index.isValid() else None

    def _update_navigation(self):
        visible = self._filter_model.rowCount()
        index = self.image_list.currentIndex()
        self.previous_button.setEnabled(index.isValid() and index.row() > 0)
        self.next_button.setEnabled(index.isValid() and index.row() + 1 < visible)
        self.count_label.setText(f"{visible} of {len(self.records)} images" if visible != len(self.records)
                                 else f"{visible} image{'s' if visible != 1 else ''}")

    def _move_selection(self, offset):
        index = self._filter_model.index(self.image_list.currentIndex().row() + offset, 0)
        if index.isValid():
            self.image_list.setCurrentIndex(index)
            self.image_list.scrollTo(index)

    def _selection_changed(self, *_args, force=False):
        self._update_navigation()
        record = self._selected_record()
        target = (self.database.parent, record) if record else None
        if not force and target == self._preview_target:
            return
        self._preview_target = target
        self.filename_label.setText(record.image_path if record else "")
        self._display_description()
        self.original_label.setText(record.original_name if record else "")
        self.model_label.setText(record.model if record else "")
        self.saved_label.setText(record.updated_at if record else "")
        self.fingerprint_edit.setText(record.sha256 if record else "")
        self.viewer_button.setEnabled(False)
        if record:
            self.preview.placeholder = "Loading image…"
        elif self.records:
            self.preview.placeholder = "No images match the filter."
        elif self.database:
            self.preview.placeholder = "This catalog has no saved images."
        else:
            self.preview.placeholder = "Select a catalog image."
        self.preview.set_pixmap(QPixmap())
        self._start_preview()

    def _display_description(self):
        record = self._selected_record()
        if not record:
            self.description_edit.clear()
            return
        try:
            font = self.description_edit.font()
            document = story_html(record.description, groups=self.dictionary_menu.groups,
                                  include_frequencies=self.frequency_checkbox.isChecked(),
                                  font_family=font.family(), font_size=font.pointSizeF())
            self.description_edit.setHtml(document)
        except (OSError, ValueError, OverflowError, RecursionError) as exc:
            self.description_edit.setPlainText(record.description)
            self.statusBar().showMessage(f"Could not display highlighted description: {exc}")

    def _start_preview(self):
        if self._preview_worker is not None or self._preview_target is None or self._close_requested:
            return
        self._preview_inflight = self._preview_target
        self._preview_worker = RequestWorker(partial(_read_preview, *self._preview_inflight), self)
        self._preview_worker.result_ready.connect(self._preview_ready)
        self._preview_worker.failed.connect(self._preview_failed)
        self._preview_worker.finished.connect(self._preview_finished)
        self._preview_worker.start()

    def _preview_ready(self, image):
        if self._preview_inflight is self._preview_target:
            self.preview.set_pixmap(QPixmap.fromImage(image))
            self.viewer_button.setEnabled(True)

    def _preview_failed(self, message):
        if self._preview_inflight is self._preview_target:
            self.preview.placeholder = message
            self.preview.set_pixmap(QPixmap())

    def _preview_finished(self):
        completed = self._preview_inflight
        self._preview_inflight = None
        self._preview_worker.deleteLater()
        self._preview_worker = None
        # Rapid navigation queues only the latest selection while a read is active.
        if completed is not self._preview_target:
            self._start_preview()
        self._finish_close()

    def _open_in_viewer(self):
        record = self._selected_record()
        if record:
            try:
                path = record.image_file(self.database.parent)
                if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                    raise OSError(f"Could not open {path.name} in the default image viewer.")
            except (OSError, ValueError) as exc:
                self.statusBar().showMessage(str(exc))

    def _finish_close(self):
        if self._close_requested and self._catalog_worker is None and self._preview_worker is None:
            self.close()

    def closeEvent(self, event):
        """Close after any active local reads finish and release their worker threads."""
        if self._catalog_worker is not None or self._preview_worker is not None:
            self._close_requested = True
            self._preview_target = None
            self.setEnabled(False)
            self.statusBar().showMessage("Closing after the current file read…")
            event.ignore()
            return
        super().closeEvent(event)


def main(argv=None):
    """Start the browser with an optional catalog database or directory path."""
    parser = argparse.ArgumentParser(description="Browse images and descriptions saved by the Directory Catalog.")
    parser.add_argument("catalog", nargs="?", type=Path, help=f"Production JSON, SQLite file or directory containing {DATABASE_NAME}")
    parser.add_argument("image", nargs="?", help="Image ID in the production")
    args = parser.parse_args(argv)
    app = QApplication([sys.argv[0]])
    window = ImageCatalogBrowserWindow()
    window.show()
    if args.catalog:
        window._initial_image = args.image
        window.open_catalog(args.catalog)
    return app.exec()
