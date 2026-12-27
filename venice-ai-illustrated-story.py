#!/usr/bin/env python3
"""Preview local Markdown stories and export the reviewed pages as a PDF."""

from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPointF, QSettings, QThread
from PySide6.QtGui import QKeySequence
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from modules.illustrated_story import PAGE_SIZES, render_story
from modules.qt_menus import add_about_menu, add_full_screen_menu, add_quit_action
from modules.qt_theme import add_theme_menu
from modules.qt_window import fit_window_to_available_screen


class PreviewWorker(QThread):
    """Lay out a story in the background while the window stays responsive."""

    def __init__(self, source, output, page_size, parent):
        super().__init__(parent)
        self.source = source
        self.output = output
        self.page_size = page_size
        self.error = ""

    def run(self):
        """Generate the preview or retain the error for the main window."""
        try:
            render_story(self.source, self.output, self.page_size)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class IllustratedStoryWindow(QMainWindow):
    """Review a paginated story and save an exact copy of the preview."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Venice AI Illustrated Story")
        self.resize(940, 860)
        self.source = None
        self._worker = None
        self._workspace = TemporaryDirectory()
        self._preview = Path(self._workspace.name) / "preview.pdf"
        self.document = QPdfDocument(self)
        self.view = QPdfView(self)
        self.view.setDocument(self.document)
        self.view.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.navigator = self.view.pageNavigator()

        menu = self.menuBar().addMenu("&File")
        self.open_action = menu.addAction("&Open Markdown…", self.open_story, QKeySequence.Open)
        self.refresh_action = menu.addAction("&Refresh Preview", self.refresh, QKeySequence.Refresh)
        self.export_action = menu.addAction("&Export PDF…", self.export_pdf, QKeySequence.SaveAs)
        add_quit_action(self, menu)
        add_theme_menu(self, QSettings("VeniceAI", "IllustratedStory"))
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Illustrated Story", "Preview and export illustrated Markdown stories.")

        panel = QWidget()
        self.setCentralWidget(panel)
        layout = QVBoxLayout(panel)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.open_button = QPushButton("Open Markdown…")
        self.open_button.clicked.connect(self.open_action.trigger)
        toolbar.addWidget(self.open_button)
        self.refresh_button = QPushButton("Refresh Preview")
        self.refresh_button.clicked.connect(self.refresh_action.trigger)
        toolbar.addWidget(self.refresh_button)
        toolbar.addStretch()
        toolbar.addWidget(QLabel("Page size"))
        self.page_size = QComboBox()
        self.page_size.addItems(PAGE_SIZES.keys())
        self.page_size.currentTextChanged.connect(self.refresh)
        toolbar.addWidget(self.page_size)
        self.export_button = QPushButton("Export PDF…")
        self.export_button.clicked.connect(self.export_action.trigger)
        toolbar.addWidget(self.export_button)
        layout.addWidget(self.view, 1)

        self.controls = QWidget()
        navigation = QHBoxLayout(self.controls)
        navigation.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.controls)
        self.previous = QPushButton("Previous")
        self.previous.clicked.connect(lambda: self.page.stepDown())
        navigation.addWidget(self.previous)
        navigation.addWidget(QLabel("Page"))
        self.page = QSpinBox()
        self.page.setMinimum(1)
        self.page.setKeyboardTracking(False)
        self.page.valueChanged.connect(lambda number: self.navigator.jump(number - 1, QPointF()))
        self.navigator.currentPageChanged.connect(self._page_changed)
        navigation.addWidget(self.page)
        self.total = QLabel()
        navigation.addWidget(self.total)
        self.next = QPushButton("Next")
        self.next.clicked.connect(lambda: self.page.stepUp())
        navigation.addWidget(self.next)
        navigation.addStretch()
        for label, mode in (("Fit page", QPdfView.ZoomMode.FitInView),
                            ("Fit width", QPdfView.ZoomMode.FitToWidth)):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, mode=mode: self.view.setZoomMode(mode))
            navigation.addWidget(button)
        for label, factor in (("−", 0.8), ("+", 1.25)):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, factor=factor: self._zoom(factor))
            navigation.addWidget(button)
        self._update_controls()
        self.statusBar().showMessage("Open a Markdown story to preview its pages.")

    def _zoom(self, factor):
        self.view.setZoomMode(QPdfView.ZoomMode.Custom)
        self.view.setZoomFactor(max(0.2, min(5, self.view.zoomFactor() * factor)))

    def _page_changed(self, index):
        self.page.blockSignals(True)
        self.page.setValue(index + 1)
        self.page.blockSignals(False)
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(index + 1 < self.document.pageCount())

    def _update_controls(self):
        idle = self._worker is None
        ready = idle and self.document.status() == QPdfDocument.Status.Ready
        self.open_action.setEnabled(idle)
        self.open_button.setEnabled(idle)
        self.refresh_action.setEnabled(idle and self.source is not None)
        self.refresh_button.setEnabled(self.refresh_action.isEnabled())
        self.page_size.setEnabled(idle)
        self.export_action.setEnabled(ready)
        self.export_button.setEnabled(ready)
        self.controls.setEnabled(ready)
        self.page.setMaximum(max(1, self.document.pageCount()))
        self.total.setText(f"of {self.document.pageCount()}")
        self._page_changed(self.navigator.currentPage())

    def open_story(self):
        """Select a local Markdown file and start its first preview."""
        folder = str(self.source.parent) if self.source else ""
        path, _ = QFileDialog.getOpenFileName(self, "Open Markdown", folder, "Markdown (*.md *.markdown)")
        if path:
            self.source = Path(path)
            self.setWindowTitle(f"{self.source.name} — Venice AI Illustrated Story")
            self.refresh()

    def refresh(self):
        """Re-read the story and its images for the selected page size."""
        if self.source is None or self._worker is not None:
            return
        self.document.close()
        self._worker = PreviewWorker(self.source, self._preview, self.page_size.currentText(), self)
        self._worker.finished.connect(self._preview_finished)
        self._update_controls()
        self.statusBar().showMessage("Preparing preview…")
        self._worker.start()

    def _preview_finished(self):
        error = self._worker.error
        self._worker.deleteLater()
        self._worker = None
        if not error and self.document.load(str(self._preview)) != QPdfDocument.Error.None_:
            error = "The generated PDF could not be opened."
        self._update_controls()
        if error:
            self.statusBar().showMessage("Preview failed. Correct the story and refresh.")
            QMessageBox.warning(self, "Preview failed", error)
        else:
            self.navigator.jump(0, QPointF())
            self.statusBar().showMessage(str(self.source))

    def export_pdf(self):
        """Save the reviewed PDF without reading the source again."""
        if not self.export_action.isEnabled():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export PDF", str(self.source.with_suffix(".pdf")), "PDF (*.pdf)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".pdf":
            target = target.with_name(target.name + ".pdf")
        try:
            with TemporaryDirectory(dir=target.parent) as directory:
                staged = Path(directory) / "story.pdf"
                copyfile(self._preview, staged)
                staged.replace(target)
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        self.statusBar().showMessage(f"Saved {target}")

    def closeEvent(self, event):
        """Keep the workspace available until the preview worker has finished."""
        if self._worker is not None:
            self.statusBar().showMessage("Wait for the preview to finish before closing.")
            event.ignore()
            return
        self.document.close()
        self._workspace.cleanup()
        super().closeEvent(event)


def main():
    """Start the Illustrated Story desktop application."""
    app = QApplication(sys.argv)
    window = IllustratedStoryWindow()
    fit_window_to_available_screen(window, center=True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
