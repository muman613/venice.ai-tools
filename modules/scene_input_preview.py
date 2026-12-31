"""Display a video project's scene frames and character references in a scrollable gallery."""

from pathlib import Path
from tempfile import TemporaryDirectory

import av
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QImage, QImageReader, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from modules import mediaman
from modules.image_edit_gui import ImagePreview
from modules.title_preview import video_preview_image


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


def _character_images(character, directory):
    # Stage each remote view once for both the individual previews and the sheet.
    images = []
    for _, path in character.reference_views:
        if mediaman.remote(path):
            images.append(_safe_image(lambda: _read_image(mediaman.download(None, path, directory))))
        else:
            images.append(_read_image(path))
    if len(images) > 1:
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
    def __init__(self, captions, operation):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tiles = []
        for caption in captions:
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
            else:
                tile.placeholder = image
                tile.setText(image)


class SceneInputPreview(QScrollArea):
    """Preview one scene's visual inputs and the first and last frames of its saved clip."""

    def __init__(self, extract_final_frame):
        super().__init__()
        self.extract_final_frame = extract_final_frame
        self.setWidgetResizable(True)
        self.clear()

    def clear(self):
        """Discard the previous gallery and disconnect its pending image loads."""
        previous = self.takeWidget()
        if previous is not None:
            previous.deleteLater()
        content = QWidget()
        self.rows = QVBoxLayout(content)
        self.rows.addStretch()
        self.setWidget(content)

    def show_scene(self, *, clip, opening, previous, chained, first_scene, title, characters):
        """Show local frames, project images and the selected characters in reference order."""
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
        if chained:
            captions.insert(0, "Start frame · Opening image" if first_scene else "Start frame · Previous scene")
        self.rows.insertWidget(0, _ImageRow(captions, frames))
        assets = {}
        if opening and (not chained or not first_scene):
            assets["Opening image"] = opening
        if title:
            assets["Title card"] = title
        if assets:
            self.rows.insertWidget(1, _ImageRow(assets, lambda _: [
                _safe_image(video_preview_image, path) if path.suffix.lower() == ".mp4" else _read_image(path)
                for path in assets.values()
            ]))
        for character in characters:
            views = character.reference_views
            if not views:
                continue
            captions = [f"{character.display_name} · {view.title()}" for view, _ in views]
            if len(views) > 1:
                captions.insert(0, f"{character.display_name} · Contact sheet")
            row = _ImageRow(captions, lambda directory, source=character: _character_images(source, directory))
            self.rows.insertWidget(self.rows.count() - 1, row)
