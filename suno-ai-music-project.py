#!/usr/bin/env python3
"""Create and manage Suno song projects through the official authenticated MCP API."""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
import tempfile
import threading
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QSettings, QSignalBlocker, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QGroupBox, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPushButton, QScrollArea, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QTextEdit,
    QVBoxLayout, QWidget,
)

from modules.qt_theme import add_theme_menu
from modules.qt_window import fit_window_to_available_screen
from modules.suite_storage import project_directory
from modules.qt_menus import RecentProjects, add_about_menu, add_full_screen_menu, add_quit_action, choose_project_name
from modules.suno_guitar_drums import (
    DEFAULT_DRUM_STYLE, guitar_drum_paths, import_guitar, parse_alignment, run_guitar_drums,
)
from modules.music_video import OperationCancelled
from modules.suno_library import SunoClient, download_state, format_track_duration, row_of, track_duration
from modules.suno_mcp import (
    authorization_chrome_profile, chrome_profiles, connect_suno, credentials_path, describe_error,
    set_authorization_chrome_profile,
)
from modules.suno_music_project import (
    DEFAULT_DRAFT, PROJECT_SUFFIX, MusicProject, account_models, cover_audio, cover_prompt, embed_cover,
    generate_cover, import_library_track, run_generation, valid_audio_file,
)
from modules.tts import get_venice_api_key
from modules.venice_budget import ProjectBudget
from modules.venice_credentials import keyring_enabled
from modules.venice_songwriting import SongwritingModel, fetch_songwriting_models, generate_songwriting


class VeniceModelsWorker(QThread):
    """Load Venice text model choices without blocking the music editor."""

    models_ready = Signal(list)
    failed = Signal(str)

    def __init__(self, api_key, parent=None):
        super().__init__(parent)
        self.api_key = api_key

    def run(self):
        """Fetch the current text model catalog on the worker thread."""
        try:
            self.models_ready.emit(fetch_songwriting_models(self.api_key))
        except Exception as exc:
            self.failed.emit(str(exc).replace(self.api_key, "[redacted]") if self.api_key else str(exc))


class SongwritingWorker(QThread):
    """Generate a pair of editable Suno inputs through Venice AI."""

    song_ready = Signal(dict)
    failed = Signal(str)

    def __init__(self, api_key, model, draft, parent=None, *, budget=None):
        super().__init__(parent)
        self.api_key = api_key
        self.model = model
        self.draft = draft
        self.budget = budget

    def run(self):
        """Request lyrics and style without blocking the music editor."""
        try:
            self.song_ready.emit(generate_songwriting(self.api_key, self.model, self.draft, budget=self.budget))
        except Exception as exc:
            self.failed.emit(str(exc).replace(self.api_key, "[redacted]") if self.api_key else str(exc))


class CoverWorker(QThread):
    """Generate or reapply a cover without blocking playback and the project window."""

    failed = Signal(str)
    saved = Signal(str)

    def __init__(self, project, clip, prompt, api_key, parent=None):
        super().__init__(parent)
        self.project = project
        self.clip = clip
        self.prompt = prompt
        self.api_key = api_key

    def run(self):
        """Return the tagged MP3 filename or a credential-safe error message."""
        try:
            if self.prompt:
                path = generate_cover(self.project, self.clip, self.prompt, self.api_key)
            else:
                path = embed_cover(self.project, self.clip)
            self.saved.emit(path.name)
        except Exception as exc:
            error = str(exc)
            self.failed.emit(error.replace(self.api_key, "[redacted]") if self.api_key else error)


class AccountWorker(QThread):
    """Authenticate and discover the user's available music models off the GUI thread."""

    models_ready = Signal(list)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancel = threading.Event()

    def request_cancel(self):
        """Stop waiting for browser authorization and release its callback port."""
        self.cancel.set()

    def run(self):
        """Read model choices while keeping the application responsive."""
        try:
            models = asyncio.run(account_models(cancel=self.cancel))
            if not self.cancel.is_set():
                self.models_ready.emit(models)
        except Exception as exc:
            if not self.cancel.is_set():
                self.failed.emit(describe_error(exc))


class GenerationWorker(QThread):
    """Run one resumable Suno request and obtain consent for any download credit."""

    progress = Signal(str)
    credit_requested = Signal(str, str)
    failed = Signal(str)

    def __init__(self, project, record, parent=None, *, operation=run_generation):
        super().__init__(parent)
        self.project = project
        self.record = record
        self.operation = operation
        self.cancel = threading.Event()
        self.credit_answered = threading.Event()
        self.credit_approved = False

    def request_pause(self):
        """Stop local waiting or downloading after the current API request."""
        self.cancel.set()
        self.credit_answered.set()

    def credit_answer(self, approved):
        """Send the user's download-credit decision back to the worker."""
        self.credit_approved = approved
        self.credit_answered.set()

    def approve_credit(self, title, format):
        """Ask the user before confirming a Suno download-credit charge."""
        self.credit_approved = False
        self.credit_answered.clear()
        if self.cancel.is_set():
            return False
        self.credit_requested.emit(title, format)
        self.credit_answered.wait()
        return self.credit_approved and not self.cancel.is_set()

    def run(self):
        """Submit, wait and download using the project's persisted request."""
        try:
            asyncio.run(self.operation(self.project, self.record, self.cancel,
                                       self.approve_credit, self.progress.emit))
        except Exception as exc:
            self.failed.emit(describe_error(exc))


class LibraryWorker(GenerationWorker):
    """Check one format across a library or download a selection using one MCP session."""

    listed = Signal(list)
    checked = Signal(str, str)
    imported = Signal(str)

    def __init__(self, project, audio_format, parent, *, tracks=None, download=False):
        super().__init__(project, None, parent)
        self.audio_format = audio_format
        self.tracks = tracks
        self.download = download
        self.errors = []
        self.saved = 0
        self.skipped = 0

    def run(self):
        """Run the library operation away from the Qt event loop."""
        try:
            asyncio.run(self._process())
        except OperationCancelled:
            pass
        except Exception as exc:
            if not self.cancel.is_set():
                self.errors.append(describe_error(exc))

    async def _process(self):
        async with connect_suno(cancel=self.cancel) as session:
            client = await SunoClient.discover(session, cancel=self.cancel)
            if self.tracks is None:
                self.tracks = await client.songs()
                self.listed.emit(self.tracks)
            for number, track in enumerate(self.tracks, 1):
                if self.cancel.is_set():
                    break
                action = "Downloading" if self.download else "Checking"
                self.progress.emit(f"{action} {number} of {len(self.tracks)} · {track.get('title') or track['id']}")
                try:
                    if self.download:
                        record = await import_library_track(self.project, client, track, self.audio_format,
                                                            self.cancel, self.approve_credit)
                        if record is None:
                            self.skipped += 1
                            self.checked.emit(track["id"], "requires_credit")
                        else:
                            self.saved += 1
                            self.imported.emit(track["id"])
                    else:
                        # A quote never sends confirmation and its signed URL stays in memory.
                        offer = await client.download_offer(track["id"], self.audio_format)
                        self.checked.emit(track["id"], download_state(offer))
                except OperationCancelled:
                    break
                except Exception as exc:
                    if self.download:
                        self.errors.append(f"{track.get('title') or track['id']} · {describe_error(exc)}")
                    else:
                        self.checked.emit(track["id"], "unavailable")


