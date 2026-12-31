#!/usr/bin/env python3
"""Preview queued documents, convert text to MP3 and play the results in Qt."""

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

from PySide6.QtCore import QFile, QObject, QSettings, QSignalBlocker, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QTextCharFormat, QTextCursor, QTextDocument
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
    QMenu,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from markdown import markdown

from modules.document_queue import document_folder, write_new_file
from modules.html_text_extractor import extract_text, extract_text_from_html, read_html
from modules import qt_window
from modules.suite_storage import project_directory, output_directory
from modules.qt_menus import RecentProjects, add_about_menu, add_full_screen_menu, add_quit_action, choose_project_name, open_startup_project
from modules.qt_theme import add_theme_menu, theme_stylesheet
from modules.report_style_gui import ReportStyleControls
from modules.tts_project import SpeechJob, TtsProject
from modules.video_project import project_asset
from modules.venice_budget import ProjectBudget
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
    text_to_mp3,
    voices_for_model,
)


ORGANIZATION_NAME = "venice-ai-tools"
APPLICATION_NAME = "venice-ai-tts"
SOURCE_DIR_SETTING = "paths/source_dir"
REVIEW_HTML_SETTING = "html/review_extracted_text"
TTS_MODEL_SETTING = "tts/model"
TTS_VOICE_SETTING_PREFIX = "tts/voice"
DIRECT_TEXT = -1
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

    def __init__(self, queue_index, job, *, stop_requested=None, budget=None, text=None):
        super().__init__()
        self.queue_index = queue_index
        self.job = job
        self.text = text
        self.budget = budget
        self.stop_requested = stop_requested if stop_requested is not None else Event()

    def run(self):
        """Publish the completed MP3 only after every chunk succeeds."""
        job = self.job
        try:
            self._check_stop()
            job.output.parent.mkdir(parents=True, exist_ok=True)
            # Isolate temporary chunks and HTML review text from other jobs and inputs.
            with tempfile.TemporaryDirectory(dir=job.output.parent) as staging:
                output = Path(staging) / job.output.name
                if self.text is None:
                    self._convert_document(output)
                else:
                    self._convert_text(output)
        except _ConversionStopped:
            self.cancelled.emit(self.queue_index)
            return
        except (OSError, ValueError, TextToSpeechError, CredentialError) as exc:
            if self.stop_requested.is_set():
                self.cancelled.emit(self.queue_index)
                return
            LOGGER.exception("TTS conversion failed: source=%s", job.source)
            self.failed.emit(self.queue_index, str(exc))
            return
        self.finished.emit(self.queue_index, str(job.output))

    def _convert_document(self, output):
        job = self.job
        text_file, _, cleanup = prepare_source_text(
            job.source, output.parent, self.emit_progress, review_html=job.review_html,
        )
        try:
            self._check_stop()
            text_file_to_mp3(
                text_file, output, job.voice, model=job.model, response_format=job.response_format,
                progress_callback=self.emit_progress, budget=self.budget,
            )
            self._check_stop()
            output.replace(job.output)
        finally:
            if cleanup:
                text_file.unlink(missing_ok=True)

    def _convert_text(self, output):
        job = self.job
        text_to_mp3(
            self.text, output, job.voice, model=job.model, response_format=job.response_format,
            progress_callback=self.emit_progress, source_description=str(job.source),
        )
        self._check_stop()
        # Publish both names exclusively even if another process created a file during synthesis.
        write_new_file(job.source, self.text.encode("utf-8"))
        try:
            write_new_file(job.output, output.read_bytes())
        except OSError:
            job.source.unlink(missing_ok=True)
            raise

    def _check_stop(self):
        if self.stop_requested.is_set():
            raise _ConversionStopped

    def emit_progress(self, current, total, message):
        """Check for a stop before each speech request and report progress."""
        self._check_stop()
        self.progress_changed.emit(self.queue_index, current, total, message)


def _markdown_html(source_file):
    try:
        text = source_file.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TextToSpeechError(f"Markdown input must be UTF-8: {source_file}") from exc
    return markdown(text, extensions=["fenced_code", "tables"])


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
            extracted_text = extract_text_from_html(_markdown_html(source_file), source=source_file)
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


