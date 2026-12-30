#!/usr/bin/env python3
"""Edit and preview local Markdown stories and export the reviewed pages as a PDF."""

from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QIODevice, QPointF, QSaveFile, QSettings, QThread, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

from modules.dictionary_menu import DictionaryMenu
from modules.illustrated_story import PAGE_SIZES, image_markdown, render_story
from modules.illustrated_story_project import IllustratedStoryProject
from modules.suite_storage import project_directory
from modules.qt_menus import (
    RecentProjects, add_about_menu, add_full_screen_menu, add_quit_action, choose_project_name, open_startup_project,
)
from modules.qt_theme import add_theme_menu
from modules.qt_window import fit_window_to_available_screen


class AddImageDialog(QDialog):
    """Collect a local image and validate its layout before accepting the insertion."""

    def __init__(self, source, page_size, parent):
        super().__init__(parent)
        self.source = source
        self.page_size = page_size
        self.project = parent.project
        self.markdown = ""
        self.setWindowTitle("Add Image")
        self.resize(480, 0)
        form = QFormLayout(self)
        path_row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("Choose an image or enter its path")
        path_row.addWidget(self.path)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        path_row.addWidget(browse)
        form.addRow("Image", path_row)
        self.alignment = QComboBox()
        self.alignment.addItems(("Left", "Center", "Right"))
        self.alignment.setCurrentText("Center")
        form.addRow("Alignment", self.alignment)
        self.wrap = QCheckBox("Wrap text around image")
        self.wrap.setEnabled(False)
        self.alignment.currentTextChanged.connect(self._update_wrap)
        form.addRow("", self.wrap)
        self.image_width = QLineEdit()
        self.image_height = QLineEdit()
        self.image_width.setPlaceholderText("Auto or 40%")
        self.image_height.setPlaceholderText("Auto or 2in")
        form.addRow("Width", self.image_width)
        form.addRow("Height", self.image_height)
        form.addRow(QLabel("Leave dimensions blank for automatic sizing. Use %, px, pt, in, cm or mm."))
        if self.project:
            form.addRow(QLabel("OK copies the image into the project’s images folder."))
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose Image", str(self.source.parent),
            "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp *.tif *.tiff);;All files (*)")
        if path:
            self.path.setText(path)

    def _update_wrap(self, alignment):
        self.wrap.setEnabled(alignment != "Center")
        if alignment == "Center":
            self.wrap.setChecked(False)

    def accept(self):
        """Keep the dialog open when the image or dimensions are invalid."""
        path = self.path.text().strip()
        if not path:
            self.error.setText("Choose an image first.")
            self.error.show()
            return
        try:
            image = self.source.parent / path
            layout = dict(page_size=self.page_size, align=self.alignment.currentText().lower(),
                          wrap=self.wrap.isChecked(), width=self.image_width.text().strip() or None,
                          height=self.image_height.text().strip() or None)
            if self.project:
                self.markdown = self.project.add_image(image, **layout)
            else:
                self.markdown = image_markdown(self.source, image, **layout)
        except (OSError, ValueError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        super().accept()


class PreviewWorker(QThread):
    """Lay out a story in the background while the window stays responsive."""

    def __init__(self, source, output, page_size, markdown_text, parent, *, groups=None):
        super().__init__(parent)
        self.source = source
        self.output = output
        self.markdown_text = markdown_text
        self.groups = groups
        self.page_size = page_size
        self.error = ""

    def run(self):
        """Generate the preview or retain the error for the main window."""
        try:
            render_story(self.source, self.output, self.page_size, markdown_text=self.markdown_text,
                         groups=self.groups)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class IllustratedStoryWindow(QMainWindow):
    """Edit a story, review its pages and save an exact copy of the preview."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Venice AI Illustrated Story[*]")
        self.resize(1200, 860)
        self.project = None
        self.source = None
        self._saved_bytes = None
        self._preview_revision = None
        self._preview_groups = None
        self._preview_page = 0
        self._worker = None
        self._workspace = TemporaryDirectory()
        self._preview = Path(self._workspace.name) / "preview.pdf"
        self.document = QPdfDocument(self)
        self.view = QPdfView(self)
        self.view.setDocument(self.document)
        self.view.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.navigator = self.view.pageNavigator()

        menu = self.menuBar().addMenu("&File")
        self.new_project_action = menu.addAction("&New Project…", self.new_project, QKeySequence.New)
        self.open_project_action = menu.addAction("&Open Project…", self.open_project, QKeySequence.Open)
        self.close_project_action = menu.addAction("&Close Project", self.close_project)
        menu.addSeparator()
        self.open_action = menu.addAction("Open &Markdown…", self.open_story)
        self.save_action = menu.addAction("&Save Markdown", self.save_story, QKeySequence.Save)
        self.add_image_action = menu.addAction("Add &Image…", self.add_image)
        self.refresh_action = menu.addAction("&Refresh Preview", self.refresh, QKeySequence.Refresh)
        self.export_action = menu.addAction("&Export PDF…", self.export_pdf, QKeySequence.SaveAs)
        self.settings = QSettings("VeniceAI", "IllustratedStory")
        add_quit_action(self, menu)
        self.recent_projects = RecentProjects(
            self.file_menu, self.settings, self.open_project_action, self.open_project, kind="venice-illustrated-story"
        )
        self.dictionary_menu = DictionaryMenu(self)
        add_theme_menu(self, self.settings)
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Illustrated Story", "Preview and export illustrated Markdown stories.")

        panel = QWidget()
        self.setCentralWidget(panel)
        layout = QVBoxLayout(panel)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.new_project_button = QPushButton("New Project…")
        self.new_project_button.clicked.connect(self.new_project_action.trigger)
        toolbar.addWidget(self.new_project_button)
        self.open_project_button = QPushButton("Open Project…")
        self.open_project_button.clicked.connect(self.open_project_action.trigger)
        toolbar.addWidget(self.open_project_button)
        self.open_button = QPushButton("Open Markdown…")
        self.open_button.clicked.connect(self.open_action.trigger)
        toolbar.addWidget(self.open_button)
        self.save_button = QPushButton("Save Markdown")
        self.save_button.clicked.connect(self.save_action.trigger)
        toolbar.addWidget(self.save_button)
        self.add_image_button = QPushButton("Add Image")
        self.add_image_button.clicked.connect(self.add_image_action.trigger)
        toolbar.addWidget(self.add_image_button)
        self.refresh_button = QPushButton("Refresh Preview")
        self.refresh_button.clicked.connect(self.refresh_action.trigger)
        toolbar.addWidget(self.refresh_button)
        self.colorize_checkbox = QCheckBox("Colorize")
        self.colorize_checkbox.toggled.connect(self._dictionary_changed)
        self.dictionary_menu.changed.connect(self._dictionary_changed)
        self._dictionary_changed()
        toolbar.addWidget(self.colorize_checkbox)
        toolbar.addStretch()
        toolbar.addWidget(QLabel("Page size"))
        self.page_size = QComboBox()
        self.page_size.addItems(PAGE_SIZES.keys())
        self.page_size.currentTextChanged.connect(self.refresh)
        toolbar.addWidget(self.page_size)
        self.export_button = QPushButton("Export PDF…")
        self.export_button.clicked.connect(self.export_action.trigger)
        toolbar.addWidget(self.export_button)
        splitter = QSplitter(Qt.Horizontal)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Create a project or open a Markdown story to edit it here.")
        self.editor.textChanged.connect(self._update_controls)
        self.editor.document().modificationChanged.connect(self._update_controls)
        splitter.addWidget(self.editor)
        splitter.addWidget(self.view)
        splitter.setSizes([480, 720])
        layout.addWidget(splitter, 1)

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
        self.statusBar().showMessage("Create or open a project, or open a Markdown story.")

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
        editing = idle and self.source is not None
        modified = self.editor.document().isModified()
        ready = idle and self.document.status() == QPdfDocument.Status.Ready
        current = ready and self._preview_revision == self.editor.document().revision()
        self.setWindowModified(modified)
        self.editor.setReadOnly(not editing)
        self.save_action.setEnabled(editing and modified)
        self.save_button.setEnabled(self.save_action.isEnabled())
        self.add_image_action.setEnabled(editing)
        self.add_image_button.setEnabled(editing)
        self.new_project_action.setEnabled(idle)
        self.new_project_button.setEnabled(idle)
        self.open_project_action.setEnabled(idle)
        self.open_project_button.setEnabled(idle)
        self.close_project_action.setEnabled(idle and self.project is not None)
        self.open_action.setEnabled(idle)
        self.open_button.setEnabled(idle)
        self.refresh_action.setEnabled(editing)
        self.refresh_button.setEnabled(self.refresh_action.isEnabled())
        self.colorize_checkbox.setEnabled(idle)
        self.dictionary_menu.setEnabled(idle)
        self.page_size.setEnabled(idle)
        self.export_action.setEnabled(current)
        self.export_button.setEnabled(current)
        if ready and not current:
            self.statusBar().showMessage("Refresh Preview to review your edits before exporting.")
        self.controls.setEnabled(ready)
        self.page.setMaximum(max(1, self.document.pageCount()))
        self.total.setText(f"of {self.document.pageCount()}")
        self._page_changed(self.navigator.currentPage())

    def new_project(self):
        """Create an empty named project in the suite project directory."""
        name, accepted = choose_project_name(self, "New Project")
        if not accepted or not self._confirm_changes():
            return
        try:
            self._activate_project(IllustratedStoryProject.create(project_directory(create=True), name))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "New Project", str(exc))

    def open_project(self, *, path=None):
        """Reopen the working Markdown in a saved Illustrated Story directory."""
        if path is None:
            directory = QFileDialog.getExistingDirectory(self, "Open Illustrated Story Project",
                                                         str(project_directory()))
        else:
            directory = str(path.parent)
        if not directory or not self._confirm_changes():
            return
        try:
            self._activate_project(IllustratedStoryProject.load(directory))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Open Project", str(exc))

    def _activate_project(self, project, *, force=True):
        if not self._load_story(project.draft, force=force):
            return
        self.project = project
        self.open_action.setText("Import &Markdown…")
        self.open_button.setText("Import Markdown…")
        self.save_action.setText("&Save Project")
        self.setWindowTitle(f"{project.name}[*] — Venice AI Illustrated Story")
        self._start_preview(reset_page=force)
        self.recent_projects.remember(project.file if force else None)

    def close_project(self):
        """Close a project after resolving unsaved edits."""
        if not self._confirm_changes():
            return
        self.document.close()
        self._preview_page = 0
        self.project = None
        self.source = None
        self._saved_bytes = None
        self.editor.clear()
        self.open_action.setText("Open &Markdown…")
        self.open_button.setText("Open Markdown…")
        self.save_action.setText("&Save Markdown")
        self.setWindowTitle("Venice AI Illustrated Story[*]")
        self._update_controls()
        self.statusBar().showMessage("Create or open a project, or open a Markdown story.")

    def _confirm_changes(self):
        if not self.editor.document().isModified():
            return True
        choice = QMessageBox.question(
            self, "Unsaved Markdown", "Save changes to the Markdown story?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        return choice == QMessageBox.Discard or (choice == QMessageBox.Save and self.save_story())

    def _load_story(self, path, *, force=False):
        try:
            data = path.read_bytes()
            text = data.decode("utf-8-sig")
        except (OSError, UnicodeError) as exc:
            QMessageBox.warning(self, "Open Markdown", str(exc))
            return False
        if force or path != self.source or data != self._saved_bytes:
            self.source = path
            self._saved_bytes = data
            self.setWindowTitle(f"{path.name}[*] — Venice AI Illustrated Story")
            self.editor.setPlainText(text)
        return True

    def open_story(self):
        """Open a standalone story or import a Markdown source into the active project."""
        folder = str(self.source.parent) if self.source else ""
        if self.project:
            folder = str(self.project.root.parent)
        title = "Import Markdown and copy its local images into the project" if self.project else "Open Markdown"
        path, _ = QFileDialog.getOpenFileName(self, title, folder, "Markdown (*.md *.markdown)")
        if not path:
            return
        if self.project:
            try:
                text = self.project.import_markdown(path, self.editor.toPlainText())
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Import Markdown", str(exc))
                return
            self._saved_bytes = text.encode("utf-8")
            self.editor.setPlainText(text)
        elif not self._confirm_changes() or not self._load_story(Path(path), force=True):
            return
        self._start_preview(reset_page=self.project is None)

    def save_story(self):
        """Save the edited Markdown atomically, preserving its original encoding and line endings."""
        if self.source is None:
            return False
        try:
            text = self.editor.toPlainText()
            if self.project:
                self.project.save(text)
                data = text.encode("utf-8")
            else:
                if self.source.read_bytes() != self._saved_bytes:
                    raise OSError("The Markdown file changed on disk. Save a copy of your edits before reopening it.")
                if b"\r\n" in self._saved_bytes:
                    text = text.replace("\n", "\r\n")
                data = text.encode("utf-8-sig" if self._saved_bytes.startswith(b"\xef\xbb\xbf") else "utf-8")
                output = QSaveFile(str(self.source))
                if not output.open(QIODevice.WriteOnly) or output.write(data) != len(data) or not output.commit():
                    raise OSError(output.errorString())
        except OSError as exc:
            QMessageBox.warning(self, "Save Markdown", str(exc))
            return False
        self._saved_bytes = data
        self.editor.document().setModified(False)
        self.statusBar().showMessage(f"Saved {self.source}")
        return True

    def add_image(self):
        """Insert an accepted image at the cursor as one undoable edit."""
        if not self.add_image_action.isEnabled():
            return
        cursor = self.editor.textCursor()
        dialog = AddImageDialog(self.source, self.page_size.currentText(), self)
        result = dialog.exec()
        dialog.deleteLater()
        if result != QDialog.Accepted:
            return
        cursor.clearSelection()
        cursor.insertText(dialog.markdown)
        self.editor.setTextCursor(cursor)
        self.editor.setFocus()
        if self.project:
            self.save_story()
        self._start_preview()

    def refresh(self):
        """Preview the draft, reloading external edits only when the editor is clean."""
        if self.source is None or self._worker is not None:
            return
        if not self.editor.document().isModified():
            if self.project:
                try:
                    project = IllustratedStoryProject.load(self.project.root)
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(self, "Refresh Preview", str(exc))
                    return
                self._activate_project(project, force=False)
                return
            if not self._load_story(self.source):
                return
        self._start_preview()

    def _dictionary_changed(self):
        entry = self.dictionary_menu.active
        self.colorize_checkbox.setToolTip(f"Colorize with {entry.name if entry else 'Sample'}")
        groups = self.dictionary_menu.groups if self.colorize_checkbox.isChecked() else None
        if self.source is not None and self._worker is None and self._preview_groups != groups:
            self._start_preview()

    def _start_preview(self, *, reset_page=False):
        # Closing the PDF resets navigation. Keep the target through any rerender
        # triggered by a dictionary change while the worker is running.
        if reset_page:
            self._preview_page = 0
        elif self.document.status() == QPdfDocument.Status.Ready:
            self._preview_page = self.navigator.currentPage()
        self.document.close()
        self._preview_groups = self.dictionary_menu.groups if self.colorize_checkbox.isChecked() else None
        if not self.editor.toPlainText().strip():
            self._update_controls()
            self.statusBar().showMessage("Write your story or import a Markdown file.")
            return
        self._preview_revision = self.editor.document().revision()
        self._worker = PreviewWorker(self.source, self._preview, self.page_size.currentText(),
                                     self.editor.toPlainText(), self, groups=self._preview_groups)
        self._worker.finished.connect(self._preview_finished)
        self._update_controls()
        self.statusBar().showMessage("Preparing preview…")
        self._worker.start()

    def _preview_finished(self):
        worker = self._worker
        # QThread.finished can arrive before thread-local cleanup completes.
        # Keep the Python worker alive until Qt has finished using it.
        worker.wait()
        error = worker.error
        worker.deleteLater()
        self._worker = None
        # Another window can update the shared dictionary while the worker is running.
        self._dictionary_changed()
        if self._worker is not None:
            return
        if not error and self.document.load(str(self._preview)) != QPdfDocument.Error.None_:
            error = "The generated PDF could not be opened."
        if not error:
            page = min(self._preview_page, self.document.pageCount() - 1)
            self.navigator.jump(page, QPointF())
        self._update_controls()
        if error:
            self.statusBar().showMessage("Preview failed. Correct the story and refresh.")
            QMessageBox.warning(self, "Preview failed", error)
        else:
            self.statusBar().showMessage(str(self.source))

    def export_pdf(self):
        """Save the reviewed PDF without reading the source again."""
        if not self.export_action.isEnabled():
            return
        directory = self.project.output_dir if self.project else self.source.parent
        suggested = directory / self.source.with_suffix(".pdf").name
        path, _ = QFileDialog.getSaveFileName(self, "Export PDF", str(suggested), "PDF (*.pdf)")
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
        if not self._confirm_changes():
            event.ignore()
            return
        self.document.close()
        self._workspace.cleanup()
        super().closeEvent(event)


def main():
    """Start the Illustrated Story desktop application."""
    app = QApplication(sys.argv)
    window = IllustratedStoryWindow()
    open_startup_project(app, window.open_project)
    fit_window_to_available_screen(window, center=True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
