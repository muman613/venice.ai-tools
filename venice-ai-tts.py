#!/usr/bin/env python3
"""Qt GUI for queueing text files for Venice AI speech MP3 conversion."""

import json
import logging
import os
import shlex
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QSettings, QThread, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QHeaderView,
    QTreeWidget,
    QTreeWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from markdown import markdown

from modules.document_queue import document_folder, scan_directories
from modules.html_text_extractor import extract_text, extract_text_from_html
from modules import qt_window
from modules.suite_storage import project_directory, output_directory
from modules.qt_menus import add_about_menu, add_full_screen_menu, add_quit_action, choose_project_name, open_startup_project
from modules.qt_theme import add_theme_menu, theme_stylesheet
from modules.tts_project import TtsProject
from modules.video_project import project_asset
from modules.shared_project import available_resources, manifest_path
from modules.venice_credentials import CredentialError
from modules.tts import (
    API_BASE_URL,
    ELEVENLABS_TURBO_MODEL,
    DEFAULT_MODEL,
    VENICE_VOICE_ALIASES,
    TTS_MODELS,
    SpeechModel,
    normalize_voice,
    parse_speech_models,
    TextToSpeechError,
    default_voice_for_model,
    model_label,
    text_file_to_mp3,
    voices_for_model,
)


ORGANIZATION_NAME = "venice-ai-tools"
APPLICATION_NAME = "venice-ai-tts"
SOURCE_DIR_SETTING = "paths/source_dir"
REVIEW_HTML_SETTING = "html/review_extracted_text"
TTS_MODEL_SETTING = "tts/model"
TTS_VOICE_SETTING_PREFIX = "tts/voice"
LOGGER = logging.getLogger(__name__)


def _log_file():
    """Use the existing local log or a private state directory for system installations."""
    local = Path(__file__).with_name("venice-ai-tts.log")
    if os.access(local if local.exists() else local.parent, os.W_OK):
        return local
    state = Path(os.environ.get("XDG_STATE_HOME", ""))
    if not state.is_absolute():
        state = Path.home() / ".local/state"
    return state / "venice-ai-tools" / local.name


LOG_FILE = _log_file()


class _ConversionStopped(Exception):
    """Unwind the current conversion and discard its staging directory."""


class TtsWorker(QObject):
    """Run TTS conversion off the UI thread."""

    progress_changed = Signal(int, int, int, str)
    failed = Signal(int, str)
    finished = Signal(int, str)
    cancelled = Signal(int)

    def __init__(self, queue_index, job, *, stop_requested=None):
        super().__init__()
        self.queue_index = queue_index
        self.job = job
        self.stop_requested = stop_requested if stop_requested is not None else Event()

    def run(self):
        """Publish the completed MP3 only after every chunk succeeds."""
        job = self.job
        try:
            self._check_stop()
            job.output.parent.mkdir(parents=True, exist_ok=True)
            # Isolate temporary chunks and HTML review text from other jobs and inputs.
            with tempfile.TemporaryDirectory(dir=job.output.parent) as staging:
                text_file, _, cleanup = prepare_source_text(
                    job.source, Path(staging), self.emit_progress, review_html=job.review_html,
                )
                try:
                    self._check_stop()
                    output = text_file_to_mp3(
                        text_file, Path(staging) / job.output.name, job.voice,
                        model=job.model, response_format=job.response_format,
                        progress_callback=self.emit_progress,
                    )
                    self._check_stop()
                    output.replace(job.output)
                finally:
                    if cleanup:
                        text_file.unlink(missing_ok=True)
        except _ConversionStopped:
            self.cancelled.emit(self.queue_index)
            return
        except (OSError, ValueError, TextToSpeechError, CredentialError) as exc:
            if self.stop_requested.is_set():
                self.cancelled.emit(self.queue_index)
                return
            LOGGER.exception("TTS queue item failed: source=%s", job.source)
            self.failed.emit(self.queue_index, str(exc))
            return
        self.finished.emit(self.queue_index, str(job.output))

    def _check_stop(self):
        if self.stop_requested.is_set():
            raise _ConversionStopped

    def emit_progress(self, current, total, message):
        """Check for a stop before each speech request and report progress."""
        self._check_stop()
        self.progress_changed.emit(self.queue_index, current, total, message)


def prepare_source_text(source_file, output_dir, progress_callback=None, *, review_html=False):
    """Return the text file to convert and the final MP3 output path."""
    if not source_file.is_file():
        raise TextToSpeechError(f"Input file does not exist: {source_file}")

    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"{source_file.stem}.mp3"
    suffix = source_file.suffix.lower()

    if suffix in {".html", ".htm", ".md"}:
        if progress_callback:
            progress_callback(0, 1, f"Extracting text from {source_file.name}")
        if suffix == ".md":
            try:
                markdown_text = source_file.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError as exc:
                raise TextToSpeechError(f"Markdown input must be UTF-8: {source_file}") from exc
            html = markdown(markdown_text, extensions=["fenced_code", "tables"])
            extracted_text = extract_text_from_html(html, source=source_file)
        else:
            extracted_text = extract_text(source_file)
        review = review_html and suffix != ".md"
        LOGGER.info(
            "Extracted text: source=%s chars=%s review=%s",
            source_file,
            len(extracted_text),
            review,
        )
        if review:
            editable_text_file = output_dir / f"{source_file.stem}.txt"
            editable_text_file.write_text(extracted_text, encoding="utf-8")
            if progress_callback:
                progress_callback(0, 1, f"Reviewing {editable_text_file.name}")
            open_text_for_review(editable_text_file)
            return editable_text_file, output_file, False

        with tempfile.NamedTemporaryFile(
            "w",
            delete=False,
            encoding="utf-8",
            prefix=f"{source_file.stem}-",
            suffix=".txt",
        ) as extracted_text_file:
            extracted_text_file.write(extracted_text)
            return Path(extracted_text_file.name), output_file, True

    if suffix == ".txt":
        return source_file, output_file, False

    raise TextToSpeechError(f"Choose a .txt, .md, .html, or .htm file: {source_file}")