class SourcePreview(QTextBrowser):
    """Read-only rendering of a queued document with local, document-relative images."""

    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.document().setDocumentMargin(16)

    def loadResource(self, resource_type, name):
        """Resolve images beside the source without following external links or loading remote files."""
        if resource_type != QTextDocument.ImageResource:
            return None
        base = self.document().baseUrl()
        url = base.resolved(name)
        if not base.isLocalFile() or not url.isLocalFile():
            return None
        try:
            folder = Path(base.toLocalFile()).resolve()
            path = Path(url.toLocalFile()).resolve()
        except (OSError, RuntimeError):
            return None
        if not path.is_relative_to(folder) or not path.is_file():
            return None
        return super().loadResource(resource_type, url)

    def show_source(self, path, style):
        """Render the selected file with the project's preview style, leaving the source intact."""
        self.document().setBaseUrl(QUrl.fromLocalFile(str(path.parent) + os.sep))
        suffix = path.suffix.lower()
        if suffix == ".md":
            self.setHtml(_markdown_html(path))
        elif suffix in (".htm", ".html"):
            self.setHtml(read_html(path))
        else:
            self.setPlainText(path.read_text(encoding="utf-8-sig"))

        foreground, background = style.colors
        document = self.document()
        frame = document.rootFrame()
        for section in (frame, *frame.childFrames()):
            page = section.frameFormat()
            page.setBackground(QColor(background))
            section.setFrameFormat(page)
        # Apply the user's choices after parsing so embedded HTML styles cannot
        # override the selected font. Keep the document's headings and emphasis.
        format_ = QTextCharFormat()
        if style.font_family:
            format_.setFontFamilies([style.font_family])
        if style.font_size:
            format_.setFontPointSize(style.font_size)
        cursor = QTextCursor(document)
        cursor.select(QTextCursor.Document)
        cursor.mergeCharFormat(format_)
        # Preserve highlighted spans and table headers with their own background.
        # Collect positions first because formatting invalidates block iterators.
        ranges = []
        block = document.begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                if fragment.charFormat().background().style() == Qt.NoBrush:
                    ranges.append((fragment.position(), fragment.length()))
                iterator += 1
            block = block.next()
        color = QTextCharFormat()
        color.setForeground(QColor(foreground))
        cursor.beginEditBlock()
        for start, length in ranges:
            cursor.setPosition(start)
            cursor.setPosition(start + length, QTextCursor.KeepAnchor)
            cursor.mergeCharFormat(color)
        cursor.endEditBlock()


