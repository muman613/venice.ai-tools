"""Display a video project's scene frames and character references in a scrollable gallery."""

from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import av
from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QIcon, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from modules import mediaman
from modules.image_edit_gui import ImagePreview, open_in_image_viewer
from modules.title_preview import video_preview_image
from modules.video_project import is_wan_reference_model, reference_image_tag, uses_character_elements


def _read_image(path):
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    image = reader.read()
    return image if not image.isNull() else f"Cannot read {Path(path).name}"


def _safe_image(operation, *args):
    try:
        return operation(*args)
    except (OSError, ValueError, RuntimeError, av.FFmpegError) as exc:
        return str(exc)


def _character_images(character, directory, *, sheet=True):
    # Stage each remote view once for both the individual previews and the sheet.
    images = []
    for _, path in character.reference_views:
        if mediaman.remote(path):
            images.append(_safe_image(lambda: _read_image(mediaman.download(None, path, directory))))
        else:
            images.append(_read_image(path))
    if sheet and len(images) > 1:
        if all(isinstance(image, QImage) for image in images):
            images.insert(0, _safe_image(lambda: _read_image(character.reference_image(directory))))
        else:
            images.insert(0, "A reference view is unavailable.")
    return images


class _Result(QObject):
    ready = Signal(object)


class _LoadRow(QRunnable):
    def __init__(self, operation):
        super().__init__()
        self.operation = operation
        self.result = _Result()

    def run(self):
        """Decode images and extract frames off the GUI thread."""
        try:
            with TemporaryDirectory() as directory:
                images = self.operation(Path(directory))
        except (OSError, ValueError, RuntimeError, av.FFmpegError) as exc:
            images = [str(exc)]
        self.result.ready.emit(images)