class LibrarySortItem(QTableWidgetItem):
    """Sort displayed timestamps and running times by their underlying numeric values."""

    def __lt__(self, other):
        return self.data(Qt.UserRole) < other.data(Qt.UserRole)


class SunoLibraryDialog(QDialog):
    """Browse the authenticated library and import selected tracks when a project is open."""

    LABELS = {"checking": "Checking…", "unchecked": "Not checked", "available": "Free",
              "requires_credit": "Requires credit", "processing": "Preparing", "unavailable": "Unavailable"}
    TITLE, CREATED, DURATION, DOWNLOAD, LOCAL, STYLE, VISIBILITY, ID = range(8)

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.worker = None
        self.closing = False
        self.pending_download = None
        self.last_track_id = None
        self.tracks = {}
        self.offers = {}
        self.setWindowTitle("Suno Library")
        self.resize(1100, 620)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Format"))
        self.format = QComboBox()
        self.format.addItems(["MP3", "WAV"])
        self.format.currentIndexChanged.connect(self._check_format)
        controls.addWidget(self.format)
        controls.addWidget(QLabel("Download"))
        self.filter = QComboBox()
        self.filter.addItem("All tracks", "")
        self.filter.addItem("Free to download", "available")
        self.filter.addItem("Requires credit", "requires_credit")
        self.filter.currentIndexChanged.connect(self._filter_rows)
        controls.addWidget(self.filter)
        controls.addStretch()
        self.refresh_button = QPushButton("Refresh Library")
        self.refresh_button.clicked.connect(self.refresh)
        controls.addWidget(self.refresh_button)
        layout.addLayout(controls)
        self.table = QTableWidget(0, self.ID + 1)
        self.table.setHorizontalHeaderLabels(["Title", "Created", "Duration", "Download", "In project",
                                              "Style", "Visibility", "Track ID"])
        self.table.setColumnHidden(self.LOCAL, project is None)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(self.TITLE, QHeaderView.Stretch)
        header.setSectionResizeMode(self.STYLE, QHeaderView.Stretch)
        for column, width in ((self.CREATED, 146), (self.DURATION, 80), (self.DOWNLOAD, 120),
                              (self.LOCAL, 95), (self.VISIBILITY, 85), (self.ID, 115)):
            self.table.setColumnWidth(column, width)
        header.setSortIndicator(self.CREATED, Qt.DescendingOrder)
        self.table.setSortingEnabled(True)
        self.table.itemSelectionChanged.connect(self._update_controls)
        layout.addWidget(self.table)
        self.progress = QLabel()
        self.progress.setTextFormat(Qt.PlainText)
        self.progress.setWordWrap(True)
        layout.addWidget(self.progress)
        buttons = QHBoxLayout()
        self.count = QLabel()
        buttons.addWidget(self.count)
        if project is None:
            buttons.addWidget(QLabel("Open or create a project to download tracks."))
        buttons.addStretch()
        self.download_button = QPushButton("Download Selected")
        self.download_button.clicked.connect(self.download_selected)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self._stop)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        for button in (self.download_button, self.stop_button, self.close_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        fit_window_to_available_screen(self, center=True)
        self.refresh()

    def refresh(self):
        """Reload the library and check current eligibility without spending credits."""
        self._start()

    def _check_format(self):
        self._start(tracks=list(self.tracks.values()))

    def _start(self, *, tracks=None, download=False):
        if self.worker:
            return
        if not download:
            self.progress.setText("Loading Suno library…" if tracks is None else "Checking download eligibility…")
            self._populate(tracks or [])
        self.worker = LibraryWorker(self.project, self.format.currentText().lower(), self,
                                    tracks=tracks, download=download)
        self.worker.listed.connect(self._populate)
        self.worker.checked.connect(self._checked)
        self.worker.imported.connect(self._imported)
        self.worker.progress.connect(self.progress.setText)
        self.worker.credit_requested.connect(self._ask_credit)
        self.worker.finished.connect(self._finished)
        self._update_controls()
        self.worker.start()

    def _populate(self, tracks):
        self.tracks = {track["id"]: track for track in tracks}
        self.offers.clear()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self.table.setRowCount(len(tracks))
        for row, track in enumerate(tracks):
            info = row_of(track)
            created = str(info["created_at"] or "")
            try:
                date = datetime.fromisoformat(created.replace("Z", "+00:00"))
                if date.tzinfo is None:
                    date = date.replace(tzinfo=timezone.utc)
                date_key = date.timestamp()
                created = date.astimezone().strftime("%Y-%m-%d %H:%M")
            except (ValueError, OverflowError, OSError):
                date_key = -float("inf")
            duration = track_duration(track)
            values = (info["title"] or "Untitled song", created or "—", format_track_duration(track),
                      self.LABELS["checking"], self._local_formats(track["id"]), info["style"] or "",
                      info["visibility"] or "", track["id"])
            for column, value in enumerate(values):
                if column in (self.CREATED, self.DURATION):
                    item = LibrarySortItem(str(value))
                    item.setData(Qt.UserRole, date_key if column == self.CREATED else
                                 (duration if duration is not None else -1))
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                else:
                    item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.table.setItem(row, column, item)
            self.offers[track["id"]] = self.table.item(row, self.DOWNLOAD)
        self.table.setSortingEnabled(True)
        self._filter_rows()

    def _local_formats(self, track_id):
        if self.project is None:
            return ""
        existing = self.project.find_take(track_id)
        if existing is None:
            return ""
        outputs = existing[2]["outputs"]
        return ", ".join(fmt.upper() for fmt, output in outputs.items() if output.get("path")
                         and valid_audio_file(self.project.resolve_output(output["path"]), fmt))

    def _checked(self, track_id, state):
        item = self.offers[track_id]
        item.setData(Qt.UserRole, state)
        item.setText(self.LABELS[state])
        item.setToolTip(item.text())
        self._filter_row(item)

    def _filter_row(self, item):
        state = self.filter.currentData()
        hidden = bool(state and state != item.data(Qt.UserRole))
        row = item.row()
        if hidden and item.isSelected():
            self.table.selectionModel().select(self.table.model().index(row, 0),
                                               QItemSelectionModel.Deselect | QItemSelectionModel.Rows)
        self.table.setRowHidden(row, hidden)

    def _filter_rows(self):
        for item in self.offers.values():
            self._filter_row(item)
        self._update_controls()

    def _selected(self):
        return [self.tracks[index.data()] for index in self.table.selectionModel().selectedRows(self.ID)
                if not self.table.isRowHidden(index.row())]

    def _update_controls(self):
        busy = self.worker is not None
        selected = len(self._selected())
        self.count.setText(f"{selected} selected · {len(self.tracks)} tracks")
        self.refresh_button.setEnabled(not busy)
        self.format.setEnabled(not busy)
        self.stop_button.setEnabled(busy and not self.worker.cancel.is_set())
        self.table.setEnabled(not busy or (not self.worker.download and not self.worker.cancel.is_set()))
        self.download_button.setEnabled(self.project is not None and self.table.isEnabled() and selected > 0)
        self.filter.setEnabled(self.table.isEnabled())

    def download_selected(self):
        """Download the visible selection, requesting consent for each credit-required track."""
        if self.project is None:
            return
        tracks = self._selected()
        if not tracks:
            return
        if self.worker and not self.worker.download:
            # A large library may still be checking unrelated tracks. Finish the
            # current request before opening the download session.
            self.pending_download = tracks
            self._stop()
        else:
            self._start(tracks=tracks, download=True)

    def _ask_credit(self, title, audio_format):
        if self.worker and not self.worker.cancel.is_set():
            answer = QMessageBox.question(self, "Suno download credit",
                f"Download “{title}” as {audio_format.upper()} using one Suno download credit?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            self.worker.credit_answer(answer == QMessageBox.Yes)

    def _imported(self, track_id):
        self.last_track_id = track_id
        self.table.item(self.offers[track_id].row(), self.LOCAL).setText(self._local_formats(track_id))

    def _stop(self):
        if self.worker:
            self.worker.request_pause()
            self.progress.setText("Stopping after the current Suno request…")
            self._update_controls()

    def _finished(self):
        worker = self.worker
        self.worker = None
        if worker.download:
            summary = f"{worker.saved} saved · {worker.skipped} skipped · {len(worker.errors)} failed"
        else:
            for item in self.offers.values():
                if not item.data(Qt.UserRole):
                    item.setText(self.LABELS["unchecked"])
                    item.setToolTip(item.text())
            free = sum(item.data(Qt.UserRole) == "available" for item in self.offers.values())
            paid = sum(item.data(Qt.UserRole) == "requires_credit" for item in self.offers.values())
            summary = f"{self.format.currentText()} · {free} free · {paid} require credit"
            if other := len(self.tracks) - free - paid:
                summary += f" · {other} pending or unavailable"
        if worker.cancel.is_set():
            summary += " · Stopped"
        self.progress.setText(summary)
        self._update_controls()
        if worker.errors:
            QMessageBox.warning(self, "Suno Library", "\n".join(worker.errors))
        worker.deleteLater()
        if self.closing:
            super().reject()
        elif self.pending_download:
            tracks = self.pending_download
            self.pending_download = None
            self._start(tracks=tracks, download=True)

    def reject(self):
        """Allow the worker to finish saving completed tracks before closing the dialog."""
        if self.worker:
            self.closing = True
            self._stop()
            return
        super().reject()


class GuitarDrumsDialog(QDialog):
    """Import guitar WAVs and export separate drums from resumable Suno jobs."""

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.worker = None
        self.setWindowTitle("Guitar to Drums")
        self.setMinimumWidth(680)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.recordings = QComboBox()
        self.recordings.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.recordings.setMinimumContentsLength(24)
        self.recordings.currentIndexChanged.connect(self._select_recording)
        self.import_button = QPushButton("Import Guitar WAV…")
        self.import_button.clicked.connect(self._import)
        source_row = QHBoxLayout()
        source_row.addWidget(self.recordings, 1)
        source_row.addWidget(self.import_button)
        form.addRow("Guitar recording", source_row)
        self.style = QLineEdit(DEFAULT_DRUM_STYLE)
        self.style.setMaxLength(500)
        form.addRow("Drum style", self.style)
        self.guitar_times = QLineEdit()
        self.guitar_times.setPlaceholderText("e.g. 0.40, 8.40")
        form.addRow("Guitar beat times (s)", self.guitar_times)
        self.drum_times = QLineEdit()
        self.drum_times.setPlaceholderText("e.g. 0.75, 9.10")
        form.addRow("Suno drum beat times (s)", self.drum_times)
        self.alignment_help = QLabel("Leave beat times blank for automatic alignment. "
                                    "For manual alignment, enter matching beats in order using comma-separated seconds.")
        self.alignment_help.setWordWrap(True)
        form.addRow(self.alignment_help)
        layout.addLayout(form)
        self.progress = QLabel()
        self.progress.setWordWrap(True)
        self.progress.setTextFormat(Qt.PlainText)
        self.progress.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.progress)
        buttons = QHBoxLayout()
        self.run_button = QPushButton("Generate Drums")
        self.run_button.clicked.connect(self._run)
        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(self._pause)
        self.export_button = QPushButton("Export Drum WAV…")
        self.export_button.clicked.connect(self._export)
        self.files_button = QPushButton("Open Audio Folder")
        self.files_button.clicked.connect(self._open_audio_folder)
        for button in (self.run_button, self.pause_button, self.export_button, self.files_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        for record in self.project.data.get("guitar_drums", []):
            self.recordings.addItem(record["name"], record["id"])
        self.recordings.setCurrentIndex(self.recordings.count() - 1)
        self._select_recording()

    def _record(self):
        selected = self.recordings.currentData()
        return next((record for record in self.project.data.get("guitar_drums", [])
                     if record["id"] == selected), None)

    def _select_recording(self, *_args):
        record = self._record()
        self.style.setText(record["style"] if record else DEFAULT_DRUM_STYLE)
        self.style.setCursorPosition(0)
        stored = record.get("anchors", []) if record and record.get("manual_alignment") else []
        self.guitar_times.setText(", ".join(f"{target:g}" for _, target in stored))
        self.drum_times.setText(", ".join(f"{source:g}" for source, _ in stored))
        self._update_controls()

    def _update_controls(self):
        record = self._record()
        idle = self.worker is None
        raw = output = False
        if record:
            _, _, stem, aligned = guitar_drum_paths(self.project, record)
            raw = valid_audio_file(stem, "mp3")
            output = valid_audio_file(aligned, "wav")
        self.recordings.setEnabled(idle and record is not None)
        self.import_button.setEnabled(idle)
        self.style.setEnabled(idle and bool(record and not record.get("audio-covers-create_started_at")))
        self.guitar_times.setEnabled(idle and raw)
        self.drum_times.setEnabled(idle and raw)
        self.run_button.setEnabled(idle and record is not None)
        self.run_button.setText("Align Drums" if raw else "Resume" if record and
                                record["status"] != "imported" else "Generate Drums")
        self.pause_button.setEnabled(not idle and not self.worker.cancel.is_set())
        self.export_button.setEnabled(idle and output)
        self.files_button.setEnabled(idle and record is not None)
        if not idle:
            return
        if not record:
            message = "Import a guitar WAV to start."
        elif record.get("last_error"):
            message = record["last_error"]
        elif output:
            mode = "manual beat markers" if record.get("manual_alignment") else "Suno's beat maps"
            message = (f"Drum WAV ready · {record['duration']:.2f} s · Aligned using {mode}. "
                       "Place it at the guitar file’s start.")
        elif raw:
            message = "The Suno drum stem is ready. Align it to the guitar to export a WAV."
        elif record["status"] == "imported":
            message = (f"{record['duration']:.2f} s · Generate Drums uploads the guitar to Suno "
                       "and uses cover and stem credits.")
        else:
            message = "Resume to continue the saved Suno job."
        self.progress.setText(message)

    def _import(self):
        source, _ = QFileDialog.getOpenFileName(self, "Import Guitar WAV", "", "WAV audio (*.wav)")
        if not source:
            return
        try:
            record = import_guitar(self.project, source)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot import guitar", str(exc))
            return
        self.recordings.addItem(record["name"], record["id"])
        self.recordings.setCurrentIndex(self.recordings.count() - 1)

    def _run(self):
        record = self._record()
        if record is None or self.worker:
            return
        try:
            anchors = parse_alignment(self.guitar_times.text(), self.drum_times.text())
        except ValueError as exc:
            self.progress.setText(str(exc))
            return
        if not record.get("audio-covers-create_started_at"):
            record["style"] = self.style.text().strip() or DEFAULT_DRUM_STYLE
        self.worker = GenerationWorker(
            self.project, record, self, operation=partial(run_guitar_drums, anchors=anchors),
        )
        self.worker.progress.connect(self.progress.setText)
        self.worker.credit_requested.connect(self._ask_credit)
        self.worker.failed.connect(lambda error: QMessageBox.warning(self, "Drum generation failed", error))
        self.worker.finished.connect(self._finished)
        self.worker.start()
        self._update_controls()

    def _pause(self):
        if self.worker:
            self.worker.request_pause()
            self.pause_button.setEnabled(False)
            self.progress.setText("Pausing after the current Suno request…")

    def _ask_credit(self, title, format):
        if self.worker and not self.worker.cancel.is_set():
            answer = QMessageBox.question(
                self, "Suno download credit",
                f"Suno requires a download credit for the {title.lower()} ({format.upper()}). Spend the credit?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if self.worker:
                self.worker.credit_answer(answer == QMessageBox.Yes)

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self._update_controls()

    def _export(self):
        record = self._record()
        if not record or self.worker:
            return
        directory, _, _, output = guitar_drum_paths(self.project, record)
        destination, _ = QFileDialog.getSaveFileName(
            self, "Export Drum WAV", str(directory / (Path(record["name"]).stem + "-drums.wav")),
            "WAV audio (*.wav)",
        )
        if not destination:
            return
        path = Path(destination)
        if path.suffix.lower() != ".wav":
            path = path.with_name(path.name + ".wav")
            if path.exists() and QMessageBox.question(
                self, "Replace WAV?", f"Replace {path.name}?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            ) != QMessageBox.Yes:
                return
        try:
            if path.resolve() in {guitar_drum_paths(self.project, item)[1]
                                  for item in self.project.data.get("guitar_drums", [])}:
                raise ValueError("Choose a different path to preserve the project's guitar recording.")
            if path.resolve() != output:
                with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as target:
                    temporary = Path(target.name)
                try:
                    shutil.copyfile(output, temporary)
                    os.replace(temporary, path)
                finally:
                    temporary.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot export drums", str(exc))
            return
        self.progress.setText(f"Exported {path.name}. Place it at the guitar file’s start.")

    def _open_audio_folder(self):
        record = self._record()
        if record:
            directory, *_ = guitar_drum_paths(self.project, record)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def reject(self):
        """Pause the active job before the dialog can close."""
        if self.worker:
            self._pause()
        else:
            super().reject()


class MusicProjectWindow(QMainWindow):
    """Standalone editor for Suno project settings, generations and audio files."""

    def __init__(self, project_path=None):
        super().__init__()
        self.setWindowTitle("Suno AI Music Project")
        self.resize(1160, 760)
        self.project = None
        self.worker = None
        self.models = []
        self.venice_models = []
        self.venice_api_key = None
        self.songwriting = None
        self.rows = []
        self.settings = QSettings("MultimediaAITools", "SunoMusicProject")
        self.player = None
        self.audio_output = None
        self._build_window()
        self._apply_theme = add_theme_menu(self, self.settings, default="light")
        self._set_draft(DEFAULT_DRAFT)
        self._update_controls()
        fit_window_to_available_screen(self, center=True)
        if project_path:
            self.open_project(project_path)

    def _action(self, label, handler, shortcut=None):
        action = QAction(label, self)
        if shortcut:
            action.setShortcut(shortcut)
        action.triggered.connect(handler)
        self.file_menu.addAction(action)
        return action

    def _build_window(self):
        self.file_menu = self.menuBar().addMenu("&File")
        self.new_action = self._action("New Project…", self.new_project, QKeySequence.New)
        self.open_action = self._action("Open Project…", self.choose_project, QKeySequence.Open)
        self.save_action = self._action("Save Project", self.save_project, QKeySequence.Save)
        self.file_menu.addSeparator()
        self.library_action = self._action("Suno Library…", self.open_library)
        self.drums_action = self._action("Guitar to Drums…", self.open_guitar_drums)
        self.folder_action = self._action("Open Project Folder", self.open_folder)
        add_quit_action(self, self.file_menu, budget_root=lambda: self.project.paths.root if self.project else None)
        self.recent_projects = RecentProjects(
            self.file_menu, self.settings, self.open_action, self.choose_project, kind="suno-music"
        )
        add_full_screen_menu(self)

        settings_menu = self.menuBar().addMenu("&Settings")
        self.browser_action = settings_menu.addAction("Suno Authorization Browser…")
        self.browser_action.triggered.connect(self.choose_authorization_browser)
        add_about_menu(self, "Suno AI Music Project",
                       "Draft lyrics and styles, generate music with Suno, and manage each song's project and takes.")

        central = QWidget()
        layout = QVBoxLayout(central)
        top = QHBoxLayout()
        self.new_button = QPushButton("New Project…")
        self.new_button.clicked.connect(self.new_project)
        self.open_button = QPushButton("Open Project…")
        self.open_button.clicked.connect(self.choose_project)
        self.save_button = QPushButton("Save Project")
        self.save_button.clicked.connect(self.save_project)
        self.folder_button = QPushButton("Open Folder")
        self.folder_button.clicked.connect(self.open_folder)
        self.library_button = QPushButton("Suno Library…")
        self.library_button.clicked.connect(self.library_action.trigger)
        for button in (self.new_button, self.open_button, self.save_button, self.folder_button, self.library_button):
            top.addWidget(button)
        top.addStretch()
        self.account_label = QLabel("Suno account: not checked")
        self.connect_button = QPushButton("Connect / Refresh Models")
        self.connect_button.clicked.connect(self.connect_account)
        top.addWidget(self.account_label)
        top.addWidget(self.connect_button)
        layout.addLayout(top)
        self.project_label = QLabel("Create or open a project to write songs or download tracks.")
        self.project_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.project_label.setWordWrap(True)
        layout.addWidget(self.project_label)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self._build_draft_tab()
        self._build_takes_tab()
        self._build_cover_tab()
        self.tabs.currentChanged.connect(self._tab_changed)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setMinimumSize(0, 0)
        scroll.setWidget(central)
        self.setCentralWidget(scroll)
        self.statusBar().showMessage("Ready")

    def _build_draft_tab(self):
        self.editor = QWidget()
        self.tabs.addTab(self.editor, "Song Draft")
        draft_layout = QHBoxLayout(self.editor)
        self.form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItem("Simple — describe the song", "simple")
        self.mode.addItem("Custom — enter lyrics and style", "custom")
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.form.addRow("Mode", self.mode)
        self.title = QLineEdit()
        self.title.setPlaceholderText("Optional song title")
        self.form.addRow("Song title", self.title)
        self.description = QTextEdit()
        self.description.setPlaceholderText("Describe the genre, atmosphere, instruments, and song idea…")
        self.form.addRow("Song prompt", self.description)
        self.style = QTextEdit()
        self.style.setPlaceholderText("Genre, tempo, arrangement, instruments, and vocal style…")
        self.style.setMaximumHeight(110)
        self.form.addRow("Music style", self.style)
        self.lyrics = QTextEdit()
        self.lyrics.setPlaceholderText("[Verse]\nEnter custom lyrics here…\n\n[Chorus]\n…")
        self.form.addRow("Lyrics", self.lyrics)
        self.instrumental = QCheckBox("Instrumental (no vocals)")
        self.instrumental.toggled.connect(self._mode_changed)
        self.form.addRow("", self.instrumental)
        draft_layout.addLayout(self.form, 2)

        options = QVBoxLayout()
        songwriting = QGroupBox("Venice songwriting")
        venice_layout = QVBoxLayout(songwriting)
        self.venice_model = QComboBox()
        self.venice_model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.venice_model.setMinimumContentsLength(16)
        self.venice_model.currentIndexChanged.connect(self._update_songwriting_controls)
        self.refresh_venice_button = QPushButton("Refresh Models")
        self.refresh_venice_button.clicked.connect(self.refresh_venice_models)
        venice_row = QHBoxLayout()
        venice_row.addWidget(QLabel("Venice text model"))
        venice_row.addStretch()
        venice_row.addWidget(self.refresh_venice_button)
        venice_layout.addLayout(venice_row)
        venice_layout.addWidget(self.venice_model)
        self.songwriting_button = QPushButton("Generate Lyrics and Style")
        self.songwriting_button.clicked.connect(self.generate_song_draft)
        venice_layout.addWidget(self.songwriting_button)
        self.description.textChanged.connect(self._update_songwriting_controls)
        options.addWidget(songwriting)
        generation = QGroupBox("Suno generation")
        settings = QFormLayout(generation)
        self.model = QComboBox()
        self.model.addItem("Account default", "")
        settings.addRow("Suno model", self.model)
        self.duration = QSpinBox()
        self.duration.setRange(0, 360)
        self.duration.setSpecialValueText("Auto")
        self.duration.setSuffix(" seconds")
        settings.addRow("Target duration", self.duration)
        self.format = QComboBox()
        self.format.addItem("MP3", "mp3")
        self.format.addItem("WAV (plan permitting)", "wav")
        self.format.addItem("MP3 and WAV", "both")
        settings.addRow("Download format", self.format)
        self.generate_button = QPushButton("Generate Songs (2 takes)")
        self.generate_button.clicked.connect(self.generate)
        self.generate_button.setMinimumHeight(36)
        settings.addRow(self.generate_button)
        options.addWidget(generation)
        options.addStretch()
        draft_layout.addLayout(options, 1)

    def _build_takes_tab(self):
        self.takes = QWidget()
        self.tabs.addTab(self.takes, "Takes")
        history_layout = QVBoxLayout(self.takes)
        self.history = QTableWidget(0, 6)
        self.history.setHorizontalHeaderLabels(["Request", "Take", "Song / prompt", "Status", "MP3", "WAV"])
        self.history.setEditTriggers(QTableWidget.NoEditTriggers)
        self.history.setSelectionBehavior(QTableWidget.SelectRows)
        self.history.setSelectionMode(QTableWidget.SingleSelection)
        self.history.verticalHeader().setVisible(False)
        self.history.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.history.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.history.itemSelectionChanged.connect(self._update_controls)
        self.history.cellDoubleClicked.connect(lambda _row, _column: self.play_selected())
        history_layout.addWidget(self.history, 1)
        controls = QHBoxLayout()
        self.resume_button = QPushButton("Resume / Download")
        self.resume_button.clicked.connect(self.resume)
        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(self.pause)
        self.play_button = QPushButton("Play Audio")
        self.play_button.clicked.connect(self.play_selected)
        self.stop_button = QPushButton("Stop Playback")
        self.stop_button.clicked.connect(self.stop_playback)
        for button in (self.resume_button, self.pause_button, self.play_button, self.stop_button):
            controls.addWidget(button)
        controls.addStretch()
        history_layout.addLayout(controls)
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(225)
        self.detail.setPlaceholderText("Select a generation to view its prompt and output details.")
        self.history.itemSelectionChanged.connect(self._show_detail)
        history_layout.addWidget(self.detail)

    def _build_cover_tab(self):
        self.artwork = QWidget()
        self.tabs.addTab(self.artwork, "Cover Art")
        layout = QVBoxLayout(self.artwork)
        row = QHBoxLayout()
        row.addWidget(QLabel("Take"))
        self.cover_take = QComboBox()
        self.cover_take.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cover_take.currentIndexChanged.connect(self._select_cover_take)
        row.addWidget(self.cover_take, 1)
        layout.addLayout(row)
        content = QHBoxLayout()
        form = QVBoxLayout()
        form.addWidget(QLabel("Venice image prompt"))
        self.cover_prompt = QTextEdit()
        self.cover_prompt.setAcceptRichText(False)
        self.cover_prompt.textChanged.connect(self._update_cover_controls)
        form.addWidget(self.cover_prompt)
        note = QLabel("Generation uses Venice credits and replaces the MP3 front cover. "
                      "For a WAV-only take, the app creates an MP3 locally.")
        note.setWordWrap(True)
        form.addWidget(note)
        buttons = QHBoxLayout()
        self.generate_cover_button = QPushButton("Generate Cover")
        self.generate_cover_button.clicked.connect(self.generate_cover)
        self.embed_cover_button = QPushButton("Embed Saved Cover")
        self.embed_cover_button.clicked.connect(self.embed_saved_cover)
        buttons.addWidget(self.generate_cover_button)
        buttons.addWidget(self.embed_cover_button)
        form.addLayout(buttons)
        content.addLayout(form, 1)
        preview = QVBoxLayout()
        self.cover_preview = QLabel()
        self.cover_preview.setAlignment(Qt.AlignCenter)
        self.cover_preview.setFixedSize(360, 360)
        self.cover_preview.setFrameShape(QLabel.StyledPanel)
        preview.addWidget(self.cover_preview, alignment=Qt.AlignHCenter)
        self.cover_status = QLabel()
        self.cover_status.setWordWrap(True)
        self.cover_status.setTextFormat(Qt.PlainText)
        self.cover_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        preview.addWidget(self.cover_status)
        preview.addStretch()
        content.addLayout(preview)
        layout.addLayout(content, 1)

    def _mode_changed(self, *_args):
        custom = self.mode.currentData() == "custom"
        self.description.setMaximumHeight(110 if custom else 16777215)
        self.form.setRowVisible(self.style, custom)
        self.form.setRowVisible(self.lyrics, custom)
        self.lyrics.setEnabled(not self.instrumental.isChecked())
        self.songwriting_button.setText("Generate Music Style" if self.instrumental.isChecked() else "Generate Lyrics and Style")

    def set_theme(self, theme):
        """Apply the theme immediately to the application and remember the selection."""
        self._apply_theme(theme)

    def _update_songwriting_controls(self, *_args):
        self.songwriting_button.setEnabled(bool(self.venice_model.currentData() and self.description.toPlainText().strip()))

    def _draft(self):
        return {
            "mode": self.mode.currentData(), "title": self.title.text(),
            "description": self.description.toPlainText(), "style": self.style.toPlainText(),
            "lyrics": self.lyrics.toPlainText(), "instrumental": self.instrumental.isChecked(),
            "model": self.model.currentData(), "duration": self.duration.value(),
            "format": self.format.currentData(),
            "venice_model": self.venice_model.currentData() or "",
            "songwriting": self.songwriting,
        }

    def _set_models(self, models, selected):
        self.model.clear()
        self.model.addItem("Account default", "")
        for model in models:
            self.model.addItem(model, model)
        if selected and self.model.findData(selected) < 0:
            self.model.addItem(f"{selected} (saved)", selected)
        self.model.setCurrentIndex(max(0, self.model.findData(selected)))

    def _set_venice_models(self, selected):
        self.venice_model.clear()
        if not self.venice_models:
            self.venice_model.addItem("Refresh to load Venice models", "")
        for model in self.venice_models:
            self.venice_model.addItem(model.label, model.id)
        if selected and self.venice_model.findData(selected) < 0:
            self.venice_model.addItem(f"{selected} (saved)", selected)
        self.venice_model.setCurrentIndex(max(0, self.venice_model.findData(selected)))

    def _set_draft(self, draft):
        self.mode.setCurrentIndex(max(0, self.mode.findData(draft["mode"])))
        self.title.setText(draft["title"])
        self.description.setPlainText(draft["description"])
        self.style.setPlainText(draft["style"])
        self.lyrics.setPlainText(draft["lyrics"])
        self.instrumental.setChecked(draft["instrumental"])
        self._set_models(self.models, draft["model"])
        self._set_venice_models(draft.get("venice_model", ""))
        self.songwriting = draft.get("songwriting")
        self.duration.setValue(draft["duration"])
        self.format.setCurrentIndex(max(0, self.format.findData(draft["format"])))
        self._mode_changed()

    def _current_selection(self):
        row = self.history.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) else (None, None)

    def _update_controls(self):
        busy = self.worker is not None
        active = self.project is not None
        record, clip = self._current_selection()
        self.new_action.setEnabled(not busy)
        self.open_action.setEnabled(not busy)
        self.new_button.setEnabled(not busy)
        self.open_button.setEnabled(not busy)
        self.save_action.setEnabled(active and not busy)
        self.save_button.setEnabled(active and not busy)
        self.folder_action.setEnabled(active)
        self.library_action.setEnabled(not busy)
        self.library_button.setEnabled(self.library_action.isEnabled())
        self.drums_action.setEnabled(active and not busy)
        self.folder_button.setEnabled(active)
        self.editor.setEnabled(active and not busy)
        self._update_songwriting_controls()
        connecting = isinstance(self.worker, AccountWorker)
        self.connect_button.setText("Cancel Connection" if connecting else "Connect / Refresh Models")
        self.connect_button.setEnabled(not busy or (connecting and not self.worker.cancel.is_set()))
        self.browser_action.setEnabled(not busy)
        self.resume_button.setEnabled(record is not None and not busy)
        self.pause_button.setEnabled(isinstance(self.worker, GenerationWorker))
        self.play_button.setEnabled(bool(clip and any(output.get("path") for output in clip.get("outputs", {}).values())))
        self.tabs.setTabEnabled(self.tabs.indexOf(self.artwork), self.cover_take.count() > 0)
        self.artwork.setEnabled(not busy)
        self._update_cover_controls()
        self.history.setEnabled(not isinstance(self.worker, CoverWorker))

    def _update_cover_controls(self):
        _, clip = self._current_selection()
        ready = self.cover_take.currentData() == self.history.currentRow() and self.worker is None
        self.generate_cover_button.setEnabled(ready and bool(self.cover_prompt.toPlainText().strip()))
        self.embed_cover_button.setEnabled(ready and bool(clip and clip.get("cover")))

    def _tab_changed(self, index):
        if self.tabs.widget(index) is self.artwork and self.cover_take.currentData() != self.history.currentRow():
            self._select_cover_take(self.cover_take.currentIndex())

    def _select_cover_take(self, index):
        if index >= 0:
            self.history.selectRow(self.cover_take.itemData(index))

    def _show_cover(self, record, clip):
        index = self.cover_take.findData(self.history.currentRow())
        if index >= 0:
            with QSignalBlocker(self.cover_take):
                self.cover_take.setCurrentIndex(index)
        cover = (clip or {}).get("cover", {})
        self.generate_cover_button.setText("Regenerate Cover" if cover else "Generate Cover")
        self.embed_cover_button.setVisible(bool(cover))
        self.cover_prompt.setPlainText(cover.get("prompt") or (cover_prompt(record, clip) if clip else ""))
        self.cover_status.clear()
        self.cover_preview.setText("No cover yet")
        if not cover:
            return
        status = cover.get("error") or ("Embedded in MP3" if cover.get("embedded") else "Pending embedding")
        try:
            preview = QPixmap(str(self.project.resolve_cover(cover["path"])))
            if preview.isNull():
                status = "Cover image unavailable"
            else:
                self.cover_preview.setPixmap(preview.scaled(self.cover_preview.size(), Qt.KeepAspectRatio,
                                                            Qt.SmoothTransformation))
        except ValueError as exc:
            status = str(exc)
        self.cover_status.setText(f"{status}\n{cover['path']}")

    def _show_detail(self):
        record, clip = self._current_selection()
        self._show_cover(record, clip)
        if record is None:
            self.detail.clear()
            return
        request = record["request"]
        lines = [f"Request {record['number']} • {record['created_at']} • {record['status']}"]
        if record.get("lyrics_path"):
            lines.append(f"Lyrics file: {record['lyrics_path']}")
        if songwriting := record.get("songwriting"):
            lines.append(f"Venice text model: {songwriting['model']}\nSong prompt: {songwriting['prompt']}")
        for key in ("title", "description", "style", "lyrics", "model", "duration"):
            if key in request:
                lines.append(f"{key.title()}: {request[key]}")
        if record.get("last_error"):
            lines.append(record["last_error"])
        if clip:
            if clip.get("lyrics_path"):
                lines.append(f"Library lyrics: {clip['lyrics_path']}")
                lines.append(clip["library_lyrics"])
            if clip.get("duration") is not None:
                lines.append(f"Running time: {format_track_duration(clip)}")
            if clip.get("error"):
                lines.append(str(clip["error"]))
            if clip.get("moderation_warning"):
                lines.append(str(clip["moderation_warning"]))
            for format, output in clip.get("outputs", {}).items():
                lines.append(f"{format.upper()}: {output.get('path') or output.get('error') or output.get('status')}")
            if cover := clip.get("cover"):
                lines.insert(1, f"Cover: {cover['path']}")
                lines.insert(2, cover.get("error") or ("Embedded in MP3" if cover.get("embedded") else "Pending embedding"))
        self.detail.setPlainText("\n\n".join(lines))

    def _refresh_history(self, select_number=None, select_clip=None):
        history_signals = QSignalBlocker(self.history)
        cover_signals = QSignalBlocker(self.cover_take)
        self.cover_take.clear()
        self.rows = []
        self.history.setRowCount(0)
        selected_row = 0
        for record in reversed(self.project.data["generations"]):
            for index, clip in enumerate(record.get("clips") or [None], 1):
                row = self.history.rowCount()
                self.history.insertRow(row)
                self.rows.append((record, clip))
                if record["number"] == select_number and (clip is select_clip or (select_clip is None and index == 1)):
                    selected_row = row
                name = (clip or {}).get("title") or record["request"].get("title") or record["request"].get("description") or record["request"].get("style") or "Untitled song"
                if clip and any(output.get("path") for output in clip.get("outputs", {}).values()):
                    self.cover_take.addItem(f"Request {record['number']} · Take {index} · {name}", row)
                status = (clip or {}).get("status") or record["status"]
                if record["status"] in ("paused", "interrupted"):
                    status = record["status"]
                output_values = []
                for format in ("mp3", "wav"):
                    output = (clip or {}).get("outputs", {}).get(format, {})
                    if output.get("source") == "wav":
                        output_values.append("From WAV")
                    else:
                        output_values.append("Saved" if output.get("path") else output.get("status", ""))
                values = [str(record["number"]), str(index) if clip else "", name, status, *output_values]
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    item.setToolTip(str(value))
                    self.history.setItem(row, column, item)
        if self.rows:
            self.history.selectRow(selected_row)
        cover_signals.unblock()
        history_signals.unblock()
        self._show_detail()
        self._update_controls()

    def _show_project(self, project):
        self.stop_playback()
        self.tabs.setCurrentWidget(self.editor)
        self.project = project
        self.setWindowTitle(f"{project.data['project_name']} — Suno AI Music Project")
        self._update_project_label()
        self._set_draft(project.data["draft"])
        self._refresh_history()
        self._update_controls()
        self.recent_projects.remember(project.file)

    def _update_project_label(self):
        project = self.project
        lines = [f"Project: {project.file}", f"Audio output: {project.paths.audio}"]
        lyrics = project.data.get("lyrics_export", {}).get("path")
        if lyrics:
            lines.append(f"Lyrics file: {project.paths.root / lyrics}")
        self.project_label.setText("\n".join(lines))

    def save_project(self):
        """Persist the current song form and generation history to the active JSON file."""
        if self.project is None or self.worker is not None:
            return False
        try:
            self.project.data["draft"] = self._draft()
            self.project.save()
        except Exception as exc:
            QMessageBox.warning(self, "Save project failed", str(exc))
            return False
        self._update_project_label()
        self.statusBar().showMessage(f"Saved {self.project.file.name}", 5000)
        return True

    def new_project(self):
        """Create a named music project in the suite project directory."""
        if self.project and not self.save_project():
            return
        name, accepted = choose_project_name(self, "New Suno Music Project")
        if not accepted:
            return
        try:
            self._show_project(MusicProject.create(project_directory(create=True), name))
        except Exception as exc:
            QMessageBox.warning(self, "Cannot create project", str(exc))

    def choose_project(self, *, path=None):
        """Save the current project and open a supplied path or a file chosen by the user."""
        if self.project and not self.save_project():
            return
        if path is None:
            file, _ = QFileDialog.getOpenFileName(self, "Open Suno Music Project",
                                                  str(project_directory()), f"Suno Music Projects (*{PROJECT_SUFFIX})")
        else:
            file = path
        if file:
            self.open_project(file)

    def open_project(self, path):
        """Load and display the given music project document."""
        try:
            self._show_project(MusicProject.load(path))
        except Exception as exc:
            QMessageBox.warning(self, "Cannot open project", str(exc))

    def open_library(self):
        """Browse the library and select the last imported take when a project is open."""
        if self.worker or (self.project is not None and not self.save_project()):
            return
        dialog = SunoLibraryDialog(self.project, self)
        dialog.exec()
        if dialog.last_track_id is not None:
            record, _, clip = self.project.find_take(dialog.last_track_id)
            self._refresh_history(record["number"], clip)
            self.tabs.setCurrentWidget(self.takes)
        dialog.deleteLater()

    def open_guitar_drums(self):
        """Open the project's independent guitar-to-drums workflow."""
        if self.project is not None and self.worker is None and self.save_project():
            GuitarDrumsDialog(self.project, self).exec()

    def open_folder(self):
        """Reveal the active output directory using the system file manager."""
        if self.project:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.paths.root)))

    def connect_account(self):
        """Connect the account and refresh its available generation models."""
        if isinstance(self.worker, AccountWorker):
            self.worker.request_cancel()
            self.account_label.setText("Cancelling Suno connection…")
            self._update_controls()
            return
        if self.worker:
            return
        self.account_label.setText("Connecting to Suno…")
        self.worker = AccountWorker(self)
        self.worker.models_ready.connect(self.models_ready)
        self.worker.failed.connect(self._worker_error)
        self.worker.finished.connect(self._worker_finished)
        self.worker.start()
        self._update_controls()

    def choose_authorization_browser(self):
        """Choose and remember the Chrome profile for Suno sign-in."""
        current = authorization_chrome_profile()
        profiles = chrome_profiles()
        if current and current not in profiles:
            profiles[current] = f"{current} (unavailable)"
        choices = {"System default browser": ""}
        choices.update({f"Chrome — {name} ({directory})": directory for directory, name in profiles.items()})
        labels = list(choices)
        selected = list(choices.values()).index(current) if current in choices.values() else 0
        label, accepted = QInputDialog.getItem(self, "Suno Authorization Browser",
            "Choose the browser profile for future Suno sign-ins:", labels, selected, False)
        if accepted:
            set_authorization_chrome_profile(choices[label])
            self.statusBar().showMessage(f"Suno authorization browser: {label}", 5000)

    def models_ready(self, models):
        """Update model choices while retaining the current project's selection."""
        current = self.model.currentData()
        self.models = models
        self._set_models(models, current)
        self.account_label.setText("Suno account: connected")
        self.statusBar().showMessage(f"Connected to Suno — {len(models)} available models.", 5000)

    def _ensure_venice_key(self):
        if keyring_enabled():
            self.venice_api_key = None
            return True
        if not self.venice_api_key:
            try:
                self.venice_api_key = get_venice_api_key()
            except OSError as exc:
                QMessageBox.warning(self, "Cannot read Venice API key", str(exc))
        if not self.venice_api_key:
            key, accepted = QInputDialog.getText(self, "Venice API Key", "Enter VENICE_API_KEY:", QLineEdit.Password)
            if accepted:
                self.venice_api_key = key.strip()
        return bool(self.venice_api_key)

    def refresh_venice_models(self):
        """Retrieve Venice's available text-to-text models using the user's API key."""
        if not self.project or self.worker or not self._ensure_venice_key():
            return
        self.worker = VeniceModelsWorker(self.venice_api_key, self)
        self.worker.models_ready.connect(self.venice_models_ready)
        self.worker.failed.connect(self._worker_error)
        self.worker.finished.connect(self._worker_finished)
        self.statusBar().showMessage("Loading Venice text models…")
        self._update_controls()
        self.worker.start()

    def venice_models_ready(self, models):
        """Refresh the Venice model list while preserving the project's selection."""
        selected = self.venice_model.currentData()
        self.venice_models = models
        self._set_venice_models(selected)
        self.statusBar().showMessage(f"Loaded {len(models)} Venice text models.", 5000)

    def generate_song_draft(self):
        """Generate Suno-compatible lyrics and style from the current song prompt."""
        if not self.project or self.worker:
            return
        draft = self._draft()
        if not draft["description"].strip() or not draft["venice_model"]:
            return
        if not self._ensure_venice_key():
            return
        if draft["style"].strip() or (draft["lyrics"].strip() and not draft["instrumental"]):
            answer = QMessageBox.question(self, "Replace song draft",
                "Replace the existing music style and, for vocal songs, lyrics with a new Venice draft?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        model_id = draft["venice_model"]
        model = next((item for item in self.venice_models if item.id == model_id), SongwritingModel(model_id, model_id))
        self.worker = SongwritingWorker(self.venice_api_key, model, draft, self,
                                        budget=ProjectBudget(self.project.paths.root, "Suno Music Project"))
        self.worker.song_ready.connect(self.songwriting_ready)
        self.worker.failed.connect(self._worker_error)
        self.worker.finished.connect(self._worker_finished)
        self.statusBar().showMessage(f"Writing song draft with {model.id}…")
        self._update_controls()
        self.worker.start()

    def songwriting_ready(self, result):
        """Apply the finished Venice draft and save its source prompt and model."""
        source = self.worker.draft
        self.songwriting = {"prompt": source["description"], "model": source["venice_model"]}
        self.style.setPlainText(result["style"])
        if not source["instrumental"]:
            self.lyrics.setPlainText(result["lyrics"])
        self.mode.setCurrentIndex(self.mode.findData("custom"))
        self.project.data["draft"] = self._draft()
        try:
            self.project.save()
        except Exception as exc:
            QMessageBox.warning(self, "Save project failed", str(exc))
            return
        self._update_project_label()
        self.statusBar().showMessage("Venice song draft ready. Review the draft before generating songs.")

    def generate_cover(self):
        """Generate artwork for the selected take with its edited Venice prompt."""
        prompt = self.cover_prompt.toPlainText().strip()
        if prompt and not self.worker and self._ensure_venice_key():
            self._start_cover(prompt)

    def embed_saved_cover(self):
        """Apply the selected take's saved artwork without a new image request."""
        self._start_cover("")

    def _start_cover(self, text):
        _, clip = self._current_selection()
        if self.worker or not clip or self.cover_take.currentData() != self.history.currentRow():
            return
        try:
            cover_audio(self.project, clip)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cover Art", str(exc))
            return
        self.stop_playback()
        self.worker = CoverWorker(self.project, clip, text, self.venice_api_key, self)
        self.worker.saved.connect(self._cover_saved)
        self.worker.failed.connect(self._worker_error)
        self.worker.finished.connect(self._worker_finished)
        self.statusBar().showMessage("Generating cover with Venice…" if text else "Embedding saved cover…")
        self._update_controls()
        self.worker.start()

    def _cover_saved(self, filename):
        self.statusBar().showMessage(f"Cover embedded in {filename}", 10000)

    def _worker_error(self, error):
        if isinstance(self.worker, CoverWorker):
            self.statusBar().showMessage("Cover art failed")
            QMessageBox.warning(self, "Cover art failed", error)
            return
        if isinstance(self.worker, (VeniceModelsWorker, SongwritingWorker)):
            self.statusBar().showMessage("Venice request failed")
            QMessageBox.warning(self, "Venice request failed", error)
            return
        if isinstance(self.worker, AccountWorker):
            self.account_label.setText("Suno account: connection failed")
        QMessageBox.warning(self, "Suno request failed", error)

    def _worker_finished(self):
        worker = self.worker
        self.worker = None
        if isinstance(worker, GenerationWorker):
            record = worker.record
            selected, clip = self._current_selection()
            self._refresh_history(record["number"], clip if selected is record else None)
            self.statusBar().showMessage(f"Request {record['number']}: {record['status']}")
        elif isinstance(worker, CoverWorker):
            record, _ = self._current_selection()
            self._refresh_history(record["number"], worker.clip)
            if worker.prompt:
                self.cover_prompt.setPlainText(worker.prompt)
        elif isinstance(worker, AccountWorker) and worker.cancel.is_set():
            self.account_label.setText("Suno account: connection cancelled")
            self.statusBar().showMessage("Suno connection cancelled.", 5000)
        worker.deleteLater()
        self._update_controls()

    def _start_generation(self, record):
        self.tabs.setCurrentWidget(self.takes)
        self.worker = GenerationWorker(self.project, record, self)
        self.worker.progress.connect(self.statusBar().showMessage)
        self.worker.credit_requested.connect(self._ask_download_credit)
        self.worker.failed.connect(self._worker_error)
        self.worker.finished.connect(self._worker_finished)
        self.worker.start()
        self._update_controls()

    def generate(self):
        """Persist the form and start a new two-take Suno request."""
        if self.project is None or self.worker:
            return
        try:
            record = self.project.new_generation(self._draft())
        except Exception as exc:
            QMessageBox.warning(self, "Cannot generate songs", str(exc))
            return
        self._update_project_label()
        self._refresh_history(record["number"])
        self._start_generation(record)

    def resume(self):
        """Continue a selected request or re-download its missing output files."""
        record, _ = self._current_selection()
        if record is not None and self.worker is None:
            self._start_generation(record)

    def pause(self):
        """Pause local work while retaining the remote clip IDs and project history."""
        if isinstance(self.worker, GenerationWorker):
            self.worker.request_pause()
            self.statusBar().showMessage("Pausing after the current Suno request…")
            self.pause_button.setEnabled(False)

    def _ask_download_credit(self, title, format):
        if not isinstance(self.worker, GenerationWorker):
            return
        answer = QMessageBox.question(self, "Suno download credit",
            f"Suno requires one download credit to unlock “{title}” ({format.upper()}). Spend the credit?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        self.worker.credit_answer(answer == QMessageBox.Yes)

    def play_selected(self):
        """Play a selected local MP3 or WAV using the system's Qt audio backend."""
        _, clip = self._current_selection()
        if not clip or not self.project:
            return
        outputs = clip.get("outputs", {})
        preferred = "wav" if self.history.currentColumn() == 5 else "mp3"
        formats = (preferred, "wav" if preferred == "mp3" else "mp3")
        for format in formats:
            relative = outputs.get(format, {}).get("path")
            if relative:
                path = self.project.resolve_output(relative)
                if path.is_file():
                    if self.player is None:
                        self.player = QMediaPlayer(self)
                        self.audio_output = QAudioOutput(self)
                        self.player.setAudioOutput(self.audio_output)
                        self.audio_output.setVolume(0.75)
                        self.player.errorOccurred.connect(
                            lambda _error, message: self.statusBar().showMessage(message))
                    self.player.setSource(QUrl.fromLocalFile(str(path)))
                    self.player.play()
                    self.statusBar().showMessage(f"Playing {path.name}")
                    return
        QMessageBox.information(self, "Audio unavailable", "Resume the request to download the missing audio.")

    def stop_playback(self):
        """Stop playback if the audio backend has been initialized."""
        if self.player is not None:
            self.player.stop()

    def closeEvent(self, event):
        """Save the form and preserve resumable state before exiting."""
        if self.worker:
            if isinstance(self.worker, GenerationWorker):
                self.pause()
            elif isinstance(self.worker, CoverWorker):
                self.statusBar().showMessage("Wait for the cover operation to finish before closing.")
            elif isinstance(self.worker, (VeniceModelsWorker, SongwritingWorker)):
                self.statusBar().showMessage("Wait for the current Venice request to finish before closing.")
            else:
                self.worker.request_cancel()
                self.account_label.setText("Cancelling Suno connection…")
                self._update_controls()
                self.statusBar().showMessage("Cancelling Suno connection. Close the window again when it finishes.")
            event.ignore()
            return
        if self.project and not self.save_project():
            event.ignore()
            return
        self.stop_playback()
        event.accept()


def main():
    """Start the standalone PySide6 project application."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", help="Optional Suno music project JSON to open")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    window = MusicProjectWindow(args.project)
    window.show()
    if credentials_path().exists():
        window.connect_account()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
