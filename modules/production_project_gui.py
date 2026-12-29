"""Launch desktop tools with a shared production manifest and selected resources."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QVBoxLayout, QWidget,
)

from modules.audio_post_processing_gui import AudioWorker
from modules.production_project import PROJECT_FILE, ProductionProject, read_suno_takes
from modules.shared_project import VIDEO_GENERATOR, available_resources
from modules.qt_theme import add_theme_menu
from modules.qt_window import fit_window_to_available_screen
from modules.suite_storage import project_directory
from modules.qt_menus import add_about_menu, add_full_screen_menu, add_quit_action, choose_project_name, launch_app
from modules.suno_music_project import PROJECT_SUFFIX


class ProductionWindow(QMainWindow):
    """Manage a production and launch tools for its text, images, audio and video."""

    def __init__(self, project=None):
        super().__init__()
        self.settings = QSettings("VeniceAI", "ProductionProject")
        self.project = None
        self.worker = None
        self.resize(800, 580)
        self.setWindowTitle("Venice.ai Production Project")

        menu = self.menuBar().addMenu("&File")
        self.new_action = menu.addAction("New Production…", self._new, "Ctrl+N")
        self.open_action = menu.addAction("Open Production…", self._open, "Ctrl+O")
        add_quit_action(self, menu)
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Production Project",
                       "Share text, images, narration, music and video in a portable production folder.")

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        controls = QHBoxLayout()
        self.title = QLabel("Open or create a production")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        font = self.title.font()
        font.setPointSize(17)
        font.setBold(True)
        self.title.setFont(font)
        controls.addWidget(self.title, 1)
        self.import_button = QPushButton("Import Suno Take…")
        self.import_button.clicked.connect(self._import)
        controls.addWidget(self.import_button)
        layout.addLayout(controls)

        form = QFormLayout()
        self.take = QComboBox()
        self.take.currentIndexChanged.connect(self._select_take)
        form.addRow("Suno take", self.take)
        self.audio_button = QPushButton("Open Audio Post-Processing")
        self.audio_button.clicked.connect(self._open_audio)
        self.publish_button = QPushButton("Publish Saved Mix")
        self.publish_button.clicked.connect(self._publish)
        audio_actions = QHBoxLayout()
        audio_actions.addWidget(self.audio_button)
        audio_actions.addWidget(self.publish_button)
        audio_actions.addStretch()
        form.addRow(audio_actions)
        self.mix = QComboBox()
        self.mix.currentIndexChanged.connect(self._update_controls)
        form.addRow("Published mix", self.mix)
        self.editor_button = QPushButton("Open NLVE Timeline")
        self.editor_button.clicked.connect(self._open_editor)
        form.addRow(self.editor_button)
        layout.addLayout(form)

        self.resource = QComboBox()
        self.resource.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.resource.currentIndexChanged.connect(self._update_controls)
        form.addRow("Resource", self.resource)
        self.story_button = QPushButton("Open Story Writer")
        self.story_button.clicked.connect(self._open_story)
        self.speech_button = QPushButton("Open Text to Speech")
        self.speech_button.clicked.connect(self._open_speech)
        self.refresh_button = QPushButton("Refresh Resources")
        self.refresh_button.clicked.connect(self._refresh_resources)
        actions = QHBoxLayout()
        for button in (self.story_button, self.speech_button, self.refresh_button):
            actions.addWidget(button)
        form.addRow(actions)
        self._resources = {}
        self.image_tools = QComboBox()
        self.image_tools.addItem("Image Generator", "venice-ai-image.py")
        self.image_tools.addItem("Image Editor", "venice-ai-image-edit.py")
        self.image_tools.addItem("Image to Text", "venice-ai-image-to-text.py")
        self.image_tools.addItem("Image Browser", "venice-ai-image-browser.py")
        self.image_tools.addItem("Character Editor", "venice-ai-character-editor.py")
        self.image_button = QPushButton("Open")
        self.image_button.clicked.connect(self._open_image_tool)
        image_actions = QHBoxLayout()
        image_actions.addWidget(self.image_tools, 1)
        image_actions.addWidget(self.image_button)
        form.addRow("Image tools", image_actions)
        self.video_tools = QComboBox()
        self.video_tools.addItem("Video Generator", "venice-ai-video.py")
        self.video_tools.addItem("Video Project Builder", "venice-ai-video-project.py")
        self.video_tools.currentIndexChanged.connect(self._update_controls)
        self.video_button = QPushButton("Open")
        self.video_button.clicked.connect(self._open_video_tool)
        video_actions = QHBoxLayout()
        video_actions.addWidget(self.video_tools, 1)
        video_actions.addWidget(self.video_button)
        form.addRow("Video tools", video_actions)

        lyrics_label = QLabel("Lyrics from the selected Suno generation")
        self.lyrics = QPlainTextEdit()
        self.lyrics.setReadOnly(True)
        lyrics_label.setBuddy(self.lyrics)
        layout.addWidget(lyrics_label)
        layout.addWidget(self.lyrics, 1)

        progress_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._cancel)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.cancel_button)
        layout.addLayout(progress_row)

        add_theme_menu(self, self.settings)
        self.statusBar().showMessage("Create or open a production from the File menu.")
        if project is not None:
            self._set_project(project)
        else:
            self._update_controls()

    def _new(self):
        name, accepted = choose_project_name(self, "New Production")
        if not accepted:
            return
        try:
            self._set_project(ProductionProject.create(project_directory(create=True), name))
        except (OSError, ValueError) as exc:
            self._error(exc)

    def _open(self):
        starting_dir = str(project_directory())
        file, _ = QFileDialog.getOpenFileName(self, "Open Production", starting_dir,
                                             f"Production manifest ({PROJECT_FILE})")
        if file:
            try:
                self._set_project(ProductionProject.load(file))
            except (OSError, ValueError) as exc:
                self._error(exc)

    def _set_project(self, project):
        self.project = project
        self.title.setText(project.name)
        self._refresh_takes()
        self.statusBar().showMessage(f"Opened {project.name}.")
        self._refresh_resources()

    def _refresh_resources(self):
        try:
            resources = available_resources(self.project.file)
        except (OSError, ValueError) as exc:
            self._error(exc)
            resources = {}
        selected = self.resource.currentData()
        self._resources = resources
        with QSignalBlocker(self.resource):
            self.resource.clear()
            self.resource.addItem("Open the project queue", None)
            for key, record in resources.items():
                self.resource.addItem(f"{key}  ·  {record['type'].upper()}", key)
            self.resource.setCurrentIndex(max(0, self.resource.findData(selected)))
        self._update_controls()

    def _open_story(self):
        self._open_app("venice-ai-story-writer.py")

    def _open_speech(self):
        key = self.resource.currentData()
        if key:
            self._open_app("venice-ai-tts.py", key)
        else:
            self._open_app("venice-ai-tts.py")

    def _open_image_tool(self):
        script = self.image_tools.currentData()
        key = self.resource.currentData()
        options = []
        if self._resources.get(key, {}).get("type") == "image":
            options.append(key)
        self._open_app(script, *options)

    def _builder_input(self, key):
        resource = self._resources.get(key, {})
        return resource.get("type") == "mp3" or resource.get("app") == VIDEO_GENERATOR

    def _open_video_tool(self):
        script = self.video_tools.currentData()
        key = self.resource.currentData()
        kind = self._resources.get(key, {}).get("type")
        if kind == "image" or (script == "venice-ai-video-project.py" and self._builder_input(key)):
            self._open_app(script, key)
        else:
            self._open_app(script)

    def _open_app(self, script, *options):
        try:
            self._launch(script, self.project.file, *options)
        except (OSError, RuntimeError) as exc:
            self._error(exc)

    def _refresh_takes(self, take_id=None):
        with QSignalBlocker(self.take):
            self.take.clear()
            for take in self.project.takes:
                self.take.addItem(f"{take.title}  ·  Generation {take.generation}, take {take.number}", take)
            if take_id is not None:
                self.take.setCurrentIndex(next(index for index in range(self.take.count())
                                               if self.take.itemData(index).id == take_id))
        self._select_take()

    def _select_take(self):
        take = self.take.currentData()
        with QSignalBlocker(self.mix):
            self.mix.clear()
            if take is not None:
                for mix in reversed(self.project.mixes):
                    if mix.take_id == take.id:
                        self.mix.addItem(f"Mix {mix.revision}", mix)
        lyrics = ""
        if take is not None:
            try:
                lyrics = self.project.lyrics_text(take)
            except OSError as exc:
                self.statusBar().showMessage(str(exc))
        self.lyrics.setPlaceholderText("This take has no saved lyrics." if take else "Import a Suno take to see its lyrics.")
        self.lyrics.setPlainText(lyrics)
        self._update_controls()

    def _update_controls(self):
        busy = self.worker is not None
        has_take = self.take.currentIndex() >= 0
        self.new_action.setEnabled(not busy)
        self.open_action.setEnabled(not busy)
        enabled = self.project is not None and not busy
        self.import_button.setEnabled(enabled)
        self.resource.setEnabled(enabled)
        self.refresh_button.setEnabled(enabled)
        self.story_button.setEnabled(enabled)
        key = self.resource.currentData()
        kind = self._resources.get(key, {}).get("type")
        self.speech_button.setEnabled(enabled and kind not in ("image", "video"))
        self.image_tools.setEnabled(enabled)
        self.image_button.setEnabled(enabled)
        self.image_button.setText("Open with image" if kind == "image" else "Open")
        self.video_tools.setEnabled(enabled)
        self.video_button.setEnabled(enabled)
        if kind == "image":
            self.video_button.setText("Open with image")
        elif self.video_tools.currentData() == "venice-ai-video-project.py" and self._builder_input(key):
            self.video_button.setText("Add as scene" if kind == "video" else "Open with soundtrack")
        else:
            self.video_button.setText("Open")
        self.speech_button.setText("Add to Text to Speech" if kind in ("markdown", "html")
                                   else "Open Text to Speech")
        self.take.setEnabled(has_take and not busy)
        self.audio_button.setEnabled(has_take and not busy)
        self.publish_button.setEnabled(has_take and not busy)
        self.mix.setEnabled(self.mix.count() > 0 and not busy)
        self.editor_button.setEnabled(self.mix.count() > 0 and not busy)
        self.progress.setVisible(busy)
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(busy)

    def _import(self):
        file, _ = QFileDialog.getOpenFileName(self, "Choose a Suno Music Project", str(project_directory()),
                                             f"Suno Music Project (*{PROJECT_SUFFIX});;JSON (*.json)")
        if not file:
            return
        try:
            takes = read_suno_takes(file)
            if not takes:
                raise ValueError("Open the song in Suno Music Project and download a take first.")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self._error(exc)
            return
        choices = {f"{take.title}  ·  Generation {take.generation}, take {take.number} "
                   f"({take.audio.suffix[1:].upper()})": take for take in takes}
        label, accepted = QInputDialog.getItem(self, "Import Suno Take", "Downloaded take",
                                                list(choices), editable=False)
        if accepted:
            self._start("Importing Suno audio and lyrics…",
                        lambda cancel: self.project.import_take(choices[label], cancel), self._imported)

    def _imported(self, take):
        self._refresh_takes(take.id)
        self.statusBar().showMessage(f"Imported {take.title}.")

    def _open_audio(self):
        take = self.take.currentData()
        try:
            self._launch("venice-ai-audio-post-processing.py", self.project.audio_document(take))
            self.statusBar().showMessage("Save your audio edits before choosing Publish Saved Mix.")
        except (OSError, RuntimeError, ValueError) as exc:
            self._error(exc)

    def _publish(self):
        take = self.take.currentData()
        self._start("Rendering a WAV from the saved audio project…",
                    lambda cancel: self.project.publish_mix(take.id, cancel), self._published)

    def _published(self, mix):
        self._select_take()
        self.statusBar().showMessage(f"Published Mix {mix.revision}. Open its NLVE timeline to begin editing.")

    def _open_editor(self):
        try:
            mix = self.mix.currentData()
            path = self.project.timeline_document(mix.id)
            self._launch("venice-ai-nlve.py", path, *self.project.timeline_options(mix))
        except (OSError, RuntimeError, ValueError) as exc:
            self._error(exc)

    def _launch(self, script, path, *options):
        if not path.is_file():
            raise FileNotFoundError(f"The project document is missing: {path}")
        if script in ("venice-ai-image-edit.py", "venice-ai-image-to-text.py"):
            launch_app(script.removesuffix(".py"), "--production", path, *options)
        else:
            launch_app(script.removesuffix(".py"), path, *options)

    def _start(self, status, operation, on_success):
        self.worker = AudioWorker(operation, self)
        self.worker.succeeded.connect(on_success)
        self.worker.failed.connect(self._job_failed)
        self.worker.finished.connect(self._finished)
        self.worker.start()
        self._update_controls()
        self.statusBar().showMessage(status)

    def _job_failed(self, message):
        if self.worker.cancel_event.is_set():
            self.statusBar().showMessage(message)
        else:
            self._error(message)

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self._update_controls()

    def _cancel(self):
        self.worker.cancel()
        self.cancel_button.setEnabled(False)
        self.statusBar().showMessage("Cancelling…")

    def _error(self, error):
        QMessageBox.warning(self, "Production Project", str(error))

    def closeEvent(self, event):
        """Keep the window available until any active media operation finishes."""
        if self.worker is not None:
            self._cancel()
            event.ignore()
        else:
            super().closeEvent(event)


def main(argv=None):
    """Launch the project manager, optionally opening a production manifest."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", type=Path, help="Production manifest to open")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Venice.ai Production Project")
    app.setStyle("Fusion")
    try:
        project = ProductionProject.load(args.project) if args.project is not None else None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    window = ProductionWindow(project)
    fit_window_to_available_screen(window, center=True)
    window.show()
    return app.exec()