class TextToSpeechWindow(QMainWindow):
    """Manage narration projects, per-document voices and MP3 playback."""

    def __init__(self):
        super().__init__()
        self.thread = None
        self.worker = None
        self._last_output = None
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
        add_quit_action(self, file_menu, budget_root=lambda: self.project_path.parent if self.project_path else None)
        self.recent_projects = RecentProjects(
            self.file_menu, self.settings, self.project_actions[1], self.open_project, kind="venice-tts"
        )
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
        self.directory_button.setToolTip("Add supported files from this folder and its subfolders now.")
        self.directory_button.clicked.connect(self.choose_directory)
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(self.remove_selected)
        self.output_button = QPushButton("Choose Output Directory")
        self.output_button.clicked.connect(self.choose_output_dir)
        self.convert_button = QPushButton("Convert Queue")
        self.convert_button.setToolTip("Convert queued and failed documents already in the list.")
        self.convert_button.clicked.connect(self.start_conversion)
        self.regenerate_button = QPushButton("Regenerate All")
        self.regenerate_button.setToolTip("Convert every document in the queue with its saved narration settings.")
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
        self.queue_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.queue_list.customContextMenuRequested.connect(self.queue_menu)
        self.queue_play_button = QPushButton("Play in app")
        self.queue_play_button.clicked.connect(self.play_selected)

        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.playbackStateChanged.connect(self.update_playback_buttons)

        self.tabs = QTabWidget()
        self.build_text_tab()
        self.build_queue_tab()
        self.build_player_tab()
        self.build_preview_tab()
        self.tabs.currentChanged.connect(self.tab_changed)
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.tabs)
        self.setCentralWidget(scroll)
        self.activate_project(TtsProject(), None)
        QTimer.singleShot(0, self, self.refresh_models)
        # Size the window for the largest tab, including the tab bar and menu.
        self.ensurePolished()
        preferred = self.sizeHint() - scroll.sizeHint() + self.tabs.sizeHint()
        available = qt_window.available_screen_geometry(self)
        if available is not None and preferred.height() > available.height():
            preferred.setWidth(preferred.width() + scroll.verticalScrollBar().sizeHint().width())
        self.resize(preferred)
        qt_window.fit_window_to_available_screen(self, center=True)

    def build_text_tab(self):
        """Collect standalone narration settings separately from the selected queue row."""
        self.text_tab = QWidget()
        layout = QVBoxLayout(self.text_tab)
        self.text_input = QPlainTextEdit()
        self.text_input.setPlaceholderText("Type or paste the text to narrate.")
        self.text_input.setAccessibleName("Text to narrate")
        layout.addWidget(self.text_input, 1)
        self.text_model = QComboBox()
        self.text_model.setPlaceholderText("Choose a model")
        self.text_model.currentIndexChanged.connect(self.text_model_changed)
        self.text_voice = QComboBox()
        self.text_voice.setPlaceholderText("Choose a voice")
        self.text_filename = QLineEdit()
        self.text_filename.setPlaceholderText("Example: introduction.mp3")
        self.text_directory = QLineEdit()
        self.text_browse = QPushButton("Browse…")
        self.text_browse.clicked.connect(self.choose_text_directory)
        self.text_refresh = QPushButton("Refresh Models")
        self.text_refresh.clicked.connect(self.refresh_models)
        form = QFormLayout()
        form.addRow("Model", self.row(self.text_model, self.text_refresh))
        form.addRow("Voice", self.text_voice)
        form.addRow("Filename", self.text_filename)
        form.addRow("Destination directory", self.row(self.text_directory, self.text_browse))
        layout.addLayout(form)
        self.text_status = QLabel("The MP3 and its text file will share the same name.")
        self.text_status.setTextFormat(Qt.PlainText)
        self.text_status.setWordWrap(True)
        self.text_progress = QProgressBar()
        self.text_progress.hide()
        layout.addWidget(self.text_status)
        layout.addWidget(self.text_progress)
        self.text_convert_button = QPushButton("Convert Text")
        self.text_convert_button.clicked.connect(self.convert_text)
        self.text_cancel_button = QPushButton("Cancel")
        self.text_cancel_button.clicked.connect(self.stop_queue)
        layout.addWidget(self.row(self.text_convert_button, self.text_cancel_button))
        self.restore_text_models()
        self.tabs.addTab(self.text_tab, "Text")

    def build_queue_tab(self):
        """Arrange project documents, their assignments and batch conversion controls."""
        self.queue_tab = QWidget()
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
        controls.addWidget(self.queue_play_button)

        layout = QVBoxLayout(self.queue_tab)
        layout.addLayout(imports)
        layout.addWidget(self.queue_list, 1)
        layout.addLayout(form)
        layout.addWidget(self.progress)
        layout.addWidget(self.status_label)
        layout.addLayout(controls)

        self.tabs.addTab(self.queue_tab, "Queue")

    def build_player_tab(self):
        """Provide one MP3 transport for standalone audio and completed queue items."""
        self.player_tab = QWidget()
        layout = QVBoxLayout(self.player_tab)
        layout.addStretch()
        self.player_file = QLabel("Convert text or choose Play in app on a completed queue item.")
        self.player_file.setTextFormat(Qt.PlainText)
        self.player_file.setWordWrap(True)
        layout.addWidget(self.player_file)
        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setAccessibleName("Playback position")
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setTracking(False)
        self.seek_slider.valueChanged.connect(self.player.setPosition)
        self.player_time = QLabel("00:00 / 00:00")
        layout.addWidget(self.row(self.seek_slider, self.player_time))
        layout.addWidget(self.row(self.play_button, self.pause_button, self.stop_button))
        layout.addStretch()
        self.player.positionChanged.connect(self.update_player_time)
        self.player.durationChanged.connect(self.update_player_time)
        self.player.seekableChanged.connect(self.update_playback_buttons)
        self.player.errorOccurred.connect(self.playback_error)
        self.tabs.addTab(self.player_tab, "Player")

    def build_preview_tab(self):
        """Show the currently selected source and its project-specific appearance controls."""
        self.preview_tab = QWidget()
        layout = QVBoxLayout(self.preview_tab)
        self.preview_file = QLabel()
        self.preview_file.setTextFormat(Qt.PlainText)
        self.preview_file.setWordWrap(True)
        layout.addWidget(self.preview_file)
        self.preview_style = ReportStyleControls()
        self.preview_style.changed.connect(self.preview_style_changed)
        layout.addWidget(self.preview_style)
        self.preview = SourcePreview()
        layout.addWidget(self.preview, 1)
        self.tabs.addTab(self.preview_tab, "Preview")

    def preview_style_changed(self):
        """Save the preview settings without changing narration assignments or job status."""
        self.project.preview_style = self.preview_style.value()
        if self.project_path:
            self.project_changed()
        self.update_preview()

    def update_preview(self):
        """Load the current queue source on demand and clear stale content when selection changes."""
        self.preview.clear()
        job = self.selected_job()
        self.preview_file.setText(str(job.source) if job else "Select a document in Queue to preview it.")
        if job is None or self.tabs.currentWidget() is not self.preview_tab:
            return
        try:
            self.preview.show_source(job.source, self.project.preview_style)
        except (OSError, ValueError, TextToSpeechError) as exc:
            self.preview.setPlainText(f"Cannot preview this document. {exc}")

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
            QPlainTextEdit,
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
                "Text to Speech projects (*.venice-tts-project.json);;JSON files (*.json)",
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
        self.clear_player()
        self.tabs.setCurrentWidget(self.queue_tab if path else self.text_tab)
        self.project = project
        self.project_path = path
        self.preview_style.set_value(project.preview_style)
        self.recent_projects.remember(path)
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
            project.preview_style = self.project.preview_style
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
        self.tabs.setCurrentWidget(self.queue_tab)
        model = self.current_model()
        if not self.voice_supported(model, self.voice_combo.currentText().strip()):
            QMessageBox.warning(self, "Choose speech settings", "Select an available model and a voice.")
            return
        start = len(self.project.jobs)
        directory_count = len(self.project.directories)
        try:
            count = add(paths, **self._narration_settings())
        except OSError as exc:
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
        self._remove_rows(rows)

    def _remove_rows(self, rows):
        if self.thread is not None or not rows:
            return
        self.queue_list.blockSignals(True)
        for row in reversed(rows):
            job = self.project.jobs.pop(row)
            if self.player.source().toLocalFile() == str(job.output):
                self.clear_player()
            self.queue_list.takeTopLevelItem(row)
        next_row = min(rows[0], len(self.project.jobs) - 1)
        self.queue_list.setCurrentItem(self.queue_list.topLevelItem(next_row))
        self.queue_list.blockSignals(False)
        self.queue_selection_changed()
        self.project_changed()

    def queue_menu(self, point):
        """Offer actions for the clicked document even when several rows are selected."""
        row = self.queue_list.indexOfTopLevelItem(self.queue_list.itemAt(point))
        if row < 0:
            return
        job = self.project.jobs[row]
        menu = QMenu(self.queue_list)
        remove = menu.addAction("Remove item from queue")
        delete = menu.addAction("Delete source")
        remove.setEnabled(self.thread is None)
        delete.setEnabled(self.thread is None and job.source.is_file())
        if self.playable(job):
            menu.addSeparator()
            menu.addAction("Play MP3", lambda: self.open_external_player(job.output))
            menu.addAction("Play in app", lambda: self.open_player(job.output))
        action = menu.exec(self.queue_list.viewport().mapToGlobal(point))
        if action is remove:
            self._remove_rows([row])
        elif action is delete:
            self.delete_source(row)
        menu.deleteLater()

    def delete_source(self, row):
        """Move just the queued source to the trash, keeping the row and its recording."""
        if self.thread is not None:
            return
        job = self.project.jobs[row]
        if QMessageBox.question(
            self, "Delete source", f"Move this source to the trash?\n\n{job.source}\n\n"
            "The queue entry and any MP3 will remain. Restore the source before converting it again.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        source = QFile(str(job.source))
        if not source.moveToTrash():
            QMessageBox.warning(self, "Delete source", f"Could not move {job.source} to the trash.\n{source.errorString()}")
            return
        self.update_row(row)
        if self.selected_job() is job:
            self.update_preview()
        self.status_label.setText(f"Moved {job.source.name} to the trash.")

    def open_external_player(self, path):
        """Open an MP3 in the desktop's default audio application."""
        if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(self, "Play MP3", f"Could not open {path}.")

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

    def choose_text_directory(self):
        """Choose the destination for the standalone MP3 and matching text file."""
        directory = QFileDialog.getExistingDirectory(
            self, "Choose Destination Directory", self.text_directory.text() or str(output_directory("audio")),
        )
        if directory:
            self.text_directory.setText(directory)

    def convert_text(self):
        """Validate the independent form and start a single conversion outside the queue."""
        if self.thread is not None:
            return
        text = self.text_input.toPlainText()
        model = self.text_model.currentData()
        voice = self.text_voice.currentText().strip()
        name = self.text_filename.text().strip()
        if name.lower().endswith(".mp3"):
            name = name[:-4].rstrip()
        directory = self.text_directory.text().strip()
        try:
            if not text.strip():
                raise ValueError("Enter the text to narrate.")
            if not self.voice_supported(model, voice):
                raise ValueError("Choose a model and a supported voice.")
            if name in ("", ".", "..") or not name.isprintable() or "/" in name or "\\" in name:
                raise ValueError("Enter a filename without a directory path.")
            if not directory or not Path(directory).expanduser().is_dir():
                raise ValueError("Choose an existing destination directory.")
            folder = Path(directory).expanduser().resolve(strict=True)
            source, output = folder / f"{name}.txt", folder / f"{name}.mp3"
            if any(path.exists() or path.is_symlink() for path in (source, output)) or any(
                job.output == output or job.source == source for job in self.project.jobs
            ):
                raise ValueError("That name is already in use. Choose a different filename.")
        except (OSError, RuntimeError, ValueError) as exc:
            self.text_status.setText(str(exc))
            return
        job = SpeechJob(source, output, model, voice, self.models[model].response_format, False)
        self._stop_requested.clear()
        self.text_progress.setRange(0, 0)
        self.text_progress.show()
        self.text_status.setText(f"Converting {output.name}…")
        self._start_worker(DIRECT_TEXT, job, text=text)

    def refresh_models(self):
        """Fetch the public speech catalog without blocking the queue or the UI."""
        self._set_refresh_buttons("Loading…")
        request = QNetworkRequest(QUrl(f"{API_BASE_URL}/models?type=tts"))
        request.setTransferTimeout(10000)
        reply = self.network.get(request)
        reply.finished.connect(self.models_loaded)

    def _set_refresh_buttons(self, label, tooltip=""):
        for button in (self.refresh_button, self.text_refresh):
            button.setText(label)
            button.setToolTip(tooltip)
            button.setEnabled(self.thread is None and label != "Loading…")

    def models_loaded(self):
        """Apply a valid catalog and retain the previous choices when discovery fails."""
        reply = self.sender()
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise TextToSpeechError(reply.errorString())
            models = parse_speech_models(json.loads(bytes(reply.readAll())))
        except (ValueError, TextToSpeechError) as exc:
            LOGGER.warning("Speech model discovery failed: %s", exc)
            self._set_refresh_buttons("Retry Models", "Catalog unavailable. Using the previous model list.")
            return
        finally:
            reply.deleteLater()

        self._set_refresh_buttons("Refresh Models")
        self.models = models
        self.restore_text_models()
        self.restore_saved_model()
        for index in range(len(self.project.jobs)):
            self.update_row(index)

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

    def restore_text_models(self):
        """Refresh the standalone catalog while retaining valid explicit choices."""
        model = self.text_model.currentData()
        voice = self.text_voice.currentText()
        with QSignalBlocker(self.text_model):
            self.text_model.clear()
            for key, info in self.models.items():
                self.text_model.addItem(info.label, key)
            self.text_model.setCurrentIndex(self.text_model.findData(model))
        self.text_model_changed()
        if self.voice_supported(model, voice):
            self.text_voice.setCurrentText(voice)

    def text_model_changed(self):
        """Require a voice choice for the selected standalone speech model."""
        info = self.models.get(self.text_model.currentData())
        self._populate_voices(self.text_voice, info)
        self.text_voice.setCurrentIndex(-1)
        if self.text_voice.isEditable():
            self.text_voice.lineEdit().setPlaceholderText("Choose a voice or enter a voice ID")
        self.text_voice.setEnabled(bool(info) and self.thread is None)

    @staticmethod
    def _populate_voices(combo, info):
        combo.clear()
        combo.setEditable(bool(info and (info.supports_custom_voice_id or info.voice_cloning)))
        if info:
            combo.addItems(info.voices)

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
        self._populate_voices(self.voice_combo, info)
        if info:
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
        """Show the selected document's settings, playback target and preview source."""
        job = self.selected_job()
        self.restore_saved_model()
        self.review_html_check.blockSignals(True)
        self.review_html_check.setChecked(
            job.review_html if job else self.settings.value(REVIEW_HTML_SETTING, True, bool)
        )
        self.review_html_check.blockSignals(False)
        self.update_playback_target()
        self.update_preview()
        self.set_processing(self.thread is not None)

    def playable(self, job=None):
        """Return whether a completed MP3 exists for this or the selected document."""
        if job is None:
            job = self.selected_job()
        return bool(job and job.status == "done" and job.output.is_file())

    def update_playback_target(self):
        """Show the selected row's output without replacing the Player tab's recording."""
        job = self.selected_job()
        self.output_file_edit.setText(str(job.output) if job else "")
        self.queue_play_button.setEnabled(self.playable(job))

    def start_conversion(self, *, regenerate=False, clear_output=False):
        """Convert only the current queue, optionally regenerating or clearing its recordings."""
        if self.thread is not None or not self.project.jobs:
            return
        regenerate = regenerate or clear_output
        job = self.selected_job()
        if job and self.voice_combo.currentText().strip() != job.voice:
            QMessageBox.warning(self, "Invalid voice", "Choose a supported voice for the selected document.")
            return
        if regenerate:
            count = len(self.project.jobs)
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
        self._stop_requested.clear()
        self._last_output = None
        self.clear_player()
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
            self.text_cancel_button.setEnabled(False)
            self.stop_queue_button.setEnabled(False)
            label = self.text_status if self.worker.queue_index == DIRECT_TEXT else self.status_label
            label.setText("Stopping after the current request…")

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
            self.progress.setRange(0, 0)
            self.status_label.setText(f"Starting {job.source.name}…")
            budget = ProjectBudget(self.project_path.parent, "Text to Speech") if self.project_path else None
            self._start_worker(index, job, budget=budget)
            return
        self.set_processing(False)
        self.status_label.setText(self.queue_summary())
        if self._last_output:
            self.open_player(self._last_output)
            self._last_output = None

    def _start_worker(self, index, job, *, text=None, budget=None):
        self.thread = QThread(self)
        self.worker = TtsWorker(index, job, stop_requested=self._stop_requested, budget=budget, text=text)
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

    def update_progress(self, queue_index, current, total, message):
        """Show conversion progress for the active document."""
        if self._stop_requested.is_set():
            return
        progress = self.text_progress if queue_index == DIRECT_TEXT else self.progress
        progress.setRange(0, total)
        progress.setValue(current)
        if queue_index == DIRECT_TEXT:
            self.text_status.setText(message)
        else:
            self.status_label.setText(f"{self.project.jobs[queue_index].source.name} — {message}")

    def conversion_finished(self, queue_index, output_file):
        """Record completion and make the selected output available for playback."""
        if queue_index == DIRECT_TEXT:
            self.text_status.setText(f"Saved {output_file} and its text file.")
            self.open_player(Path(output_file))
            return
        job = self.project.jobs[queue_index]
        self._last_output = job.output
        job.status, job.error = "done", ""
        self.update_row(queue_index)
        self.project_changed()
        if self.selected_job() is job:
            self.update_playback_target()
        self.status_label.setText(f"Saved {output_file}")
        self.progress.setValue(self.progress.maximum())

    def conversion_failed(self, queue_index, message):
        """Record the failure and retain the entry for a later retry."""
        if queue_index == DIRECT_TEXT:
            self.text_status.setText(f"Conversion failed. {message}")
            return
        job = self.project.jobs[queue_index]
        job.status, job.error = "failed", message
        self.update_row(queue_index)
        self.project_changed()
        self.status_label.setText(f"Conversion failed for {job.source.name}.")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)

    def conversion_cancelled(self, queue_index):
        """Return the interrupted document to the queue for the next run."""
        if queue_index == DIRECT_TEXT:
            self.text_status.setText("Conversion cancelled.")
            return
        self.project.jobs[queue_index].status = "queued"
        self.update_row(queue_index)
        self.project_changed()

    def clear_thread(self):
        """Release the worker and advance only if the queue is still running."""
        # Qt can still be deleting the worker after emitting finished. Keep both
        # Python references alive until the thread has completed that cleanup.
        self.thread.wait()
        direct = self.worker.queue_index == DIRECT_TEXT
        self.thread = None
        self.worker = None
        if direct:
            self.text_progress.hide()
            self.set_processing(False)
            return
        if self._stop_requested.is_set():
            self._last_output = None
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

    def tab_changed(self, index):
        """Pause playback on exit and reread the selected source when opening Preview."""
        if self.tabs.widget(index) is not self.player_tab and self.player.isPlaying():
            self.player.pause()
        if self.tabs.widget(index) is self.preview_tab:
            self.update_preview()

    def play_selected(self):
        """Play the selected completed queue recording."""
        job = self.selected_job()
        if self.playable(job):
            self.open_player(job.output)

    def open_player(self, path):
        """Load a local MP3 in the Player tab and start it at the beginning."""
        self.clear_player()
        self.tabs.setCurrentWidget(self.player_tab)
        if not path.is_file():
            self.player_file.setText(f"Missing MP3: {path}")
            return
        self.player_file.setText(str(path))
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.update_playback_buttons()
        self.play()

    def clear_player(self):
        """Release the current MP3 and reset the transport."""
        self.player.stop()
        self.player.setSource(QUrl())
        self.player_file.setText("Convert text or choose Play in app on a completed queue item.")
        self.update_player_time()
        self.update_playback_buttons()

    def playback_error(self, error, message):
        """Report decoder errors in the player and release the invalid recording."""
        if error != QMediaPlayer.Error.NoError and not self.player.source().isEmpty():
            self.clear_player()
            self.player_file.setText(f"Cannot play this MP3. {message}")

    def play(self):
        """Start or resume playback without resetting the chosen position."""
        if not self.player.source().isEmpty():
            self.player.play()

    def pause(self):
        """Pause playback."""
        self.player.pause()

    def stop(self):
        """Stop playback."""
        self.player.stop()

    def update_playback_buttons(self):
        """Enable playback controls based on player state."""
        state = self.player.playbackState()
        has_file = not self.player.source().isEmpty()
        self.play_button.setEnabled(has_file and state != QMediaPlayer.PlayingState)
        self.pause_button.setEnabled(has_file and state == QMediaPlayer.PlayingState)
        self.stop_button.setEnabled(has_file and state != QMediaPlayer.StoppedState)
        self.seek_slider.setEnabled(has_file and self.player.isSeekable())

    def update_player_time(self):
        """Show elapsed and total time while allowing the user to drag the playhead."""
        def clock(milliseconds):
            minutes, seconds = divmod(milliseconds // 1000, 60)
            return f"{minutes:02d}:{seconds:02d}"

        position, duration = self.player.position(), self.player.duration()
        with QSignalBlocker(self.seek_slider):
            self.seek_slider.setMaximum(duration)
            if not self.seek_slider.isSliderDown():
                self.seek_slider.setValue(position)
        self.player_time.setText(f"{clock(position)} / {clock(duration)}")

    def set_processing(self, processing):
        """Lock queue mutations while the worker holds a row index."""
        direct = processing and self.worker is not None and self.worker.queue_index == DIRECT_TEXT
        for control in (self.text_input, self.text_model, self.text_filename, self.text_directory,
                        self.text_browse, self.text_convert_button):
            control.setEnabled(not processing)
        self.text_voice.setEnabled(not processing and self.text_model.currentData() is not None)
        self.text_cancel_button.setEnabled(direct and not self._stop_requested.is_set())
        self.preview_style.setEnabled(not processing)
        for action in self.project_actions:
            action.setEnabled(not processing)
        for control in (self.browse_button, self.directory_button,
                        self.model_combo, self.voice_combo):
            control.setEnabled(not processing)
        self.output_button.setEnabled(not processing and not self.project_path)
        for button in (self.refresh_button, self.text_refresh):
            button.setEnabled(not processing and button.text() != "Loading…")
        job = self.selected_job()
        self.review_html_check.setEnabled(
            not processing and (job is None or job.source.suffix.lower() in {".html", ".htm"})
        )
        self.remove_button.setEnabled(not processing and self.queue_list.selectionModel().hasSelection())
        self.stop_queue_button.setEnabled(processing and not direct and not self._stop_requested.is_set())
        self.clear_output_button.setEnabled(not processing and bool(self.project.jobs))
        self._update_bulk_controls()
        self.convert_button.setEnabled(
            not processing and any(job.status != "done" for job in self.project.jobs)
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
    open_startup_project(app, window.open_project)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