def open_text_for_review(text_file):
    """Open extracted text in an external editor and wait for the user to close it."""
    editor = os.environ.get("VENICE_TTS_EDITOR") or os.environ.get("VISUAL") or os.environ.get("EDITOR")
    command = shlex.split(editor) if editor else ["gedit", "--wait"]
    LOGGER.info("Opening extracted HTML text for review: command=%s file=%s", command, text_file)
    try:
        subprocess.run([*command, str(text_file)], check=True)
    except FileNotFoundError as exc:
        raise TextToSpeechError(
            "Could not open the extracted HTML text for review. "
            "Install gedit, set VENICE_TTS_EDITOR, or disable HTML review."
        ) from exc
    except subprocess.SubprocessError as exc:
        raise TextToSpeechError(f"HTML text review editor failed: {exc}") from exc


class TextToSpeechWindow(QMainWindow):
    """Manage narration projects, per-document voices and MP3 playback."""

    def __init__(self):
        super().__init__()
        self.thread = None
        self.worker = None
        self._stop_requested = Event()
        self.project_path = None
        self.settings = QSettings(ORGANIZATION_NAME, APPLICATION_NAME)

        self.setWindowTitle("Text to Speech")
        file_menu = self.menuBar().addMenu("&File")
        self.project_actions = [
            file_menu.addAction("New Project…", self.new_project, "Ctrl+N"),
            file_menu.addAction("Open Project…", self.open_project, "Ctrl+O"),
            file_menu.addAction("Save Project", self.save_project, "Ctrl+S"),
            file_menu.addAction("Save Project As…", self.save_project_as, "Ctrl+Shift+S"),
            file_menu.addAction("Close Project", self.close_project),
        ]
        file_menu.addSeparator()
        self.project_actions.extend([
            file_menu.addAction("Add Files…", self.choose_source_files, "Ctrl+I"),
            file_menu.addAction("Add Directory…", self.choose_directory),
        ])
        add_quit_action(self, file_menu)
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Text to Speech",
                       "Convert text and HTML documents to narrated MP3 audio with Venice speech models.")
        add_theme_menu(self, self.settings, on_change=self.apply_style)

        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setReadOnly(True)
        self.output_file_edit = QLineEdit()
        self.output_file_edit.setReadOnly(True)

        self.model_combo = QComboBox()
        self.model_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.model_combo.setMinimumContentsLength(22)
        self.models = {
            model: SpeechModel(model_label(model), voices_for_model(model),
                               supports_custom_voice_id=model == ELEVENLABS_TURBO_MODEL)
            for model in TTS_MODELS
        }
        self.network = QNetworkAccessManager(self)
        self.refresh_button = QPushButton("Refresh Models")
        self.refresh_button.clicked.connect(self.refresh_models)
        self.moderation_label = QLabel()
        self.moderation_label.setMinimumWidth(160)
        self.moderation_label.setToolTip("Venice must explicitly report uncensored status for this model.")
        self.model_combo.currentIndexChanged.connect(self.model_selection_changed)

        self.voice_combo = QComboBox()
        self.voice_combo.currentTextChanged.connect(self.remember_voice)
        self.apply_model_button = QPushButton("Apply Model to All")
        self.apply_model_button.setToolTip(
            "Keep compatible voices and use the displayed voice for other documents."
        )
        self.apply_model_button.clicked.connect(lambda: self.apply_to_queue(use_one_voice=False))
        self.apply_voice_button = QPushButton("Apply Model and Voice to All")
        self.apply_voice_button.clicked.connect(lambda: self.apply_to_queue(use_one_voice=True))

        self.review_html_check = QCheckBox("Review extracted HTML text")
        self.review_html_check.setChecked(
            self.settings.value(REVIEW_HTML_SETTING, True, bool)
        )
        self.review_html_check.toggled.connect(self.review_changed)

        self.browse_button = QPushButton("Add Files")
        self.browse_button.clicked.connect(self.choose_source_files)
        self.directory_button = QPushButton("Add Directory")
        self.directory_button.clicked.connect(self.choose_directory)
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(self.remove_selected)
        self.output_button = QPushButton("Choose Output Directory")
        self.output_button.clicked.connect(self.choose_output_dir)
        self.convert_button = QPushButton("Convert Queue")
        self.convert_button.clicked.connect(self.start_conversion)
        self.regenerate_button = QPushButton("Regenerate All")
        self.regenerate_button.setToolTip("Rescan folders and convert every document with its narration settings.")
        self.regenerate_button.clicked.connect(lambda: self.start_conversion(regenerate=True))
        self.clear_output_button = QPushButton("Clear Output and Regenerate")
        self.clear_output_button.setToolTip("Delete this queue’s MP3s before converting every document again.")
        self.clear_output_button.clicked.connect(lambda: self.start_conversion(clear_output=True))
        self.stop_queue_button = QPushButton("Stop Queue")
        self.stop_queue_button.clicked.connect(self.stop_queue)

        self.play_button = QPushButton("Play")
        self.play_button.clicked.connect(self.play)
        self.play_button.setEnabled(False)

        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(self.pause)
        self.pause_button.setEnabled(False)

        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.setEnabled(False)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status_label = QLabel("Add files or a directory to build a narration queue.")
        self.status_label.setWordWrap(True)

        self.queue_list = QTreeWidget()
        self.queue_list.setRootIsDecorated(False)
        self.queue_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.queue_list.setHeaderLabels(["Document", "Model", "Voice", "Status"])
        self.queue_list.setUniformRowHeights(True)
        self.queue_list.setAlternatingRowColors(True)
        header = self.queue_list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        self.queue_list.setColumnWidth(2, 145)
        self.queue_list.setColumnWidth(3, 125)
        self.queue_list.currentItemChanged.connect(self.queue_selection_changed)
        self.queue_list.itemSelectionChanged.connect(self._update_remove_button)

        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.playbackStateChanged.connect(self.update_playback_buttons)

        imports = QHBoxLayout()
        imports.addWidget(self.browse_button)
        imports.addWidget(self.directory_button)
        imports.addStretch()
        imports.addWidget(self.remove_button)

        form = QFormLayout()
        form.addRow("Output directory", self.row(self.output_dir_edit, self.output_button, self.clear_output_button))
        form.addRow("Model", self.row(
            self.model_combo, self.moderation_label, self.refresh_button, self.apply_model_button
        ))
        voice_row = self.row(self.voice_combo, self.apply_voice_button)
        voice_row.layout().setStretch(0, 1)
        form.addRow("Voice", voice_row)
        form.addRow("Output MP3", self.output_file_edit)
        form.addRow("", self.review_html_check)

        controls = QHBoxLayout()
        controls.addWidget(self.convert_button)
        controls.addWidget(self.regenerate_button)
        controls.addWidget(self.stop_queue_button)
        controls.addWidget(self.play_button)
        controls.addWidget(self.pause_button)
        controls.addWidget(self.stop_button)

        layout = QVBoxLayout()
        layout.addLayout(imports)
        layout.addWidget(self.queue_list, 1)
        layout.addLayout(form)
        layout.addWidget(self.progress)
        layout.addWidget(self.status_label)
        layout.addLayout(controls)

        central = QWidget()
        central.setLayout(layout)
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(central)
        self.setCentralWidget(scroll)
        self.activate_project(TtsProject(), None)
        QTimer.singleShot(0, self, self.refresh_models)
        # Use the styled queue and controls to size the window. The scroll
        # area's own size hint is capped and can underestimate the content.
        self.ensurePolished()
        layout.activate()
        preferred = self.sizeHint() - scroll.sizeHint() + central.sizeHint()
        available = qt_window.available_screen_geometry(self)
        if available is not None and preferred.height() > available.height():
            preferred.setWidth(preferred.width() + scroll.verticalScrollBar().sizeHint().width())
        self.resize(preferred)
        qt_window.fit_window_to_available_screen(self, center=True)

    def apply_style(self, theme="dark"):
        """Apply the selected GUI style."""
        self.setStyleSheet(theme_stylesheet(
            """
            QMainWindow,
            QWidget {
                background: #202124;
                color: #f1f3f4;
                font-size: 14px;
            }

            QLineEdit,
            QComboBox,
            QTreeWidget {
                background: #2f3136;
                border: 1px solid #4b4f58;
                border-radius: 4px;
                color: #f1f3f4;
                padding: 7px;
                selection-background-color: #2f80ed; selection-color: palette(highlighted-text);
            }

            QTreeWidget {
                alternate-background-color: #292b2f;
                min-height: 150px;
            }

            QHeaderView::section {
                background: #3c4043;
                color: #f1f3f4;
                padding: 6px;
                border: none;
            }

            QTreeWidget::item {
                padding: 5px;
            }

            QLineEdit:read-only {
                background: #292b2f;
                color: #d6d9df;
            }

            QPushButton {
                background: #3c4043;
                border: 1px solid #5f6368;
                border-radius: 4px;
                color: #f1f3f4;
                padding: 8px 14px;
            }

            QPushButton:hover {
                background: #4b4f58;
            }

            QPushButton:disabled {
                color: #8b9098;
                background: #2a2c30;
            }

            QLabel {
                color: #c9d1d9;
            }

            QProgressBar {
                background: #2f3136;
                border: 1px solid #4b4f58;
                border-radius: 4px;
                color: #f1f3f4;
                min-height: 22px;
                text-align: center;
            }

            QProgressBar::chunk {
                background: #2f80ed;
                border-radius: 3px;
            }
            """, theme
        ))

    @staticmethod
    def row(*widgets):
        """Return a horizontal row for a form field."""
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in widgets:
            layout.addWidget(widget)
        container = QWidget()
        container.setLayout(layout)
        return container

    def new_project(self):
        """Create a project folder in the suite project directory."""
        name, accepted = choose_project_name(self, "New Project")
        if not accepted or not self.confirm_project_change():
            return False
        try:
            project, path = TtsProject.create(project_directory(create=True), name, copy_sources=True)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "New project failed", str(exc))
            return False
        self.activate_project(project, path)
        return True

    def open_project(self, *, path=None):
        """Browse from the projects folder and open the selected JSON manifest."""
        if path is None:
            filename, _ = QFileDialog.getOpenFileName(
                self, "Open Text to Speech Project", str(project_directory()),
                "Text to Speech projects (*.venice-tts-project.json *.venice-suite.json);;JSON files (*.json)",
            )
        else:
            filename = str(path)
        if not filename:
            return False
        path = Path(filename)
        try:
            project = TtsProject.load(path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Open project failed", str(exc))
            return False
        if not self.confirm_project_change():
            return False
        self.activate_project(project, path)
        return True

    def activate_project(self, project, path):
        """Replace the queue and restore its settings without starting a conversion."""
        self.player.stop()
        self.player.setSource(QUrl())
        self.project = project
        self.project_path = path
        self.dirty = False
        self.setWindowModified(False)
        self.setWindowTitle(f"Text to Speech — {path.parent.name}[*]" if path else "Text to Speech[*]")
        if not path:
            project.output_dir = output_directory("audio")
        self.output_dir_edit.setText(str(project.output_dir or ""))
        self.queue_list.blockSignals(True)
        self.queue_list.clear()
        self.populate_rows()
        self.queue_list.setCurrentItem(self.queue_list.topLevelItem(0))
        self.queue_list.blockSignals(False)
        self.queue_selection_changed()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status_label.setText(
            f"{len(project.jobs)} documents in {path}" if path
            else "Add files or a directory to build a narration queue."
        )

    def save_project(self):
        """Save the current queue or prompt for a new manifest."""
        if self.project_path is None:
            return self.save_project_as()
        return self.write_project(self.project_path)

    def save_project_as(self):
        """Copy the queue, source documents and completed audio to a new project."""
        name, accepted = choose_project_name(self, "Save Text to Speech Project")
        if not accepted:
            return False
        try:
            project, path = TtsProject.create(project_directory(create=True), name, copy_sources=True)
            project.directories = list(self.project.directories)
            project.jobs = deepcopy(self.project.jobs)
            for job in project.jobs:
                job.origin = job.origin or job.source
                job.source = project_asset(path.parent, job.source, document_folder(job.source), reuse=False)
                if job.output.is_file():
                    project_asset(path.parent, job.output, "audio")
                job.output = project.output_dir / job.output.name
            project.save(path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Save project failed", str(exc))
            return False
        self.activate_project(project, path)
        return True

    def write_project(self, path):
        """Keep the previous manifest and mark the queue dirty if saving fails."""
        try:
            self.project.save(path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Save project failed", str(exc))
            return False
        self.project_path = path
        self.setWindowTitle(f"Text to Speech — {path.parent.name}[*]")
        self.dirty = False
        self.setWindowModified(False)
        return True

    def project_changed(self):
        """Persist edits and worker status changes for a named project."""
        self.dirty = True
        self.setWindowModified(True)
        if self.project_path:
            self.write_project(self.project_path)

    def confirm_project_change(self):
        """Protect unsaved changes before leaving the active queue."""
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self, "Unsaved queue", "Save the current queue as a project?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save,
        )
        return answer == QMessageBox.Discard or (answer == QMessageBox.Save and self.save_project())

    def close_project(self):
        """Return to an empty standalone queue."""
        if self.confirm_project_change():
            self.activate_project(TtsProject(), None)

    def choose_source_files(self):
        """Add individual documents to the queue in the chosen order."""
        filenames, _ = QFileDialog.getOpenFileNames(
            self, "Add Files", self.settings.value(SOURCE_DIR_SETTING, "", str),
            "Supported files (*.txt *.md *.html *.htm);;All files (*)",
        )
        if filenames:
            self.settings.setValue(SOURCE_DIR_SETTING, str(Path(filenames[0]).parent))
            self.add_files(filenames)

    def choose_directory(self):
        """Add supported documents from a folder and its descendants."""
        directory = QFileDialog.getExistingDirectory(
            self, "Add Directory", self.settings.value(SOURCE_DIR_SETTING, "", str),
        )
        if directory:
            self.settings.setValue(SOURCE_DIR_SETTING, directory)
            self._add_documents(self.project.add_directory, directory)

    def add_files(self, filenames):
        """Stage new documents with the currently displayed narration settings."""
        self._add_documents(self.project.add_files, filenames)

    def _narration_settings(self):
        """Return the displayed settings for newly discovered documents."""
        model = self.current_model()
        return dict(model=model, voice=self.voice_combo.currentText().strip(),
                    response_format=self.models[model].response_format,
                    review_html=self.review_html_check.isChecked())

    def _add_documents(self, add, paths):
        model = self.current_model()
        if not self.voice_supported(model, self.voice_combo.currentText().strip()):
            QMessageBox.warning(self, "Choose speech settings", "Select an available model and a voice.")
            return
        start = len(self.project.jobs)
        directory_count = len(self.project.directories)
        try:
            count = add(paths, **self._narration_settings())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Add files failed", str(exc))
            return
        if not count:
            self.status_label.setText("No new supported documents found.")
            if len(self.project.directories) != directory_count:
                self.set_processing(False)
                self.project_changed()
            return
        self.output_dir_edit.setText(str(self.project.output_dir))
        self.populate_rows()
        self.queue_list.setCurrentItem(self.queue_list.topLevelItem(start))
        self.status_label.setText(f"Added {count} file(s). Select a row to edit its model and voice.")
        self.project_changed()

    def populate_rows(self):
        """Append rows for newly loaded or added documents."""
        for index in range(self.queue_list.topLevelItemCount(), len(self.project.jobs)):
            self.queue_list.addTopLevelItem(QTreeWidgetItem())
            self.update_row(index)

    def _update_remove_button(self):
        self.remove_button.setEnabled(self.thread is None and self.queue_list.selectionModel().hasSelection())

    def remove_selected(self):
        """Remove all selected queue entries while retaining their sources and audio."""
        rows = sorted(index.row() for index in self.queue_list.selectionModel().selectedRows())
        if self.thread is not None or not rows:
            return
        self.queue_list.blockSignals(True)
        for row in reversed(rows):
            self.project.jobs.pop(row)
            self.queue_list.takeTopLevelItem(row)
        next_row = min(rows[0], len(self.project.jobs) - 1)
        self.queue_list.setCurrentItem(self.queue_list.topLevelItem(next_row))
        self.queue_list.blockSignals(False)
        self.queue_selection_changed()
        self.project_changed()

    def refresh_storage_defaults(self):
        """Use the new audio default when there is no active queue or project."""
        if not self.project_path and not self.project.jobs:
            self.project.output_dir = output_directory("audio")
            self.output_dir_edit.setText(str(self.project.output_dir))

    def choose_output_dir(self):
        """Choose a new destination, keeping existing audio files in place."""
        if self.project_path:
            return
        dirname = QFileDialog.getExistingDirectory(self, "Choose Output Directory", self.output_dir_edit.text())
        if not dirname or Path(dirname) == self.project.output_dir:
            return
        if self.project.jobs and QMessageBox.question(
            self, "Change output directory", "Queue all documents for the new directory? Existing MP3s stay in place.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        directory = Path(dirname)
        if any((directory / job.output.name).exists() for job in self.project.jobs):
            QMessageBox.warning(self, "Output conflict", "Choose a directory without matching MP3 filenames.")
            return
        self.project.output_dir = directory
        self.output_dir_edit.setText(dirname)
        for index, job in enumerate(self.project.jobs):
            job.output = directory / job.output.name
            job.status, job.error = "queued", ""
            self.update_row(index)
        self.queue_selection_changed()
        self.project_changed()

    def refresh_models(self):
        """Fetch the public speech catalog without blocking the queue or the UI."""
        self.refresh_button.setEnabled(False)
        self.refresh_button.setText("Loading…")
        request = QNetworkRequest(QUrl(f"{API_BASE_URL}/models?type=tts"))
        request.setTransferTimeout(10000)
        reply = self.network.get(request)
        reply.finished.connect(self.models_loaded)

    def models_loaded(self):
        """Apply a valid catalog and retain the previous choices when discovery fails."""
        reply = self.sender()
        self.refresh_button.setText("Refresh Models")
        self.refresh_button.setEnabled(self.thread is None)
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise TextToSpeechError(reply.errorString())
            models = parse_speech_models(json.loads(bytes(reply.readAll())))
        except (ValueError, TextToSpeechError) as exc:
            LOGGER.warning("Speech model discovery failed: %s", exc)
            self.refresh_button.setText("Retry Models")
            self.refresh_button.setToolTip("Catalog unavailable. Using the previous model list.")
            return
        finally:
            reply.deleteLater()

        self.refresh_button.setToolTip("")
        self.models = models
        self.restore_saved_model()
        for index in range(len(self.project.jobs)):
            self.update_row(index)

    def open_resource(self, key):
        """Select an existing job or stage a story response with the displayed speech settings."""
        record = available_resources(self.project_path).get(key)
        if record is None:
            raise ValueError("Refresh Resources and choose an available file.")
        path = self.project_path.parent / key
        for index, job in enumerate(self.project.jobs):
            if path in (job.source, job.output):
                self.queue_list.setCurrentItem(self.queue_list.topLevelItem(index))
                return
        if record["type"] in ("markdown", "html"):
            self.add_files([path])
        else:
            self.status_label.setText(f"{path.name} is no longer in the queue.")

    def selected_job(self):
        """Return the document being edited, if any."""
        index = self.queue_list.indexOfTopLevelItem(self.queue_list.currentItem())
        return self.project.jobs[index] if 0 <= index < len(self.project.jobs) else None

    def current_model(self):
        """Return the selected Venice model ID."""
        return self.model_combo.currentData()

    def restore_saved_model(self):
        """Restore the selected document's model even when the catalog is unavailable."""
        job = self.selected_job()
        selected = job.model if job else self.settings.value(TTS_MODEL_SETTING, TTS_MODELS[0], str)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for model, info in self.models.items():
            self.model_combo.addItem(info.label, model)
        if job and selected not in self.models:
            self.model_combo.addItem(f"{selected} (unavailable)", selected)
        self.model_combo.setCurrentIndex(max(0, self.model_combo.findData(selected)))
        self.model_combo.blockSignals(False)
        self.update_voice_options(job.voice if job else None)

    def model_selection_changed(self):
        """Assign the selected model and a matching voice to just the current row."""
        model = self.current_model()
        if model not in self.models:
            self._update_bulk_controls()
            return
        self.settings.setValue(TTS_MODEL_SETTING, model)
        self.update_voice_options()
        self.update_assignment()

    def voice_supported(self, model, voice):
        """Check a saved voice ID against the model, including older Kokoro aliases."""
        info = self.models.get(model)
        if not info:
            return False
        if model == DEFAULT_MODEL and voice not in info.voices:
            voice = VENICE_VOICE_ALIASES.get(voice, voice)
        return info.accepts_voice(voice)

    def update_voice_options(self, voice=None):
        """Populate the matching voices without replacing a saved custom voice ID."""
        model = self.current_model()
        info = self.models.get(model)
        status = {True: "Yes", False: "No", None: "Unknown"}[info.uncensored if info else None]
        self.moderation_label.setText(f"Uncensored: {status}")
        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        self.voice_combo.setEditable(bool(info and (info.supports_custom_voice_id or info.voice_cloning)))
        if info:
            self.voice_combo.addItems(info.voices)
            if voice is None:
                default = normalize_voice(default_voice_for_model(model), model)
                saved = self.settings.value(f"{TTS_VOICE_SETTING_PREFIX}/{model}", default, str)
                voice = saved if info.accepts_voice(saved) else info.voices[0]
        if voice and not self.voice_combo.isEditable() and self.voice_combo.findText(voice) < 0:
            self.voice_combo.addItem(voice)
        self.voice_combo.setCurrentText(voice or "")
        self.voice_combo.blockSignals(False)
        self._update_bulk_controls()

    def _update_bulk_controls(self):
        """Require an available model and a usable fallback voice for queue edits."""
        enabled = (
            self.model_combo.isEnabled() and bool(self.project.jobs)
            and self.voice_supported(self.current_model(), self.voice_combo.currentText().strip())
        )
        self.apply_model_button.setEnabled(enabled)
        self.apply_voice_button.setEnabled(enabled)

    def remember_voice(self, voice):
        """Keep voice preferences per model and update the selected document."""
        self._update_bulk_controls()
        info = self.models.get(self.current_model())
        if info and self.voice_supported(self.current_model(), voice.strip()):
            self.settings.setValue(f"{TTS_VOICE_SETTING_PREFIX}/{self.current_model()}", voice.strip())
            self.update_assignment()

    def review_changed(self, checked):
        """Remember the HTML review preference for this document and new imports."""
        self.settings.setValue(REVIEW_HTML_SETTING, checked)
        self.update_assignment()

    def update_assignment(self):
        """Requeue a changed document while leaving all other assignments intact."""
        job = self.selected_job()
        model = self.current_model()
        if not job or model not in self.models or self.thread is not None:
            return
        voice = self.voice_combo.currentText().strip()
        review = self.review_html_check.isChecked()
        if not self.voice_supported(model, voice):
            return
        index = self.queue_list.indexOfTopLevelItem(self.queue_list.currentItem())
        if self._assign_job(index, model, voice, review):
            self.update_playback_target()
            self.set_processing(False)
            self.project_changed()

    def apply_to_queue(self, *, use_one_voice):
        """Apply the displayed model to every document, optionally sharing its voice."""
        model = self.current_model()
        voice = self.voice_combo.currentText().strip()
        if self.thread is not None or not self.voice_supported(model, voice):
            return
        changed = 0
        for index, job in enumerate(self.project.jobs):
            job_voice = voice
            if not use_one_voice and self.voice_supported(model, job.voice):
                job_voice = job.voice
            if self._assign_job(index, model, job_voice, job.review_html):
                changed += 1
        if changed:
            self.set_processing(False)
            self.project_changed()
        self.status_label.setText(f"Updated {changed} of {len(self.project.jobs)} documents.")

    def _assign_job(self, index, model, voice, review):
        """Requeue a document only when its narration settings change."""
        job = self.project.jobs[index]
        if (job.model, job.voice, job.review_html) == (model, voice, review):
            return False
        job.model, job.voice, job.review_html = model, voice, review
        job.response_format = self.models[model].response_format
        job.status, job.error = "queued", ""
        self.update_row(index)
        return True

    def update_row(self, index):
        """Display the document's identity, settings and current conversion state."""
        job = self.project.jobs[index]
        row = self.queue_list.topLevelItem(index)
        info = self.models.get(job.model)
        status = job.status.title()
        if not job.source.is_file():
            status = "Missing file"
        elif not info and job.status != "done":
            status = "Unavailable"
        elif info and not self.voice_supported(job.model, job.voice) and job.status != "done":
            status = "Check voice"
        row.setText(0, job.source.name)
        row.setText(1, info.label if info else job.model)
        row.setText(2, job.voice)
        row.setText(3, status)
        row.setToolTip(0, str(job.source))
        row.setToolTip(1, job.model)
        row.setToolTip(3, job.error or str(job.output))

    def queue_selection_changed(self):
        """Show the selected document's settings and its playback target."""
        job = self.selected_job()
        self.restore_saved_model()
        self.review_html_check.blockSignals(True)
        self.review_html_check.setChecked(
            job.review_html if job else self.settings.value(REVIEW_HTML_SETTING, True, bool)
        )
        self.review_html_check.blockSignals(False)
        self.update_playback_target()
        self.set_processing(self.thread is not None)

    def playable(self):
        """Return whether a completed MP3 exists for the selected document."""
        job = self.selected_job()
        return bool(job and job.status == "done" and job.output.is_file())

    def update_playback_target(self):
        """Stop playback when switching away from a completed document."""
        job = self.selected_job()
        self.output_file_edit.setText(str(job.output) if job else "")
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(job.output)) if self.playable() else QUrl())
        self.update_playback_buttons(self.player.playbackState())

    def start_conversion(self, *, regenerate=False, clear_output=False):
        """Convert pending documents or regenerate all, optionally deleting existing MP3s first."""
        if self.thread is not None:
            return
        regenerate = regenerate or clear_output
        job = self.selected_job()
        if job and self.voice_combo.currentText().strip() != job.voice:
            QMessageBox.warning(self, "Invalid voice", "Choose a supported voice for the selected document.")
            return
        try:
            new_files = scan_directories(
                self.project, exclude=self.project.output_dir if self.project.in_production or self.project.source_root else None,
                skip_missing=self.project.in_production,
            )
        except OSError as exc:
            QMessageBox.warning(self, "Directory scan failed", str(exc))
            return
        if new_files and not self.voice_supported(self.current_model(), self.voice_combo.currentText().strip()):
            QMessageBox.warning(self, "Choose speech settings", "Select a supported model and voice for new files.")
            return
        if regenerate:
            count = len(self.project.jobs) + len(new_files)
            message = f"Send new speech requests for {count} documents? Venice may charge for these requests."
            if clear_output:
                message = (
                    f"Permanently delete every MP3 assigned to this queue in\n{self.project.output_dir}\n"
                    "before starting conversion? Deleted recordings will be lost even if conversion fails.\n\n"
                    f"{message}"
                )
            else:
                message += " Each successful conversion replaces its MP3."
            if QMessageBox.question(
                self, self.clear_output_button.text() if clear_output else self.regenerate_button.text(),
                message, QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            ) != QMessageBox.Yes:
                return
        if new_files:
            try:
                self.project.add_files(new_files, **self._narration_settings())
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Add files failed", str(exc))
                return
            self.output_dir_edit.setText(str(self.project.output_dir))
            self.populate_rows()
            if job is None:
                self.queue_list.setCurrentItem(self.queue_list.topLevelItem(0))
        self._stop_requested.clear()
        for index, job in enumerate(self.project.jobs):
            if job.status == "failed" or (regenerate and job.status == "done"):
                job.status, job.error = "queued", ""
                self.update_row(index)
        if regenerate:
            self.update_playback_target()
        if clear_output and not self._clear_outputs():
            self.set_processing(False)
            return
        self.process_next_queue_item()

    def _clear_outputs(self):
        """Save the pending queue before deleting its assigned recordings."""
        self.project_changed()
        if self.project_path and self.dirty:
            return False
        for job in self.project.jobs:
            try:
                job.output.unlink(missing_ok=True)
            except OSError as exc:
                self.status_label.setText("Output removal stopped. The queue is ready to retry.")
                QMessageBox.warning(self, "Clear Output and Regenerate", f"Could not remove {job.output}\n{exc}")
                return False
        return True

    def stop_queue(self):
        """Stop after the active request returns and keep unfinished documents queued."""
        if self.thread is not None:
            self._stop_requested.set()
            self.stop_queue_button.setEnabled(False)
            self.status_label.setText("Stopping after the current request…")

    def process_next_queue_item(self):
        """Run one queued document at a time, skipping missing or unavailable inputs."""
        if self.thread is not None:
            return
        for index, job in enumerate(self.project.jobs):
            if job.status != "queued":
                continue
            if not job.source.is_file():
                self.conversion_failed(index, "Source file is missing.")
                continue
            if job.model not in self.models:
                self.conversion_failed(index, "Model unavailable. Refresh Models or select another model.")
                continue
            if not self.voice_supported(job.model, job.voice):
                self.conversion_failed(index, "Select a voice supported by this model.")
                continue
            job.status = "running"
            job.response_format = self.models[job.model].response_format
            self.update_row(index)
            self.project_changed()
            if self.project.in_production and self.dirty:
                job.status = "queued"
                self.update_row(index)
                return
            self.progress.setRange(0, 0)
            self.status_label.setText(f"Starting {job.source.name}…")
            self.thread = QThread(self)
            self.worker = TtsWorker(index, job, stop_requested=self._stop_requested)
            self.worker.moveToThread(self.thread)
            self.thread.started.connect(self.worker.run)
            self.worker.progress_changed.connect(self.update_progress)
            self.worker.failed.connect(self.conversion_failed)
            self.worker.finished.connect(self.conversion_finished)
            self.worker.cancelled.connect(self.conversion_cancelled)
            self.worker.failed.connect(self.thread.quit)
            self.worker.finished.connect(self.thread.quit)
            self.worker.cancelled.connect(self.thread.quit)
            self.thread.finished.connect(self.worker.deleteLater)
            self.thread.finished.connect(self.clear_thread)
            self.thread.finished.connect(self.thread.deleteLater)
            self.set_processing(True)
            self.thread.start()
            return
        self.set_processing(False)
        self.status_label.setText(self.queue_summary())

    def update_progress(self, queue_index, current, total, message):
        """Show conversion progress for the active document."""
        if self._stop_requested.is_set():
            return
        self.progress.setRange(0, total)
        self.progress.setValue(current)
        self.status_label.setText(f"{self.project.jobs[queue_index].source.name} — {message}")

    def conversion_finished(self, queue_index, output_file):
        """Record completion and make the selected output available for playback."""
        job = self.project.jobs[queue_index]
        job.status, job.error = "done", ""
        self.update_row(queue_index)
        self.project_changed()
        if self.selected_job() is job:
            self.update_playback_target()
        self.status_label.setText(f"Saved {output_file}")
        self.progress.setValue(self.progress.maximum())

    def conversion_failed(self, queue_index, message):
        """Record the failure and retain the entry for a later retry."""
        job = self.project.jobs[queue_index]
        job.status, job.error = "failed", message
        self.update_row(queue_index)
        self.project_changed()
        self.status_label.setText(f"Conversion failed for {job.source.name}.")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)

    def conversion_cancelled(self, queue_index):
        """Return the interrupted document to the queue for the next run."""
        self.project.jobs[queue_index].status = "queued"
        self.update_row(queue_index)
        self.project_changed()

    def clear_thread(self):
        """Release the worker and advance only if the queue is still running."""
        # Qt can still be deleting the worker after emitting finished. Keep both
        # Python references alive until the thread has completed that cleanup.
        self.thread.wait()
        self.thread = None
        self.worker = None
        if self._stop_requested.is_set():
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
            self.set_processing(False)
            self.status_label.setText("Queue stopped. Select Convert Queue to resume.")
            return
        self.process_next_queue_item()

    def queue_summary(self):
        """Return a compact summary of completed queue work."""
        done = sum(job.status == "done" for job in self.project.jobs)
        failed = sum(job.status == "failed" for job in self.project.jobs)
        return f"Queue complete. {done} done, {failed} failed."

    def play(self):
        """Play the generated MP3."""
        output_file = self.output_file_edit.text().strip()
        if self.playable() and output_file:
            self.player.setSource(QUrl.fromLocalFile(output_file))
            self.player.play()

    def pause(self):
        """Pause playback."""
        self.player.pause()

    def stop(self):
        """Stop playback."""
        self.player.stop()

    def update_playback_buttons(self, state):
        """Enable playback controls based on player state."""
        has_file = self.playable()
        self.play_button.setEnabled(has_file and state != QMediaPlayer.PlayingState)
        self.pause_button.setEnabled(has_file and state == QMediaPlayer.PlayingState)
        self.stop_button.setEnabled(has_file and state != QMediaPlayer.StoppedState)

    def set_processing(self, processing):
        """Lock queue mutations while the worker holds a row index."""
        for action in self.project_actions:
            action.setEnabled(not processing)
        for control in (self.browse_button, self.directory_button,
                        self.model_combo, self.voice_combo):
            control.setEnabled(not processing)
        self.output_button.setEnabled(not processing and not self.project_path)
        self.refresh_button.setEnabled(not processing and self.refresh_button.text() != "Loading…")
        job = self.selected_job()
        self.review_html_check.setEnabled(
            not processing and (job is None or job.source.suffix.lower() in {".html", ".htm"})
        )
        self.remove_button.setEnabled(not processing and self.queue_list.selectionModel().hasSelection())
        self.stop_queue_button.setEnabled(processing and not self._stop_requested.is_set())
        self.clear_output_button.setEnabled(not processing and bool(self.project.jobs))
        self._update_bulk_controls()
        self.convert_button.setEnabled(
            not processing and (bool(self.project.directories) or any(job.status != "done" for job in self.project.jobs))
        )
        self.regenerate_button.setEnabled(
            not processing and any(job.status == "done" for job in self.project.jobs)
        )

    def closeEvent(self, event):
        """Keep the application open while its conversion queue is processing."""
        if self.thread is not None:
            QMessageBox.warning(self, "Conversion in progress",
                                "Wait for the audio conversion to finish before quitting.")
            event.ignore()
            return
        if not self.confirm_project_change():
            event.ignore()
            return
        self.player.stop()
        super().closeEvent(event)


def configure_logging():
    """Write TTS diagnostics to a local log file and stderr."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    LOGGER.info("Starting venice-ai-tts; log_file=%s", LOG_FILE)


def main():
    """Run the Venice AI text-to-speech GUI."""
    configure_logging()
    app = QApplication(sys.argv)
    window = TextToSpeechWindow()
    if sys.argv[1:2] == ["--project"]:
        open_startup_project(app, window.open_project)
    elif len(sys.argv) > 1:
        try:
            path = manifest_path(sys.argv[1])
            window.activate_project(TtsProject.load(path), path)
            if len(sys.argv) > 2:
                window.open_resource(sys.argv[2])
        except (OSError, ValueError) as exc:
            QMessageBox.warning(window, "Could not open project", str(exc))
            return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