class _ImageRow(QWidget):
    def __init__(self, gallery, captions, operation, *, paths=(), thumbnail=None):
        super().__init__()
        self.thumbnail = thumbnail
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tiles = []
        self.open_buttons = []
        for index, caption in enumerate(captions):
            column = QVBoxLayout()
            label = QLabel(caption)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            column.addWidget(label)
            tile = ImagePreview("Loading…")
            tile.setTextFormat(Qt.PlainText)
            tile.setWordWrap(True)
            tile.setFixedHeight(240)
            column.addWidget(tile)
            path = paths[index] if index < len(paths) else None
            button = QPushButton("Open in Viewer")
            button.setEnabled(False)
            button.clicked.connect(lambda checked=False, preview=tile, source=path:
                                   gallery.open_image(preview, source))
            column.addWidget(button)
            self.open_buttons.append(button)
            layout.addLayout(column, 1)
            self.tiles.append(tile)
        task = _LoadRow(operation)
        task.result.ready.connect(self._display, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(task)

    @Slot(object)
    def _display(self, images):
        for index, tile in enumerate(self.tiles):
            image = images[index] if index < len(images) else "Preview unavailable."
            if isinstance(image, QImage):
                tile.set_pixmap(QPixmap.fromImage(image))
                self.open_buttons[index].setEnabled(True)
                if index == 0 and self.thumbnail is not None:
                    self.thumbnail.setIcon(QIcon(tile.source))
            else:
                tile.placeholder = image
                tile.setText(image)


class SceneInputPreview(QScrollArea):
    """Preview one scene's visual inputs and the first and last frames of its saved clip."""

    viewer_error = Signal(str)

    def __init__(self, extract_final_frame):
        super().__init__()
        self.extract_final_frame = extract_final_frame
        self.viewer_files = None
        self.input_rows = []
        self.thumbnails = QListWidget()
        self.thumbnails.setAccessibleName("Scene input images in upload order")
        self.thumbnails.setViewMode(QListView.IconMode)
        self.thumbnails.setFlow(QListView.LeftToRight)
        self.thumbnails.setWrapping(False)
        self.thumbnails.setMovement(QListView.Static)
        self.thumbnails.setIconSize(QSize(108, 64))
        self.thumbnails.setGridSize(QSize(190, 92))
        self.thumbnails.setFixedHeight(116)
        self.thumbnails.itemClicked.connect(self._reveal_input)
        self.thumbnails.itemDoubleClicked.connect(self._open_input)
        self.setWidgetResizable(True)
        self.clear()

    def _reveal_input(self, item):
        self.ensureWidgetVisible(self.input_rows[self.thumbnails.row(item)])

    def _open_input(self, item):
        row = self.input_rows[self.thumbnails.row(item)]
        row.open_buttons[0].click()

    def open_image(self, tile, path=None):
        """Open a local source or retain a full-size preview of a derived image for the viewer."""
        try:
            if path is None:
                if self.viewer_files is None:
                    self.viewer_files = TemporaryDirectory(prefix="venice-scene-viewer-")
                with NamedTemporaryFile(dir=self.viewer_files.name, suffix=".png", delete=False) as file:
                    path = Path(file.name)
                if not tile.source.save(str(path)):
                    raise OSError("Could not save the preview image.")
            open_in_image_viewer(path)
        except OSError as exc:
            self.viewer_error.emit(str(exc))

    def clear(self):
        """Discard the previous gallery and disconnect its pending image loads."""
        for row in self.input_rows:
            row.thumbnail = None
        self.thumbnails.clear()
        self.thumbnails.hide()
        self.input_rows = []
        previous = self.takeWidget()
        if previous is not None:
            previous.deleteLater()
        content = QWidget()
        self.rows = QVBoxLayout(content)
        self.rows.addStretch()
        self.setWidget(content)

    def _thumbnail(self, label):
        item = QListWidgetItem(label)
        item.setToolTip(f"{label}\nDouble-click to open in the default viewer.")
        self.thumbnails.addItem(item)
        return item

    def show_scene(self, *, clip, opening, previous, chained, first_scene, title, characters, reference_model=""):
        """Show scene frames and characters, with ordered thumbnails for a reference model."""
        self.clear()
        extract = self.extract_final_frame

        def final_frame(path, directory):
            output = directory / "continuation.jpg"
            extract(path, output, exact=True)
            return _read_image(output)

        def frames(directory):
            images = []
            if chained:
                if not first_scene:
                    images.append(_safe_image(final_frame, previous, directory) if previous
                                  else "No saved clip for the previous scene.")
                elif opening:
                    images.append(_read_image(opening))
                else:
                    images.append("No opening frame available.")
            if clip and clip.is_file():
                images.extend([_safe_image(video_preview_image, clip), _safe_image(final_frame, clip, directory)])
            else:
                images.extend(["No saved clip for this scene."] * 2)
            return images

        captions = ["First frame of saved clip" if chained else "Start frame", "Last frame"]
        frame_reference = chained and is_wan_reference_model(reference_model)
        if chained:
            captions.insert(0, "Start frame · Opening image" if first_scene else "Start frame · Previous scene")
        if frame_reference:
            captions[0] = "@Image1 · Previous frame"
        paths = [opening] if chained and first_scene else []
        thumbnail = self._thumbnail(captions[0]) if chained else None
        frame_row = _ImageRow(self, captions, frames, paths=paths, thumbnail=thumbnail)
        self.rows.insertWidget(0, frame_row)
        if thumbnail is not None:
            self.input_rows.append(frame_row)
        assets = {}
        if opening and (not chained or not first_scene):
            assets["Opening image"] = opening
        if title:
            assets["Title card"] = title
        if assets:
            self.rows.insertWidget(1, _ImageRow(self, assets, lambda _: [
                _safe_image(video_preview_image, path) if path.suffix.lower() == ".mp4" else _read_image(path)
                for path in assets.values()
            ], paths=[path if path.suffix.lower() != ".mp4" else None for path in assets.values()]))
        elements = uses_character_elements(reference_model)
        for character in characters:
            views = character.reference_views
            if not views:
                continue
            captions = [f"{character.display_name} · {view.title()}" for view, _ in views]
            paths = [None if mediaman.remote(path) else path for _, path in views]
            if len(views) > 1 and not elements:
                captions.insert(0, f"{character.display_name} · Contact sheet")
                paths.insert(0, None)
            thumbnail = None
            if reference_model:
                # Wan counts its frame as an image. A dedicated starting frame has no reference index.
                index = len(self.input_rows) + 1 - int(chained and not frame_reference)
                tag = reference_image_tag(reference_model, index, elements=elements)
                thumbnail = self._thumbnail(f"{tag} · {character.display_name}")
            row = _ImageRow(self, captions, lambda directory, source=character:
                            _character_images(source, directory, sheet=not elements),
                            paths=paths, thumbnail=thumbnail)
            if thumbnail is not None:
                self.input_rows.append(row)
            self.rows.insertWidget(self.rows.count() - 1, row)
        self.thumbnails.setVisible(bool(self.input_rows))
