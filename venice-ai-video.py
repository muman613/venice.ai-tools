#!/usr/bin/env python3
"""
Generate a Venice AI video as sequential API-sized clips.

Workflow:
1. Split the requested video prompt across the requested output duration.
2. Generate sequential image-to-video or text-to-video segments.
3. In image-to-video mode, feed each segment's final frame into the next.
4. Concatenate all segment MP4 files with FFmpeg.
"""

import base64
import hashlib
import json
from copy import deepcopy
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID, uuid4

import requests
from PySide6.QtCore import (
    QIODevice, QLockFile, QObject, QProcess, QSaveFile, QSettings, QSignalBlocker, Qt, QThread, QTimer, Signal,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from modules import shared_project as shared
from modules.video_production import VideoSection
from modules import mediaman
from modules.music_video import OperationCancelled, ProjectPaths, run_cancellable, stored_project_path
from modules.video_project import project_asset
from modules.video_project import (
    Character, character_continuity, load_characters, load_project_characters, probe_video_duration, publish_new_file,
    reference_image_tag, scene_duration_matches, supported_scene_durations,
)
from modules.qt_window import fit_window_to_available_screen
from modules.document_queue import write_new_file
from modules.suite_storage import new_project_file, project_destination, project_directory
from modules.qt_menus import (
    add_about_menu, add_full_screen_menu, add_quit_action, choose_project_name, open_startup_project,
)
from modules.qt_theme import add_theme_menu, theme_stylesheet
from modules.venice_credentials import (
    VeniceRequestAuth, get_environment_api_key, has_venice_credentials, keyring_enabled, require_venice_api_key,
)


# ---------------------------------------------------------------------------
# Venice API configuration
# ---------------------------------------------------------------------------

API_BASE_URL = "https://api.venice.ai/api/v1"

CHAT_URL = f"{API_BASE_URL}/chat/completions"
VIDEO_QUEUE_URL = f"{API_BASE_URL}/video/queue"
VIDEO_RETRIEVE_URL = f"{API_BASE_URL}/video/retrieve"
VIDEO_QUOTE_URL = f"{API_BASE_URL}/video/quote"
MODELS_URL = f"{API_BASE_URL}/models"

SEGMENT_MODEL = os.environ.get(
    "VENICE_SEGMENT_MODEL",
    "venice-uncensored-1-2",
).strip()

IMAGE_TO_VIDEO_MODE = "image-to-video"
TEXT_TO_VIDEO_MODE = "text-to-video"

DEFAULT_IMAGE_VIDEO_MODEL = os.environ.get(
    "VENICE_IMAGE_VIDEO_MODEL",
    "wan-2-7-image-to-video",
).strip()
DEFAULT_TEXT_VIDEO_MODEL = os.environ.get(
    "VENICE_TEXT_VIDEO_MODEL",
    "wan-2.5-preview-text-to-video",
).strip()
VIDEO_RESOLUTION = "1080p"
VIDEO_ASPECT_RATIO = "16:9"
WAN_3_ASPECT_RATIOS = ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4")
SEEDANCE_ASPECT_RATIOS = ("21:9", "16:9", "4:3", "1:1", "3:4", "9:16")

SEEDANCE_ENHANCED_R2V_MODEL = (
    "seedance-2-0-enhanced-reference-to-video"
)

PREFERRED_VIDEO_MODEL_IDS = {
    SEEDANCE_ENHANCED_R2V_MODEL,
}

HTTP_TIMEOUT = (30, 180)
DOWNLOAD_TIMEOUT = (30, 600)
FFMPEG_FRAME_TIMEOUT_SECONDS = int(
    os.environ.get("VENICE_FFMPEG_FRAME_TIMEOUT", "120")
)
FFMPEG_STITCH_TIMEOUT_SECONDS = int(
    os.environ.get("VENICE_FFMPEG_STITCH_TIMEOUT", "900")
)
SEEDANCE_CONSENT_TIMEOUT_SECONDS = int(
    os.environ.get("VENICE_SEEDANCE_CONSENT_TIMEOUT", "900")
)

VIDEO_JOB_TIMEOUT_SECONDS = int(
    os.environ.get("VENICE_VIDEO_TIMEOUT", "1800")
)

VIDEO_POLL_INTERVAL_SECONDS = float(
    os.environ.get("VENICE_VIDEO_POLL_INTERVAL", "5")
)

MAX_RETRIEVE_HTTP_500_RETRIES = int(
    os.environ.get("VENICE_VIDEO_MAX_HTTP_500_RETRIES", "3")
)

MAX_SOURCE_IMAGE_BYTES = 25 * 1024 * 1024
SETTINGS_ORG = "VeniceAI"
SETTINGS_APP = "Video"
RETAIN_INTERMEDIATE_FILES_KEY = "retain_intermediate_files"
STARTING_IMAGE_PATH_KEY = "starting_image_path"
PROMPT_DIRECTORY_KEY = "prompt_directory"
PROJECT_SUFFIX = ".venice-render.json"
PROJECT_FILTER = "Video Generator projects (*.venice-render.json *.json)"
MAX_SECONDS = 3600

COMPLETED_STATUSES = {
    "COMPLETED",
    "COMPLETE",
    "SUCCEEDED",
    "SUCCESS",
    "DONE",
}

FAILED_STATUSES = {
    "FAILED",
    "FAILURE",
    "ERROR",
    "CANCELLED",
    "CANCELED",
    "REJECTED",
}


# ---------------------------------------------------------------------------
# Data and exceptions
# ---------------------------------------------------------------------------

@dataclass
class Segment:
    """One generated video segment."""

    number: int
    duration_seconds: int
    description: str
    transition_note: str = ""
    first_frame_continuity: str = ""
    motion_continuation: str = ""
    final_frame: str = ""

    @property
    def duration(self):
        """Return Venice's duration string for this segment."""
        return f"{self.duration_seconds}s"


@dataclass
class VideoModelOption:
    """One selectable Venice video model."""

    model_id: str
    label: str
    uncensored: bool = False
    preferred: bool = False
    durations: tuple = ()
    resolutions: tuple = ()
    aspect_ratios: tuple = ()
    max_reference_images: int = 0
    constraints: dict = field(default_factory=dict)

    @property
    def allows_reference_start(self):
        """Offer a starting frame for reference models except Grok R2V."""
        return self.max_reference_images > 0 and "grok" not in self.model_id.lower()


@dataclass
class ManualScenePlan:
    """A snapshot of the authored prompts and matching clip paths for one operation."""

    prompts: list[str]
    clips: list[Path]
    scene_index: int | None
    continue_from_previous: bool = False


@dataclass
class RenderProject:
    """Store the current generator settings and completed render history."""

    name: str
    mode: str
    model: VideoModelOption
    output_directory: str
    starting_image: str = ""
    reference_images: list = field(default_factory=list)
    prompt: str = ""
    model_settings: dict = field(default_factory=dict)
    clip_seconds: int = 0
    multiplier: int = 1
    automatic_seconds: int = 60
    retain_intermediate_files: bool = False
    renders: list = field(default_factory=list)
    character_names: list = field(default_factory=list)
    manual_scenes: bool = False
    scene_prompts: list[str] = field(default_factory=list)
    scene_index: int = 0
    scene_cache_id: str = ""
    continue_from_previous: bool = False

    @classmethod
    def load(cls, path):
        """Validate a generator document before replacing the active project."""
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("project_type") == shared.PROJECT_TYPE:
            data = VideoSection(path, shared.VIDEO_GENERATOR).load()
        project = cls.from_data(data)
        project._project_paths(path.parent, loading=True)
        return project

    @classmethod
    def from_data(cls, data):
        """Validate a native generator payload and restore its model choices."""
        if not isinstance(data, dict) or data.pop("version", None) != 1:
            raise ValueError("Expected a version 1 Video Generator project.")
        try:
            model = data["model"]
            for key in ("durations", "resolutions", "aspect_ratios"):
                values = model.get(key, [])
                if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
                    raise ValueError("Invalid model choices.")
                model[key] = tuple(values)
            data["model"] = VideoModelOption(**model)
            project = cls(**data)
            if any(not isinstance(value, str) for value in (
                project.name, project.model.model_id, project.model.label,
                project.output_directory, project.starting_image, project.prompt,
            )):
                raise ValueError("Invalid project text.")
            if (not project.model.model_id.strip() or not project.output_directory.strip()
                    or project.mode not in (IMAGE_TO_VIDEO_MODE, TEXT_TO_VIDEO_MODE)):
                raise ValueError("Invalid model, mode or output directory.")
            project.validate_name()
            if not isinstance(project.character_names, list) or not all(
                    isinstance(key, str) and key for key in project.character_names):
                raise ValueError("Invalid character selection.")
            if len(set(project.character_names)) != len(project.character_names):
                raise ValueError("Duplicate character selection.")
            if not isinstance(project.reference_images, list) or not all(
                    isinstance(path, str) for path in project.reference_images):
                raise ValueError("Invalid reference images.")
            if (not isinstance(project.model_settings, dict) or not isinstance(project.model.constraints, dict)
                    or type(project.model.max_reference_images) is not int
                    or project.model.max_reference_images < 0
                    or {"model", "duration", "prompt"}.intersection(project.model_settings)):
                raise ValueError("Invalid model settings.")
            if not isinstance(project.retain_intermediate_files, bool):
                raise ValueError("Invalid intermediate file preference.")
            if (not isinstance(project.manual_scenes, bool)
                    or not isinstance(project.continue_from_previous, bool)
                    or not isinstance(project.scene_prompts, list)
                    or not all(isinstance(text, str) for text in project.scene_prompts)
                    or type(project.scene_index) is not int or project.scene_index < 0
                    or not isinstance(project.scene_cache_id, str)
                    or (project.scene_cache_id and UUID(project.scene_cache_id).hex != project.scene_cache_id)):
                raise ValueError("Invalid manual scene settings.")
            if not all(type(value) is int for value in (
                    project.clip_seconds, project.multiplier, project.automatic_seconds)):
                raise ValueError("Invalid duration settings.")
            if not (0 <= project.clip_seconds <= MAX_SECONDS
                    and 1 <= project.multiplier <= MAX_SECONDS // max(1, project.clip_seconds)
                    and 1 <= project.automatic_seconds <= MAX_SECONDS):
                raise ValueError("Duration settings are out of range.")
            if not isinstance(project.renders, list) or any(
                    type(render["index"]) is not int or render["index"] < 1
                    or not isinstance(render["prompt"], str) or not isinstance(render["output"], str)
                    for render in project.renders):
                raise ValueError("Invalid render history.")
            project.validate_media()
            return project
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid Video Generator project.") from exc

    def validate_name(self):
        """Require a project name that can be used as a single filename."""
        if not self.name.strip() or self.name in (".", "..") or any(char in self.name for char in "/\\\0"):
            raise ValueError("Enter a project name without path separators.")

    def validate_media(self):
        """Check remote inputs, destinations and saved upload receipts before use."""
        if mediaman.remote(self.output_directory):
            mediaman.parse(self.output_directory, output=True)
        for value in (self.starting_image, *self.reference_images, self.model_settings.get("end_image_url")):
            if isinstance(value, str) and mediaman.remote(value):
                mediaman.parse(value)
        for render in self.renders:
            if mediaman.remote(render["output"]):
                mediaman.parse(render["output"])
            if "pending_upload" in render:
                mediaman.parse(render["pending_upload"], output=True)

    def _project_paths(self, root, *, loading):
        def convert(value):
            if not value or value.startswith(("http://", "https://", "data:image:", "mediaman:")):
                return value
            if loading:
                return str((root / value).resolve())
            return stored_project_path(value, root)

        self.output_directory = convert(self.output_directory)
        self.starting_image = convert(self.starting_image)
        self.reference_images = [convert(value) for value in self.reference_images]
        if isinstance(self.model_settings.get("end_image_url"), str):
            self.model_settings["end_image_url"] = convert(self.model_settings["end_image_url"])
        for render in self.renders:
            for key in ("output", "parts_directory", "scene_directory"):
                if key in render:
                    render[key] = convert(render[key])
            if "scene_files" in render:
                render["scene_files"] = [convert(value) for value in render["scene_files"]]

    def save(self, path, *, new=False, production=None):
        """Atomically replace the project document after writing all settings."""
        self.validate_name()
        self.validate_media()
        if production is not None:
            production.prepare_generator(self)
            production.save({"version": 1, **asdict(self)}, [row["output"] for row in self.renders])
            return
        if Path(path).name == shared.PROJECT_FILE:
            raise ValueError("Open the production before saving its video settings.")
        snapshot = deepcopy(self)
        snapshot._project_paths(path.parent, loading=False)
        data = json.dumps({"version": 1, **asdict(snapshot)}, indent=2, ensure_ascii=False)
        encoded = (data + "\n").encode("utf-8")
        if new:
            write_new_file(path, encoded)
            return
        file = QSaveFile(str(path))
        if not file.open(QIODevice.WriteOnly) or file.write(encoded) != len(encoded) or not file.commit():
            raise OSError(file.errorString())

    def next_output(self, directory=None):
        """Advance past recorded renders and existing output files."""
        self.validate_name()
        index = max((render["index"] for render in self.renders), default=0) + 1
        directory = Path(directory or self.output_directory).expanduser().resolve()
        while True:
            output = directory / f"{self.name}-{index}.mp4"
            if not output.exists() and not output.is_symlink():
                return index, output
            index += 1

    @property
    def uses_continuation(self):
        """Indicate whether later manual scenes depend on the preceding clip."""
        return self.mode == IMAGE_TO_VIDEO_MODE and bool(self.starting_image or self.continue_from_previous)

    def manual_clip_paths(self, durations, reference_files, directory=None, *, production_root=None):
        """Identify each clip by its authored prompt, settings, inputs and any preceding frame."""
        root = Path(directory or self.output_directory).expanduser().resolve()
        directory = root / f"{self.name}-scenes-{self.scene_cache_id}"
        files = list(reference_files)
        if self.starting_image and self.mode == IMAGE_TO_VIDEO_MODE:
            files.insert(0, self.starting_image)
        media = []
        for filename in files:
            if isinstance(filename, Character):
                media.append(filename.reference_identity())
                continue
            if mediaman.remote(filename):
                media.append(mediaman.parse(filename)[:2])
                continue
            path = Path(filename).resolve()
            stat = path.stat()
            if production_root and path.is_relative_to(production_root):
                path = path.relative_to(production_root)
            media.append((str(path), stat.st_size, stat.st_mtime_ns))
        settings = self.model_settings
        if production_root and settings.get("end_image_url"):
            end = Path(settings["end_image_url"])
            if end.is_relative_to(production_root):
                settings = {**settings, "end_image_url": end.relative_to(production_root).as_posix()}
        framing = (self.mode, self.model.model_id, settings, media)
        clips = []
        previous = None
        for index, duration in enumerate(durations):
            prompt = self.scene_prompts[index].strip()
            final_image = settings.get("end_image_url") if index == len(durations) - 1 else None
            inputs = (framing, duration, prompt, previous, final_image)
            digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:24]
            clips.append(directory / f"scene-{index + 1:02d}-{digest}.mp4")
            if self.uses_continuation:
                previous = digest
        return clips


class VeniceAPIError(RuntimeError):
    """An HTTP error returned by the Venice API."""

    def __init__(self, status_code, url, body):
        self.status_code = status_code
        self.url = url
        self.body = body

        missing = self.missing_queue_fields() if url == VIDEO_QUEUE_URL else []
        summary = (
            "Required video parameters missing from the request: "
            + ", ".join(missing)
            + "\n\n"
            if missing else ""
        )
        super().__init__(
            f"Venice API returned HTTP {status_code} for:\n"
            f"{url}\n\n"
            f"{summary}"
            f"{body or '<empty response>'}"
        )

    def missing_queue_fields(self):
        """Read missing parameter paths from Venice's validation response."""
        try:
            data = json.loads(self.body)
        except (TypeError, ValueError):
            return []

        issues = data.get("issues") if isinstance(data, dict) else None
        if not isinstance(issues, list):
            return []

        fields = []
        for issue in issues:
            if not isinstance(issue, dict) or issue.get("message") != "Required":
                continue
            path = issue.get("path")
            if isinstance(path, list) and path:
                field = ".".join(str(part) for part in path)
                if field not in fields:
                    fields.append(field)
        return fields


class GenerationCancelled(RuntimeError):
    """Raised when a user cancels an active video operation."""


def model_text(model):
    """Return searchable text for a model metadata object."""
    return json.dumps(
        model,
        ensure_ascii=False,
        sort_keys=True,
    ).lower()


def model_identifier(model):
    """Return the Venice model ID from a model metadata object."""
    if not isinstance(model, dict):
        return ""

    value = model.get("id") or model.get("model")
    return str(value).strip() if value else ""


def model_display_name(model):
    """Return the human-readable model name when available."""
    if not isinstance(model, dict):
        return ""

    model_spec = model.get("model_spec")
    if isinstance(model_spec, dict):
        value = model_spec.get("name")
        if value:
            return str(value).strip()

    value = model.get("name")
    return str(value).strip() if value else ""


def normalize_model_list(data):
    """Return a list from Venice's model-list response shapes."""
    models = data.get("data", data) if isinstance(data, dict) else data

    if isinstance(models, dict):
        return list(models.values())

    if isinstance(models, list):
        return models

    return []


def is_text_to_video_model(model):
    """Return True for video models that accept text prompts."""
    if not isinstance(model, dict):
        return False

    model_type = str(model.get("type", "")).lower()
    text = model_text(model)

    if model_type and model_type != "video":
        return False

    advertised_mode = model_constraints(model).get("model_type")
    if advertised_mode:
        return advertised_mode == TEXT_TO_VIDEO_MODE

    text_to_video_markers = {
        "text-to-video",
        "text to video",
        "text_to_video",
        "text2video",
        "t2v",
    }

    return any(marker in text for marker in text_to_video_markers)


def is_image_to_video_model(model):
    """Return True for video models that accept an input image."""
    if not isinstance(model, dict):
        return False

    model_type = str(model.get("type", "")).lower()
    text = model_text(model)

    if model_type and model_type != "video":
        return False

    advertised_mode = model_constraints(model).get("model_type")
    if advertised_mode:
        return advertised_mode == IMAGE_TO_VIDEO_MODE

    image_to_video_markers = {
        "image-to-video",
        "image to video",
        "image_to_video",
        "image2video",
        "i2v",
        "reference-to-video",
        "reference to video",
        "reference_to_video",
        "r2v",
    }

    return any(marker in text for marker in image_to_video_markers)


def is_uncensored_model(model):
    """Use explicit catalog metadata, giving a boolean flag precedence over traits."""
    spec = model.get("model_spec") if isinstance(model, dict) else None
    if not isinstance(spec, dict):
        return False
    flag = spec.get("uncensored")
    if isinstance(flag, bool):
        return flag
    traits = spec.get("traits")
    return isinstance(traits, list) and "uncensored" in traits


def is_preferred_video_model_id(model_id):
    """Return True for models kept visible despite metadata labels."""
    return model_id.lower() in PREFERRED_VIDEO_MODEL_IDS


def is_preferred_video_model(model):
    """Return True for a locally preferred model."""
    return is_preferred_video_model_id(
        model_identifier(model).lower()
    )


def model_constraints(model):
    """Return provider-advertised constraints for a model."""
    if not isinstance(model, dict):
        return {}

    model_spec = model.get("model_spec")
    if isinstance(model_spec, dict):
        constraints = model_spec.get("constraints")
        if isinstance(constraints, dict):
            return constraints

    constraints = model.get("constraints")
    if isinstance(constraints, dict):
        return constraints

    return {}


def tuple_constraint(constraints, name):
    """Return one list-valued model constraint as a tuple of strings."""
    value = constraints.get(name)
    if not isinstance(value, list):
        return ()

    return tuple(str(item) for item in value if item)


def reference_image_limit(model):
    """Return supported flat reference-image count for one model."""
    model_id = model_identifier(model).lower()
    text = model_text(model)

    if (
        "reference-to-video" not in model_id
        and "r2v" not in text
    ):
        return 0

    if model_id.startswith("wan-3"):
        return 10

    if model_id.startswith("wan-2-7"):
        return 5

    if "seedance-2-5" in model_id:
        return 30

    if "seedance" in model_id:
        return 9

    if "grok" in model_id:
        return 7

    # Venice reference-to-video docs cap combined visual inputs at 7 for
    # Kling-style models; use that as a conservative flat-reference limit.
    return 7


def model_option(model):
    """Build a GUI option from model metadata."""
    model_id = model_identifier(model)
    name = model_display_name(model)
    uncensored = is_uncensored_model(model)
    preferred = is_preferred_video_model_id(
        model_id.lower()
    )
    constraints = model_constraints(model)

    if name and name != model_id:
        label = f"{name} ({model_id})"
    else:
        label = model_id

    if uncensored:
        label = f"{label} - uncensored"
    elif preferred:
        label = f"{label} - preferred"

    return VideoModelOption(
        model_id=model_id,
        label=label,
        uncensored=uncensored,
        preferred=preferred,
        durations=tuple(
            f"{value}s" if value.isdecimal() else value
            for value in tuple_constraint(constraints, "durations")
        ),
        resolutions=tuple_constraint(constraints, "resolutions"),
        aspect_ratios=(tuple_constraint(constraints, "aspect_ratios")
                       or tuple_constraint(constraints, "aspectRatios")),
        max_reference_images=reference_image_limit(model),
        constraints=constraints,
    )


def known_video_model_options(generation_mode):
    """Return local fallback model options not always advertised as uncensored."""
    if generation_mode != IMAGE_TO_VIDEO_MODE:
        return []

    return [
        VideoModelOption(
            model_id=SEEDANCE_ENHANCED_R2V_MODEL,
            label=(
                "Seedance 2.0 R2V Enhanced "
                f"({SEEDANCE_ENHANCED_R2V_MODEL}) - preferred"
            ),
            uncensored=False,
            preferred=True,
            durations=(
                "10s",
                "9s",
                "8s",
                "7s",
                "6s",
                "5s",
                "4s",
                "3s",
                "2s",
                "1s",
            ),
            resolutions=("1080p", "720p"),
            aspect_ratios=SEEDANCE_ASPECT_RATIOS,
            max_reference_images=9,
            constraints={"audio_configurable": True},
        ),
    ]


def extract_video_models(data, generation_mode):
    """Extract selectable video model options from API data."""
    if generation_mode == IMAGE_TO_VIDEO_MODE:
        predicate = is_image_to_video_model
        mode_label = "image-to-video"
    else:
        predicate = is_text_to_video_model
        mode_label = "text-to-video"

    options = [
        model_option(model)
        for model in normalize_model_list(data)
        if predicate(model) and model_identifier(model)
    ]

    existing_model_ids = {
        option.model_id
        for option in options
    }
    for known_option in known_video_model_options(generation_mode):
        if known_option.model_id not in existing_model_ids:
            options.append(known_option)

    options.sort(
        key=lambda option: (
            not (option.uncensored or option.preferred),
            option.label.lower(),
        )
    )

    preferred_count = sum(
        1
        for option in options
        if option.uncensored or option.preferred
    )

    if preferred_count:
        return (
            options,
            (
                f"Loaded {len(options)} {mode_label} models "
                f"({preferred_count} uncensored/preferred first)."
            ),
        )

    return (
        options,
        f"Loaded {len(options)} {mode_label} models.",
    )


def fallback_video_durations(model_id):
    """Return conservative durations for a manually entered model ID."""
    model_id_lower = model_id.lower()

    if "seedance-2-5" in model_id_lower:
        return tuple(
            f"{seconds}s"
            for seconds in range(30, 3, -1)
        )

    if "seedance" in model_id_lower:
        return tuple(
            f"{seconds}s"
            for seconds in range(15, 3, -1)
        )

    return ("15s", "10s", "5s")


def fallback_video_resolutions(model_id):
    """Return conservative resolutions for a manually entered model ID."""
    model_id_lower = model_id.lower()

    if "seedance-2-5" in model_id_lower:
        return ("720p", "480p")

    if "seedance" in model_id_lower:
        return ("1080p", "720p", "480p")

    return (VIDEO_RESOLUTION, "720p")


def fallback_reference_image_limit(model_id):
    """Return a flat-reference-image limit for a manual model option."""
    model_id_lower = model_id.lower()

    if (
        "reference-to-video" not in model_id_lower
        and "r2v" not in model_id_lower
    ):
        return 0

    if "seedance-2-5" in model_id_lower:
        return 30

    if "seedance" in model_id_lower:
        return 9

    return 7


def fallback_video_aspect_ratios(model_id):
    """Return conservative aspect ratios for a manually entered model ID."""
    model_id_lower = model_id.lower()

    if model_id_lower.startswith("wan-3"):
        return WAN_3_ASPECT_RATIOS

    if "seedance" in model_id_lower:
        return SEEDANCE_ASPECT_RATIOS

    return (VIDEO_ASPECT_RATIO,)

# ---------------------------------------------------------------------------
# Background worker
# ---------------------------------------------------------------------------

class VeniceVideoModelsWorker(QObject):
    """Load Venice video models outside the Qt event loop."""

    finished = Signal(object, str)
    failed = Signal(str)

    def __init__(self, api_key, generation_mode):
        super().__init__()
        self.api_key = api_key
        self.generation_mode = generation_mode

    def run(self):
        """Fetch current video models from Venice."""
        try:
            response = requests.get(
                MODELS_URL,
                headers={
                    "Authorization": f"Bearer {require_venice_api_key(self.api_key)}",
                    "Accept": "application/json",
                },
                params={
                    "type": "video",
                },
                timeout=HTTP_TIMEOUT,
            )

            diagnostic = VeniceVideoWorker.response_diagnostic(
                response
            )

            if not response.ok:
                raise VeniceAPIError(
                    response.status_code,
                    MODELS_URL,
                    diagnostic,
            )

            data = response.json()
            options, message = extract_video_models(
                data,
                self.generation_mode,
            )

            if not options:
                raise RuntimeError(
                    "The models API did not return any "
                    f"{self.generation_mode} models."
                )

            self.finished.emit(options, message)

        except (
            requests.RequestException,
            RuntimeError,
            ValueError,
        ) as exc:
            self.failed.emit(
                f"{type(exc).__name__}: {exc}"
            )


class VeniceVideoWorker(QObject):
    """Perform API and FFmpeg work outside the Qt event loop."""

    progress = Signal(int, str)
    segment_ready = Signal(str)
    seedance_consent_required = Signal(int, str, str, str)
    finished = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        api_key,
        prompt,
        source_file,
        output_file,
        video_model,
        generation_mode,
        total_seconds,
        segment_durations,
        video_resolution,
        video_aspect_ratio,
        reference_files,
        retain_intermediate_files,
        model_settings=None,
        character_prompt="",
        manual_plan=None,
    ):
        super().__init__()

        self.api_key = api_key
        self.prompt = prompt
        self.character_prompt = character_prompt
        self.manual_plan = manual_plan
        self.source_file = Path(source_file) if source_file else None
        self.output_file = Path(output_file)
        self.video_model = video_model
        self.generation_mode = generation_mode
        self.total_seconds = total_seconds
        self.segment_durations = list(segment_durations)
        self.video_resolution = video_resolution
        self.video_aspect_ratio = video_aspect_ratio
        self.reference_files = [
            Path(path)
            for path in reference_files
        ]
        self.retain_intermediate_files = retain_intermediate_files
        self.model_settings = dict(model_settings or {})
        self.destination_dir = self.output_file.parent
        self.output_stem = self.output_file.stem
        self.intermediate_files = []
        self.segment_prompts = []
        self.seedance_consent_event = threading.Event()
        self.seedance_consent_accepted = False
        self.cancel_event = threading.Event()

        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"
        self.session.auth = VeniceRequestAuth(self.api_key)

    def cancel(self):
        """Request cooperative cancellation from any thread."""
        self.cancel_event.set()
        self.seedance_consent_event.set()

    def check_cancelled(self):
        if self.cancel_event.is_set():
            raise GenerationCancelled("Generation cancelled by the user.")

    def wait_or_cancel(self, seconds):
        if self.cancel_event.wait(max(0, float(seconds))):
            self.check_cancelled()

    def run(self):
        """Run segmentation, generation, frame extraction, and stitching."""
        try:
            self.destination_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            self.verify_dependencies()

            if self.manual_plan and self.manual_plan.scene_index is None:
                self.segment_prompts = list(self.manual_plan.prompts)
                self.stitch_segments(self.manual_plan.clips, self.output_file)
                self.validate_media_file(self.output_file, "final video")
                self.finished.emit(str(self.output_file))
                return

            if (
                self.is_image_to_video
                and self.source_file is None
                and not self.model_settings.get("draft_task_id")
                and not self.reference_files
                and not has_visual_references(self.model_settings)
            ):
                raise RuntimeError(
                    "Image-to-video mode requires a starting "
                    "reference image."
                )

            if self.manual_plan:
                self._render_manual_scene()
                return

            self.estimate_generation_cost()

            self.progress.emit(
                0,
                "Segmenting the video prompt...",
            )

            segments = self.segment_story()
            self.save_segments_json(segments)

            current_image_path = self.source_file
            reference_data_urls = [
                self.image_to_data_url(path)
                for path in self.reference_files
            ]
            segment_files = []
            segment_count = len(segments)

            for segment in segments:
                self.check_cancelled()
                self.progress.emit(
                    segment.number - 1,
                    (
                        f"Preparing segment {segment.number} "
                        f"of {segment_count}..."
                    ),
                )

                output_path = (
                    self.destination_dir
                    / (
                        f"{self.output_stem}-segment-"
                        f"{segment.number:02d}.mp4"
                    )
                )

                output_path.unlink(missing_ok=True)
                self.track_intermediate_file(output_path)

                source_data_url = None
                if self.is_image_to_video and current_image_path is not None:
                    source_data_url = self.image_to_data_url(
                        current_image_path
                    )

                try:
                    self.generate_video_segment(
                        segment=segment,
                        output_path=output_path,
                        source_data_url=source_data_url,
                        reference_data_urls=reference_data_urls,
                    )
                except VeniceAPIError as exc:
                    stage = "queue" if exc.url == VIDEO_QUEUE_URL else "retrieval"
                    self.failed.emit(f"Segment {segment.number} of {segment_count} failed during {stage}.\n\n{exc}")
                    return

                self.validate_media_file(
                    output_path,
                    f"segment {segment.number}",
                )

                segment_files.append(output_path)
                self.segment_ready.emit(str(output_path))

                if (
                    current_image_path is not None
                    and segment.number < segment_count
                ):
                    continuation_frame = (
                        self.destination_dir
                        / (
                            f"{self.output_stem}-"
                            f"continuation-frame-"
                            f"{segment.number:02d}.jpg"
                        )
                    )

                    continuation_frame.unlink(missing_ok=True)
                    self.track_intermediate_file(
                        continuation_frame
                    )

                    self.progress.emit(
                        segment.number,
                        (
                            f"Extracting segment {segment.number}'s "
                            "final frame for visual continuity..."
                        ),
                    )

                    self.extract_final_frame(
                        output_path,
                        continuation_frame,
                        exact=True,
                    )

                    current_image_path = continuation_frame

                self.progress.emit(
                    segment.number,
                    (
                        f"Saved segment {segment.number} "
                        f"of {segment_count}."
                    ),
                )

            self.output_file.unlink(missing_ok=True)

            self.progress.emit(
                segment_count,
                "Stitching the segments with FFmpeg...",
            )

            self.stitch_segments(
                segment_files,
                self.output_file,
            )

            self.validate_media_file(
                self.output_file,
                "final video",
            )

            self.cleanup_intermediate_files()

            self.finished.emit(str(self.output_file))

        except Exception as exc:
            self.failed.emit(
                f"{type(exc).__name__}: {exc}"
            )

        finally:
            self.session.close()

    def _render_manual_scene(self):
        plan = self.manual_plan
        index = plan.scene_index
        segment = Segment(index + 1, self.segment_durations[index], plan.prompts[index])
        destination = plan.clips[index]
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_file():
            self.validate_media_file(destination, "saved scene")
            self.finished.emit(str(destination))
            return
        source = self.source_file
        if index and (source or plan.continue_from_previous):
            source = self.destination_dir / "continuation.jpg"
            self.extract_final_frame(plan.clips[index - 1], source, exact=True)
        self.estimate_generation_cost([segment.duration_seconds])
        try:
            self.generate_video_segment(
                segment, self.output_file,
                source_data_url=self.image_to_data_url(source) if source else None,
                reference_data_urls=[self.image_to_data_url(path) for path in self.reference_files],
            )
        except VeniceAPIError as exc:
            stage = "queue" if exc.url == VIDEO_QUEUE_URL else "retrieval"
            self.failed.emit(f"Scene {segment.number} failed during {stage}.\n\n{exc}")
            return
        self.validate_media_file(self.output_file, f"scene {segment.number}")
        publish_new_file(self.output_file, destination)
        self.output_file.unlink()
        if source and index:
            source.unlink(missing_ok=True)
        self.finished.emit(str(destination))

    @property
    def is_image_to_video(self):
        """Return True when using image-to-video generation."""
        return self.generation_mode == IMAGE_TO_VIDEO_MODE

    @staticmethod
    def plan_segment_durations(
        total_seconds,
        supported_durations=None,
    ):
        """Split requested seconds into supported segment durations."""
        total_seconds = int(total_seconds)

        allowed = []
        for duration in supported_durations or ():
            text = str(duration).strip().lower()
            if not text.endswith("s"):
                continue

            try:
                seconds = int(text[:-1])
            except ValueError:
                continue

            if seconds > 0:
                allowed.append(seconds)

        if not allowed:
            allowed = [15, 10, 5]

        allowed = sorted(set(allowed), reverse=True)
        possible = {0: []}

        for seconds in range(1, total_seconds + 1):
            best = None
            for duration in allowed:
                prior = possible.get(seconds - duration)
                if prior is None:
                    continue

                candidate = prior + [duration]
                if (
                    best is None
                    or len(candidate) < len(best)
                    or candidate > best
                ):
                    best = candidate

            if best is not None:
                possible[seconds] = best

        if total_seconds not in possible:
            supported = ", ".join(f"{duration}s" for duration in allowed)
            raise ValueError(
                f"The selected model cannot generate exactly "
                f"{total_seconds} seconds. Supported segment durations: "
                f"{supported}."
            )

        return possible[total_seconds]

    def track_intermediate_file(self, path):
        """Track a temporary artifact for optional cleanup."""
        path = Path(path)
        if path not in self.intermediate_files:
            self.intermediate_files.append(path)

    def cleanup_intermediate_files(self):
        """Delete intermediate artifacts when retention is disabled."""
        if self.retain_intermediate_files:
            self.progress.emit(
                len(self.segment_durations),
                "Retaining intermediate files.",
            )
            return

        removed = 0
        for path in self.intermediate_files:
            try:
                if path.exists():
                    path.unlink()
                    removed += 1
            except OSError as exc:
                self.progress.emit(
                    len(self.segment_durations),
                    (
                        f"Could not delete intermediate file "
                        f"{path.name}: {exc}"
                    ),
                )

        self.progress.emit(
            len(self.segment_durations),
            f"Removed {removed} intermediate file(s).",
        )

    def clip_payload(self, duration_seconds):
        """Return model, duration, and framing fields shared by quote and queue."""
        payload = {
            "model": self.video_model,
            "duration": f"{duration_seconds}s",
        }

        if self.video_resolution:
            payload["resolution"] = self.video_resolution

        if self.video_aspect_ratio:
            payload["aspect_ratio"] = self.video_aspect_ratio

        return payload

    def quote_payload(self, duration_seconds):
        """Return Venice video quote inputs for one segment."""
        payload = self.clip_payload(duration_seconds)
        for key in ("audio", "hdr", "draft", "draft_task_id", "reference_video_total_duration"):
            if key in self.model_settings:
                payload[key] = self.model_settings[key]
        matches_video = self.video_model.startswith("seedance-") and self.model_settings.get("reference_video_urls")
        if self.source_file and self.video_aspect_ratio == "auto" and not matches_video:
            payload["image_url"] = self.image_to_data_url(self.source_file)
        return payload

    def estimate_generation_cost(self, durations=None):
        """Log a Venice video quote total when the quote API is available."""
        total = 0.0

        try:
            for duration_seconds in durations or self.segment_durations:
                data = self.post_json(
                    VIDEO_QUOTE_URL,
                    self.quote_payload(duration_seconds),
                )
                quote = self.find_first_value(
                    data,
                    {"quote", "cost", "price", "amount"},
                )

                if quote is None:
                    raise RuntimeError(
                        "The quote response did not include a quote."
                    )

                total += float(quote)

        except (
            VeniceAPIError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as exc:
            self.progress.emit(
                0,
                f"Cost estimate unavailable: {exc}",
            )
            return

        self.progress.emit(
            0,
            self.format_generation_cost(total),
        )

    @staticmethod
    def format_generation_cost(total):
        """Return the user-facing total for a successful video quote."""
        return f"Estimated video generation cost: ${total:.4f}"

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @staticmethod
    def verify_dependencies():
        """Verify that FFmpeg is available."""
        if not shutil.which("ffmpeg"):
            raise RuntimeError(
                "FFmpeg was not found on PATH. Install FFmpeg before "
                "running video generation."
            )

    @staticmethod
    def validate_media_file(path, description):
        """Verify that a generated media file exists and is non-empty."""
        if not path.exists():
            raise RuntimeError(
                f"The {description} file was not created:\n{path}"
            )

        if path.stat().st_size == 0:
            raise RuntimeError(
                f"The {description} file is empty:\n{path}"
            )

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    @staticmethod
    def response_diagnostic(response):
        """Return a readable HTTP response body."""
        try:
            return json.dumps(
                response.json(),
                indent=2,
                ensure_ascii=False,
            )[:6000]
        except ValueError:
            return response.text[:6000]

    def post_json(self, url, payload):
        """POST JSON and return the decoded response."""
        try:
            response = self.session.post(
                url,
                headers={
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=HTTP_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Could not connect to Venice:\n{url}\n\n{exc}"
            ) from exc

        diagnostic = self.response_diagnostic(response)

        if not response.ok:
            raise VeniceAPIError(
                response.status_code,
                url,
                diagnostic,
            )

        try:
            return response.json()
        except ValueError as exc:
            raise RuntimeError(
                f"Venice returned a non-JSON response from:\n"
                f"{url}\n\n"
                f"{diagnostic}"
            ) from exc

    @staticmethod
    def describe_payload(payload):
        """Return a log-safe description of a video request payload."""
        description = {}

        for key, value in payload.items():
            if key in {
                "image_url",
                "reference_image_urls",
                "referenceImageUrls",
            }:
                if isinstance(value, list):
                    description[key] = [
                        VeniceVideoWorker.describe_image_value(item)
                        for item in value
                    ]
                    continue

                description[key] = VeniceVideoWorker.describe_image_value(
                    value
                )
            elif key.endswith(("_url", "_urls", "_references")) or key in {
                "elements", "keyframes",
            }:
                description[key] = f"{len(value)} item(s)" if isinstance(value, list) else "provided"
            elif key == "prompt":
                text = str(value or "")
                description["prompt_chars"] = len(text)
                description["prompt_preview"] = text[:240]
            else:
                description[key] = value

        return json.dumps(
            description,
            ensure_ascii=False,
            sort_keys=True,
        )

    @staticmethod
    def describe_image_value(value):
        """Return a log-safe description of an image URL or data URL."""
        text = str(value or "")
        if text.startswith("data:"):
            header = text.split(",", 1)[0]
            return f"{header},... ({len(text):,} chars)"

        return text

    @staticmethod
    def parse_json_diagnostic(text):
        """Parse a diagnostic JSON string if Venice returned one."""
        try:
            value = json.loads(text or "")
        except ValueError:
            return {}

        return value if isinstance(value, dict) else {}

    @classmethod
    def seedance_consent_info(cls, error):
        """Return consent info from a Venice needs_consent response."""
        if error.status_code != 409:
            return None

        data = cls.parse_json_diagnostic(error.body)
        error_data = data.get("error")
        if not isinstance(error_data, dict):
            error_data = {}

        code = str(
            error_data.get("code")
            or data.get("code")
            or data.get("error")
            or ""
        )
        consent_flow = str(
            data.get("consent_flow")
            or data.get("consentFlow")
            or ""
        )

        if (
            code != "needs_consent"
            and consent_flow != "seedance"
        ):
            return None

        consent = data.get("consent")
        if not isinstance(consent, dict):
            consent = {}

        roles = data.get("face_media_roles")
        if isinstance(roles, list):
            roles_text = ", ".join(
                str(role)
                for role in roles
            )
        else:
            roles_text = ""

        policy_text = str(
            consent.get("policy_text")
            or error_data.get("message")
            or "Seedance consent is required for this request."
        )
        docs_url = str(
            data.get("docs_url")
            or "https://docs.venice.ai/guides/media/seedance-face-consent"
        )

        return {
            "policy_text": policy_text,
            "roles_text": roles_text,
            "docs_url": docs_url,
        }

    @staticmethod
    def seedance_consent_payload():
        """Return Venice's required Seedance consent attestation."""
        return {
            "confirmed_terms_and_privacy": True,
            "confirmed_legal_right": True,
            "confirmed_screening_acknowledged": True,
        }

    def set_seedance_consent_response(self, accepted):
        """Receive the GUI consent decision."""
        self.seedance_consent_accepted = bool(accepted)
        self.seedance_consent_event.set()

    def request_seedance_consent(self, segment_number, info):
        """Ask the GUI thread for a Seedance consent decision."""
        self.seedance_consent_accepted = False
        self.seedance_consent_event.clear()
        self.seedance_consent_required.emit(
            segment_number,
            info["policy_text"],
            info["roles_text"],
            info["docs_url"],
        )
        if not self.seedance_consent_event.wait(
            SEEDANCE_CONSENT_TIMEOUT_SECONDS
        ):
            raise RuntimeError(
                "Timed out waiting for Seedance consent confirmation."
            )

        return self.seedance_consent_accepted

    @staticmethod
    def find_first_value(data, names):
        """Recursively find a scalar value associated with a candidate key."""
        if isinstance(data, dict):
            for key, value in data.items():
                if (
                    key in names
                    and value is not None
                    and value != ""
                    and not isinstance(value, (dict, list))
                ):
                    return value

            for value in data.values():
                found = VeniceVideoWorker.find_first_value(
                    value,
                    names,
                )

                if found is not None:
                    return found

        elif isinstance(data, list):
            for item in data:
                found = VeniceVideoWorker.find_first_value(
                    item,
                    names,
                )

                if found is not None:
                    return found

        return None

    @classmethod
    def get_queue_id(cls, data):
        """Extract the queue identifier from a queue response."""
        value = cls.find_first_value(
            data,
            {
                "queue_id",
                "queueId",
            },
        )

        return str(value) if value else None

    @classmethod
    def get_status(cls, data):
        """Extract and normalize a video job status."""
        value = cls.find_first_value(
            data,
            {
                "status",
                "state",
            },
        )

        if value is None:
            return "UNKNOWN"

        return str(value).strip().upper()

    @classmethod
    def get_download_url(cls, data):
        """Extract a completed-video URL."""
        value = cls.find_first_value(
            data,
            {
                "download_url",
                "downloadUrl",
                "video_url",
                "videoUrl",
                "output_url",
                "outputUrl",
                "file_url",
                "fileUrl",
                "asset_url",
                "assetUrl",
                "result_url",
                "resultUrl",
                "media_url",
                "mediaUrl",
                "url",
            },
        )

        return str(value) if value else None

    @staticmethod
    def describe_video_timing(average_execution_time, execution_duration):
        """Return a compact elapsed/estimated processing-time summary."""
        values = []

        for label, value in (
            ("elapsed", execution_duration),
            ("p80", average_execution_time),
        ):
            try:
                milliseconds = float(value)
            except (TypeError, ValueError):
                continue

            if milliseconds <= 0:
                continue

            values.append(
                f"{label} {milliseconds / 1000:.0f}s"
            )

        return ", ".join(values)

    # ------------------------------------------------------------------
    # Story segmentation
    # ------------------------------------------------------------------

    def segmentation_system_prompt(self):
        """Return the system prompt used to split video segments."""
        return (
            "You are an expert video generation prompt engineer "
            "specializing in temporal consistency. Your task is to break "
            "the provided story into a JSON array of sequential video "
            f"segments. Use the '{self.video_model}' model for best "
            "results. Return ONLY valid JSON without Markdown, code "
            "blocks, or commentary.\n\n"
            "CRITICAL RULES FOR CONTINUITY:\n"
            "1. MEMORY: The video model does not have memory. You must "
            "manually bridge the gap between segments.\n"
            "2. VISUAL RECAP: For every segment index > 1, the "
            "'description' field MUST begin with a summary of the "
            "previous segment's visual state (positions, clothing, "
            "camera angle, props).\n"
            "3. ANCHORING: The 'first_frame_continuity' field must "
            "EXACTLY match the 'final_frame' of the previous segment to "
            "force the model to start from that moment.\n\n"
            "JSON Structure:\n"
            "{\n"
            "  'segment': 1,\n"
            f"  'mode': '{self.generation_mode}',\n"
            f"  'model': '{self.video_model}',\n"
            "  'duration': '<segment duration, for example 15s>',\n"
            "  'description': 'Visual recap of previous state + current "
            "action',\n"
            "  'first_frame_continuity': 'Exact match of previous "
            "final_frame',\n"
            "  'motion_continuation': 'Specific movements',\n"
            "  'final_frame': 'The specific ending image you want',\n"
            "  'transition_note': 'Internal note for context'\n"
            "}"
        )

    def segment_story(self):
        """Split the video concept into timed segment prompts."""
        payload = {
            "model": SEGMENT_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": self.segmentation_system_prompt(),
                },
                {
                    "role": "user",
                    "content": self.segmentation_prompt(),
                },
            ],
            "temperature": 0.6,
            "max_tokens": min(
                12000,
                max(
                    2400,
                    len(self.segment_durations) * 700,
                ),
            ),
        }

        data = self.post_json(
            CHAT_URL,
            payload,
        )

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(
                "The segmentation response did not contain "
                "choices[0].message.content.\n\n"
                f"{json.dumps(data, indent=2)[:6000]}"
            ) from exc

        return self.parse_segments(str(content))

    def segmentation_prompt(self):
        """Create the segmentation-model instruction."""
        segment_count = len(self.segment_durations)
        segment_lines = "\n".join(
            (
                f"- Segment {index}: {duration} seconds"
            )
            for index, duration in enumerate(
                self.segment_durations,
                start=1,
            )
        )
        example_items = []
        for index, duration in enumerate(
            self.segment_durations,
            start=1,
        ):
            continuity = (
                "Match the supplied starting reference image."
                if index == 1
                else "Match the exact final frame of the previous segment."
            )
            final_note = (
                "Description of the final shot."
                if index == segment_count
                else "Exact visual state of the final frame."
            )
            example_items.append(
                "\n".join(
                    [
                        "  {",
                        f'    "segment": {index},',
                        (
                            '    "description": '
                            f'"Complete prompt for this {duration}-second segment.",'
                        ),
                        (
                            '    "first_frame_continuity": '
                            f'"{continuity}",'
                        ),
                        (
                            '    "motion_continuation": '
                            '"How the action continues from the first frame.",'
                        ),
                        (
                            '    "final_frame": '
                            f'"{final_note}",'
                        ),
                        f'    "transition_note": "{final_note}"',
                        "  }",
                    ]
                )
            )
        example_json = ",\n".join(example_items)

        if self.is_image_to_video and self.source_file:
            mode_context = """
The first segment starts from a reference image supplied separately.
Each later segment starts from the extracted final frame of the preceding
segment. The supplied image for each segment must be treated as the exact
first frame, not as loose inspiration.
""".strip()
            mode_requirement = (
                "Each description must work as a continuation-focused "
                "image-to-video prompt."
            )
        elif self.is_image_to_video:
            mode_context = "The model uses supplied visual references to maintain continuity."
            mode_requirement = "Keep the shared references consistent across clip descriptions."
        else:
            mode_context = (
                "All segments are generated from text prompts only; "
                "there is no source image."
            )
            mode_requirement = (
                "Each description must work as an independent "
                "text-to-video prompt."
            )

        return f"""
Divide the following video concept into exactly {segment_count} sequential
{self.generation_mode} prompts covering exactly {self.total_seconds} seconds.

Segment durations:
{segment_lines}

{mode_context}

Requirements:

1. Return exactly {segment_count} segments.
2. Each segment must describe action for its assigned duration.
3. Segment 2 must continue directly from the end of segment 1.
4. Each later segment must continue directly from the end of the prior segment.
5. Do not skip or compress the requested timeline.
6. Do not restart or recap the story in later segments.
7. Repeat important character, clothing, environment, lighting, camera,
   lens, and visual-style details when needed for consistency.
8. Describe subject movement, environmental movement, camera movement,
   composition, lighting, pacing, and the desired ending frame.
9. For every segment after 1, the first visible moment must match the prior
   segment's final frame: same character identity, clothing, pose,
   expression, body position, object positions, camera angle, lens,
   composition, lighting, color grade, and environment.
10. Avoid phrases that imply a new establishing shot, a scene reset,
    a recap, or a time jump unless the original concept explicitly asks
    for one.
11. Do not request captions, subtitles, logos, watermarks, or visible text.
12. The final segment must end with a satisfying final shot.
13. {mode_requirement}
14. Do not mention API parameters, duration fields, or source-image URLs
    inside the descriptions.
15. Preserve reference tags and names in the original concept exactly where used.

Return only a JSON array in exactly this form:

[
{example_json}
]

Original video concept:

{self.prompt}

{self.character_prompt}
""".strip()

    def parse_segments(self, content):
        """Parse and validate the segmentation JSON."""
        cleaned = content.strip()

        if cleaned.startswith("```"):
            lines = cleaned.splitlines()

            if lines and lines[0].strip().startswith("```"):
                lines = lines[1:]

            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]

            cleaned = "\n".join(lines).strip()

        first_bracket = cleaned.find("[")
        last_bracket = cleaned.rfind("]")

        if first_bracket < 0 or last_bracket < first_bracket:
            raise ValueError(
                "The segmentation model did not return a JSON array.\n\n"
                f"{content[:6000]}"
            )

        cleaned = cleaned[
            first_bracket:last_bracket + 1
        ]

        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ValueError(
                "The segmentation model returned invalid JSON.\n\n"
                f"JSON error: {exc}\n\n"
                f"{cleaned[:6000]}"
            ) from exc

        if not isinstance(data, list):
            raise ValueError(
                "The segmentation response must be a JSON array."
            )

        if len(data) != len(self.segment_durations):
            raise ValueError(
                f"The segmentation response contained {len(data)} "
                f"segments instead of {len(self.segment_durations)}."
            )

        segments = []

        for expected_number, item in enumerate(
            data,
            start=1,
        ):
            if not isinstance(item, dict):
                raise ValueError(
                    f"Segment {expected_number} is not a JSON object."
                )

            description = str(
                item.get("description", "")
            ).strip()

            transition_note = str(
                item.get("transition_note", "")
            ).strip()

            first_frame_continuity = str(
                item.get("first_frame_continuity", "")
            ).strip()

            motion_continuation = str(
                item.get("motion_continuation", "")
            ).strip()

            final_frame = str(
                item.get("final_frame", "")
            ).strip()

            if not description:
                raise ValueError(
                    f"Segment {expected_number} has no description."
                )

            # Derive numbering from array order to avoid model mistakes.
            segments.append(
                Segment(
                    number=expected_number,
                    duration_seconds=self.segment_durations[
                        expected_number - 1
                    ],
                    description=description,
                    transition_note=transition_note,
                    first_frame_continuity=first_frame_continuity,
                    motion_continuation=motion_continuation,
                    final_frame=final_frame,
                )
            )

        return segments

    def save_segments_json(self, segments):
        """Save generated prompts for inspection and reuse."""
        data = [
            {
                "segment": segment.number,
                "mode": self.generation_mode,
                "model": self.video_model,
                "duration": segment.duration,
                "description": segment.description,
                "first_frame_continuity": segment.first_frame_continuity,
                "motion_continuation": segment.motion_continuation,
                "final_frame": segment.final_frame,
                "transition_note": segment.transition_note,
            }
            for segment in segments
        ]

        output_path = (
            self.destination_dir
            / f"{self.output_stem}-segments.json"
        )

        output_path.write_text(
            json.dumps(
                data,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.track_intermediate_file(output_path)

    # ------------------------------------------------------------------
    # Image handling
    # ------------------------------------------------------------------

    @staticmethod
    def detect_image_mime_type(path):
        """Return an image MIME type from file bytes or filename."""
        path = Path(path)
        header = path.read_bytes()[:16]

        if header.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"

        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"

        if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
            return "image/webp"

        mime_type, _ = mimetypes.guess_type(
            str(path)
        )

        if mime_type and mime_type.startswith("image/"):
            return mime_type

        return None

    @staticmethod
    def image_to_data_url(path):
        """Convert an image file to a base64 data URL."""
        path = Path(path)

        if not path.exists():
            raise FileNotFoundError(
                f"Reference image does not exist:\n{path}"
            )

        if not path.is_file():
            raise ValueError(
                f"Reference path is not a file:\n{path}"
            )

        if path.stat().st_size > MAX_SOURCE_IMAGE_BYTES:
            raise ValueError(
                "The reference image exceeds the application's "
                "25 MB size limit."
            )

        mime_type = VeniceVideoWorker.detect_image_mime_type(
            path
        )

        if not mime_type or not mime_type.startswith("image/"):
            raise ValueError(
                f"The selected source is not a recognized image:\n{path}"
            )

        encoded = base64.b64encode(
            path.read_bytes()
        ).decode("ascii")

        return f"data:{mime_type};base64,{encoded}"

    @staticmethod
    def extract_final_frame(video_path, output_path, *, exact=False):
        """Extract a continuation frame, optionally using the last decoded frame."""
        ffmpeg_path = shutil.which("ffmpeg")

        if not ffmpeg_path:
            raise RuntimeError(
                "FFmpeg is required to extract continuation frames."
            )

        errors = []

        commands = [
            [
                ffmpeg_path,
                "-nostdin",
                "-y",
                "-sseof",
                "-0.50",
                "-i",
                str(video_path),
                "-map",
                "0:v:0",
                *(["-vf", "reverse"] if exact else []),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(output_path),
            ],
            [
                ffmpeg_path,
                "-nostdin",
                "-y",
                "-i",
                str(video_path),
                "-map",
                "0:v:0",
                "-vf",
                "reverse",
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(output_path),
            ],
        ]

        for command in commands:
            output_path.unlink(missing_ok=True)

            try:
                result = subprocess.run(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=FFMPEG_FRAME_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                errors.append(
                    "FFmpeg timed out while extracting a frame."
                )
                continue

            if (
                result.returncode == 0
                and output_path.exists()
                and output_path.stat().st_size > 0
            ):
                return

            errors.append(result.stderr[-3000:])

        raise RuntimeError(
            "FFmpeg could not extract a continuation frame.\n\n"
            + "\n\n".join(errors)[-6000:]
        )

    # ------------------------------------------------------------------
    # Video generation
    # ------------------------------------------------------------------

    def video_prompt_for_segment(self, segment):
        """Build the Venice prompt with explicit continuity guidance."""
        if self.manual_plan:
            return segment.description
        lines = []

        if self.is_image_to_video and self.source_file:
            lines.extend(
                [
                    (
                        "Continue from the supplied input image as the "
                        "exact first frame."
                    ),
                    (
                        "Preserve the same character identity, clothing, "
                        "pose, expression, body position, object positions, "
                        "camera angle, lens, composition, lighting, color "
                        "grade, and environment."
                    ),
                    (
                        "Do not restart the scene, introduce a new "
                        "establishing shot, or change the visual style."
                    ),
                ]
            )
        elif segment.number > 1:
            lines.extend(
                [
                    (
                        "Continue directly from the prior segment with no "
                        "scene reset, recap, or time jump."
                    ),
                    (
                        "Preserve character identity, clothing, location, "
                        "lighting, camera style, and pacing from the "
                        "previous segment."
                    ),
                ]
            )

        if self.reference_files:
            tags = ", ".join(
                reference_image_tag(
                    self.video_model,
                    index,
                )
                for index in range(
                    1,
                    len(self.reference_files) + 1,
                )
            )
            lines.append(
                "Use the uploaded reference images as identity, "
                "object, scene, and style anchors. They are available "
                f"in order as {tags}; preserve their appearance when "
                "the prompt refers to them."
            )

        if self.character_prompt:
            lines.append(self.character_prompt)

        if segment.first_frame_continuity:
            lines.append(
                "First-frame continuity: "
                + segment.first_frame_continuity
            )

        lines.append("Action: " + segment.description)

        if segment.motion_continuation:
            lines.append(
                "Motion continuation: "
                + segment.motion_continuation
            )

        final_frame = (
            segment.final_frame
            or segment.transition_note
        )
        if final_frame:
            lines.append(
                "End frame: " + final_frame
            )

        return "\n\n".join(lines)

    def reference_image_payload_key(self):
        """Return the model-specific flat reference-image field name."""
        model_id = self.video_model.lower()
        if "grok" in model_id:
            return "referenceImageUrls"

        return "reference_image_urls"

    def generate_video_segment(
        self,
        segment,
        output_path,
        source_data_url=None,
        reference_data_urls=None,
    ):
        """Queue, poll, download, and save one video segment."""
        self.check_cancelled()
        video_prompt = self.video_prompt_for_segment(
            segment
        )
        payload = self.clip_payload(segment.duration_seconds)
        payload["prompt"] = video_prompt
        self.segment_prompts.append(video_prompt)

        for key, value in self.model_settings.items():
            if key != "reference_video_total_duration":
                payload[key] = value

        if self.is_image_to_video and source_data_url:
            payload["image_url"] = source_data_url

        if "end_image_url" in payload:
            if segment.number == len(self.segment_durations):
                end_image = payload["end_image_url"]
                if not end_image.startswith(("http://", "https://", "data:")):
                    payload["end_image_url"] = self.image_to_data_url(end_image)
            else:
                del payload["end_image_url"]

        if reference_data_urls:
            payload[self.reference_image_payload_key()] = reference_data_urls

        self.queue_video_segment(segment, output_path, payload)

    def queue_video_segment(self, segment, output_path, payload):
        """Submit a prepared video request and retrieve its clip."""
        self.check_cancelled()
        label = f"Segment {segment.number}" if segment.number else "Title card"
        progress = max(0, segment.number - 1)
        self.progress.emit(
            progress,
            (
                f"{label} queue payload: "
                f"{self.describe_payload(payload)}"
            ),
        )

        try:
            queue_data = self.post_json(
                VIDEO_QUEUE_URL,
                payload,
            )
        except VeniceAPIError as exc:
            consent_info = self.seedance_consent_info(exc)
            if consent_info is None:
                raise

            self.progress.emit(
                progress,
                (
                    f"{label}: Seedance face-media "
                    "consent is required before queuing."
                ),
            )

            if not self.request_seedance_consent(
                segment.number,
                consent_info,
            ):
                raise RuntimeError(
                    "Seedance consent was not confirmed; generation stopped."
                ) from exc

            payload.setdefault("consents", {})
            payload["consents"]["seedance"] = (
                self.seedance_consent_payload()
            )
            self.progress.emit(
                progress,
                (
                    f"{label}: consent confirmed; "
                    "resubmitting queue request."
                ),
            )
            queue_data = self.post_json(
                VIDEO_QUEUE_URL,
                payload,
            )

        queue_id = self.get_queue_id(queue_data)
        # The retrieve endpoint requires the model ID used to queue the
        # generation. Some queue responses include nested or provider-facing
        # model values, so keep the submitted Venice model ID.
        if self.model_settings.get("draft") and queue_id:
            self.progress.emit(
                progress,
                f"{label} draft ID: {queue_id}",
            )
        queued_model = payload["model"]
        queued_download_url = self.get_download_url(
            queue_data
        )

        if not queue_id:
            if queued_download_url:
                self.download_video(
                    queued_download_url,
                    output_path,
                )
                return

            raise RuntimeError(
                "Venice accepted the video request but did not return "
                "a queue_id or download URL.\n\n"
                f"{json.dumps(queue_data, indent=2)[:6000]}"
            )

        self.progress.emit(
            progress,
            (
                f"{label} queued. "
                f"Queue ID: {queue_id}"
            ),
        )

        self.poll_video_job(
            queue_id=queue_id,
            segment=segment,
            output_path=output_path,
            queued_model=queued_model,
            queued_download_url=queued_download_url,
        )

    def poll_video_job(
        self,
        queue_id,
        segment,
        output_path,
        queued_model,
        queued_download_url,
    ):
        """Poll Venice until a queued video is available."""
        deadline = (
            time.monotonic()
            + VIDEO_JOB_TIMEOUT_SECONDS
        )

        payload = {
            "model": queued_model,
            "queue_id": queue_id,
        }

        last_status = None
        transient_failures = 0
        retrieve_http_500_failures = 0
        completed_without_url = 0
        last_status_progress_time = 0

        while time.monotonic() < deadline:
            self.check_cancelled()
            try:
                response = self.session.post(
                    VIDEO_RETRIEVE_URL,
                    headers={
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=HTTP_TIMEOUT,
                )
            except requests.RequestException as exc:
                transient_failures += 1

                delay = min(
                    30,
                    VIDEO_POLL_INTERVAL_SECONDS
                    * transient_failures,
                )

                self.progress.emit(
                    segment.number - 1,
                    (
                        f"Segment {segment.number}: network error; "
                        f"retrying in {delay:g} seconds..."
                    ),
                )

                self.wait_or_cancel(delay)
                continue

            content_type = response.headers.get(
                "Content-Type",
                "",
            ).lower()

            # Support a future/direct binary response.
            if (
                response.ok
                and (
                    "video/" in content_type
                    or "application/octet-stream" in content_type
                )
            ):
                temporary_path = output_path.with_suffix(
                    output_path.suffix + ".part"
                )

                temporary_path.write_bytes(
                    response.content
                )

                if temporary_path.stat().st_size == 0:
                    temporary_path.unlink(missing_ok=True)

                    raise RuntimeError(
                        "Venice returned an empty video response."
                    )

                temporary_path.replace(output_path)
                return

            if not response.ok:
                diagnostic = self.response_diagnostic(
                    response
                )

                # Venice repeats terminal job errors on every poll, including some HTTP 5xx responses.
                error_data = self.parse_json_diagnostic(diagnostic)
                if (
                    self.find_first_value(error_data, {"credits_refunded"}) is not None
                    or self.find_first_value(error_data, {"retryable"}) is False
                    or self.find_first_value(error_data, {"type"}) == "provider_content_policy"
                ):
                    raise VeniceAPIError(response.status_code, VIDEO_RETRIEVE_URL, diagnostic)

                if response.status_code in {
                    408,
                    409,
                    425,
                    429,
                    500,
                    502,
                    503,
                    504,
                }:
                    transient_failures += 1
                    if response.status_code == 500:
                        retrieve_http_500_failures += 1
                    else:
                        retrieve_http_500_failures = 0

                    delay = min(
                        30,
                        VIDEO_POLL_INTERVAL_SECONDS
                        * transient_failures,
                    )

                    diagnostic_summary = (
                        f"{diagnostic[:500].strip()}; "
                        if diagnostic.strip()
                        else ""
                    )

                    if (
                        response.status_code == 500
                        and retrieve_http_500_failures
                        >= MAX_RETRIEVE_HTTP_500_RETRIES
                    ):
                        raise RuntimeError(
                            f"Video segment {segment.number} failed after "
                            f"{retrieve_http_500_failures} consecutive "
                            "HTTP 500 retrieval errors.\n\n"
                            f"{diagnostic or '<empty response>'}"
                        )

                    self.progress.emit(
                        segment.number - 1,
                        (
                            f"Segment {segment.number}: temporary "
                            f"HTTP {response.status_code}; "
                            f"{diagnostic_summary}"
                            f"retrying "
                            f"in {delay:g} seconds..."
                        ),
                    )

                    self.wait_or_cancel(delay)
                    continue

                raise VeniceAPIError(
                    response.status_code,
                    VIDEO_RETRIEVE_URL,
                    diagnostic,
                )

            transient_failures = 0
            retrieve_http_500_failures = 0

            try:
                data = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    "The video retrieval response was neither JSON "
                    "nor video data.\n\n"
                    f"{response.text[:3000]}"
                ) from exc

            status = self.get_status(data)

            average_execution_time = self.find_first_value(
                data,
                {
                    "average_execution_time",
                    "averageExecutionTime",
                },
            )
            execution_duration = self.find_first_value(
                data,
                {
                    "execution_duration",
                    "executionDuration",
                },
            )

            timing = self.describe_video_timing(
                average_execution_time,
                execution_duration,
            )
            now = time.monotonic()

            if (
                status != last_status
                or now - last_status_progress_time >= 60
            ):
                message = (
                    f"Segment {segment.number}: "
                    f"status {status}, queue {queue_id}"
                )
                if timing:
                    message += f" ({timing})"

                self.progress.emit(
                    segment.number - 1,
                    message,
                )

                last_status = status
                last_status_progress_time = now

            if status in FAILED_STATUSES:
                error_value = self.find_first_value(
                    data,
                    {
                        "error",
                        "message",
                        "detail",
                        "failure_reason",
                        "failureReason",
                    },
                )

                diagnostic = (
                    str(error_value)
                    if error_value
                    else json.dumps(
                        data,
                        indent=2,
                        ensure_ascii=False,
                    )[:6000]
                )

                raise RuntimeError(
                    f"Video segment {segment.number} failed.\n\n"
                    f"{diagnostic}"
                )

            download_url = self.get_download_url(data)

            if download_url or (
                queued_download_url
                and status in COMPLETED_STATUSES
            ):
                self.progress.emit(
                    segment.number - 1,
                    (
                        f"Segment {segment.number} completed. "
                        "Downloading MP4..."
                    ),
                )

                self.download_video(
                    download_url or queued_download_url,
                    output_path,
                )

                return

            if status in COMPLETED_STATUSES:
                completed_without_url += 1

                # Permit several additional polls in case status and
                # media availability are not updated atomically.
                if completed_without_url >= 4:
                    raise RuntimeError(
                        "Venice marked the video as completed but did "
                        "not return a download URL.\n\n"
                        f"{json.dumps(data, indent=2)[:6000]}"
                    )
            else:
                completed_without_url = 0

            self.wait_or_cancel(VIDEO_POLL_INTERVAL_SECONDS)

        raise TimeoutError(
            f"Segment {segment.number}, queue {queue_id}, did not "
            f"complete within {VIDEO_JOB_TIMEOUT_SECONDS} seconds."
        )

    # ------------------------------------------------------------------
    # Video download
    # ------------------------------------------------------------------

    def download_video(self, url, output_path):
        """Download a completed MP4 without forwarding the API key."""
        url = str(url)

        if url.startswith("data:"):
            VeniceVideoWorker.write_data_url(
                url,
                output_path,
            )
            return

        parsed = urlparse(url)

        if parsed.scheme not in {"http", "https"}:
            raise ValueError(
                f"Unsupported video download URL:\n{url}"
            )

        temporary_path = output_path.with_suffix(
            output_path.suffix + ".part"
        )

        last_error = None

        for attempt in range(1, 5):
            temporary_path.unlink(missing_ok=True)

            try:
                # Use requests.get rather than the authenticated API
                # session so the Venice API key is not forwarded to a
                # third-party or signed media-storage URL.
                with requests.get(
                    url,
                    stream=True,
                    timeout=DOWNLOAD_TIMEOUT,
                    allow_redirects=True,
                ) as response:
                    response.raise_for_status()

                    content_type = response.headers.get(
                        "Content-Type",
                        "",
                    ).lower()

                    if "application/json" in content_type:
                        raise RuntimeError(
                            "The download URL returned JSON instead "
                            "of video data:\n"
                            f"{response.text[:3000]}"
                        )

                    with temporary_path.open("wb") as handle:
                        for chunk in response.iter_content(
                            chunk_size=1024 * 1024,
                        ):
                            self.check_cancelled()
                            if chunk:
                                handle.write(chunk)

                if (
                    not temporary_path.exists()
                    or temporary_path.stat().st_size == 0
                ):
                    raise RuntimeError(
                        "The downloaded video file was empty."
                    )

                temporary_path.replace(output_path)
                return

            except (
                requests.RequestException,
                OSError,
                RuntimeError,
            ) as exc:
                last_error = exc
                temporary_path.unlink(missing_ok=True)

                if attempt < 4:
                    self.wait_or_cancel(min(10, attempt * 2))

        raise RuntimeError(
            "Could not download the completed video after four "
            f"attempts.\n\n{last_error}"
        )

    @staticmethod
    def write_data_url(data_url, output_path):
        """Decode and save a base64 video data URL."""
        if "," not in data_url:
            raise ValueError(
                "The returned video data URL is malformed."
            )

        metadata, encoded = data_url.split(",", 1)

        if ";base64" not in metadata.lower():
            raise ValueError(
                "The returned video data URL is not base64 encoded."
            )

        try:
            decoded = base64.b64decode(
                encoded,
                validate=True,
            )
        except ValueError as exc:
            raise ValueError(
                "The returned video contains invalid base64 data."
            ) from exc

        output_path.write_bytes(decoded)

    # ------------------------------------------------------------------
    # FFmpeg stitching
    # ------------------------------------------------------------------

    @staticmethod
    def stitch_segments(segment_files, final_path, cancel_event=None):
        """Concatenate all segment files into one final MP4."""
        ffmpeg_path = shutil.which("ffmpeg")

        if not ffmpeg_path:
            raise RuntimeError(
                "FFmpeg was not found on PATH."
            )

        for segment_file in segment_files:
            if (
                not segment_file.exists()
                or segment_file.stat().st_size == 0
            ):
                raise RuntimeError(
                    f"Missing or empty segment:\n{segment_file}"
                )

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".txt",
            delete=False,
        ) as list_handle:
            list_path = Path(list_handle.name)

            for segment_file in segment_files:
                path_text = (
                    segment_file.resolve()
                    .as_posix()
                    .replace("'", "'\\''")
                )

                list_handle.write(
                    f"file '{path_text}'\n"
                )

        try:
            # First attempt a lossless concatenation. This preserves the
            # original embedded video and audio streams.
            copy_command = [
                ffmpeg_path,
                "-nostdin",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_path),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(final_path),
            ]

            if cancel_event is not None:
                try:
                    run_cancellable(copy_command, cancel_event)
                except OperationCancelled:
                    raise
                except RuntimeError:
                    copy_result = None
                else:
                    copy_result = type("Result", (), {"returncode": 0})()
            else:
                try:
                    copy_result = subprocess.run(
                        copy_command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=FFMPEG_STITCH_TIMEOUT_SECONDS,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError(
                        "FFmpeg timed out while stream-copy stitching "
                        "the generated segments."
                    ) from exc

            if (
                copy_result is not None
                and copy_result.returncode == 0
                and final_path.exists()
                and final_path.stat().st_size > 0
            ):
                return

            final_path.unlink(missing_ok=True)

            # If stream-copy concatenation fails, normalize the video and
            # preserve/re-encode an optional embedded audio stream.
            reencode_command = [
                ffmpeg_path,
                "-nostdin",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_path),
                "-fflags",
                "+genpts",
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(final_path),
            ]

            if cancel_event is not None:
                run_cancellable(reencode_command, cancel_event)
                reencode_result = type("Result", (), {"returncode": 0, "stderr": ""})()
            else:
                try:
                    reencode_result = subprocess.run(
                        reencode_command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=FFMPEG_STITCH_TIMEOUT_SECONDS,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError(
                        "FFmpeg timed out while re-encoding and stitching "
                        "the generated segments."
                    ) from exc

            if reencode_result.returncode != 0:
                raise RuntimeError(
                    "FFmpeg could not stitch the generated segments.\n\n"
                    f"{reencode_result.stderr[-6000:]}"
                )

        finally:
            list_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Qt GUI
# ---------------------------------------------------------------------------

def has_visual_references(settings):
    """Return whether optional model settings provide image or video references."""
    return any(settings.get(key) for key in (
        "image_references", "reference_video_urls", "video_references",
        "elements", "scene_image_urls",
    ))


def model_aspect_ratios(model, *, reference_video=False):
    """Return selectable ratios, including fallback choices for older Seedance reference projects."""
    ratios = model.aspect_ratios
    if model.model_id.startswith("seedance-") and fallback_reference_image_limit(model.model_id):
        ratios = ratios or SEEDANCE_ASPECT_RATIOS
        if reference_video:
            return tuple(dict.fromkeys((*ratios, "adaptive", "auto")))
    return ratios


def default_model_settings(model, mode):
    """Choose initial clip settings from the options the model advertises."""
    resolution = next(iter(model.resolutions), None)
    if VIDEO_RESOLUTION in model.resolutions:
        resolution = VIDEO_RESOLUTION
    ratios = model_aspect_ratios(model)
    ratio = VIDEO_ASPECT_RATIO if VIDEO_ASPECT_RATIO in ratios else next(iter(ratios), None)
    if mode == IMAGE_TO_VIDEO_MODE and "adaptive" in ratios and (
            model.model_id.startswith("wan-3") or not model.max_reference_images):
        ratio = "adaptive"
    elif mode == IMAGE_TO_VIDEO_MODE and not model.max_reference_images and "auto" in ratios:
        ratio = "auto"
    return {"resolution": resolution, "aspect_ratio": ratio}


class VideoSettingsDialog(QDialog):
    """Edit the public queue settings available for a selected video model."""

    def __init__(self, model, mode, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Model Settings · {model.model_id}")
        self.resize(640, 480)
        self.model = model
        self.settings = settings
        self.values = {}
        self.readers = {}
        panel = QWidget()
        self.form = QFormLayout(panel)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)

        self.add_choices("resolution", "Resolution", model.resolutions)
        self.add_choices("aspect_ratio", "Aspect ratio", model_aspect_ratios(model, reference_video=True))
        self.add_queue_fields(mode)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(scroll)
        layout.addWidget(buttons)

    def add_choices(self, key, label, choices, empty_label="Model default"):
        """Show a dropdown when the model publishes selectable values."""
        box = QComboBox()
        if key != "aspect_ratio" or not choices:
            box.addItem(empty_label, None)
        for value in choices:
            box.addItem(str(value), value)
        selection = self.settings.get(key)
        if key == "aspect_ratio" and selection not in choices:
            selection = VIDEO_ASPECT_RATIO
        box.setCurrentIndex(max(0, box.findData(selection)))
        box.setEnabled(bool(choices))
        self.form.addRow(label, box)
        self.readers[key] = box.currentData

    def add_checkbox(self, key, label, optional=False):
        """Add a checkbox with an optional third state for the model default."""
        box = QCheckBox()
        box.setTristate(optional)
        value = self.settings.get(key)
        if optional and value is None:
            box.setCheckState(Qt.CheckState.PartiallyChecked)
            box.setToolTip("Mixed state uses the model default.")
        else:
            box.setChecked(bool(value))
        self.form.addRow(label, box)
        self.readers[key] = lambda: (
            None if box.checkState() == Qt.CheckState.PartiallyChecked else box.isChecked()
        )

    def add_text(self, key, label, placeholder="", max_length=32767):
        """Add an optional textual queue parameter."""
        edit = QLineEdit(self.settings.get(key, ""))
        edit.setPlaceholderText(placeholder)
        edit.setMaxLength(max_length)
        self.form.addRow(label, edit)
        self.readers[key] = lambda: edit.text().strip() or None
        return edit

    def add_number(self, key, label, maximum):
        """Add an optional decimal input whose minimum state omits the field."""
        box = QDoubleSpinBox()
        box.setDecimals(3)
        box.setRange(-0.001, maximum)
        box.setSingleStep(0.05)
        box.setSpecialValueText("Model default")
        box.setValue(self.settings.get(key, box.minimum()))
        self.form.addRow(label, box)
        self.readers[key] = lambda: (
            None if box.value() == box.minimum() else box.value()
        )

    def add_list(self, key, label, limit, example):
        """Add a JSON array editor for URLs or structured media references."""
        edit = QTextEdit()
        edit.setAcceptRichText(False)
        edit.setFixedHeight(70)
        edit.setPlaceholderText(example)
        if key in self.settings:
            edit.setPlainText(json.dumps(self.settings[key], ensure_ascii=False))
        self.form.addRow(label, edit)

        def read():
            raw = edit.toPlainText().strip()
            if not raw:
                return None
            try:
                values = json.loads(raw)
            except ValueError as exc:
                raise ValueError(f"{label} requires a JSON array.") from exc
            if (
                not isinstance(values, list) or len(values) > limit
                or any(not isinstance(value, str if key.endswith("_urls") else dict)
                       for value in values)
            ):
                raise ValueError(f"{label} accepts up to {limit} entries in the shown format.")
            if key.endswith("_urls") and any(
                not value.startswith(("http://", "https://", "data:")) for value in values
            ):
                raise ValueError(f"{label} requires HTTP, HTTPS, or data URLs.")
            required_url = {"image_references": "image_url", "video_references": "video_url"}.get(key)
            if required_url and any(
                not isinstance(value.get(required_url), str)
                or not value[required_url].startswith(("http://", "https://", "data:"))
                for value in values
            ):
                raise ValueError(f"Each entry in {label} needs a valid {required_url}.")
            return values or None

        self.readers[key] = read

    def add_queue_fields(self, mode):
        """Add optional controls using catalog capabilities and API model rules."""
        c = self.model.constraints
        model_id = self.model.model_id.lower()
        reference = self.model.max_reference_images > 0
        image_mode = mode == IMAGE_TO_VIDEO_MODE
        wan3 = model_id.startswith("wan-3")
        seedance = model_id.startswith("seedance-")
        seedance25 = model_id.startswith("seedance-2-5")
        kling_elements = model_id.startswith(("kling-o3", "kling-v4")) and reference

        if c.get("audio_configurable"):
            self.add_checkbox("audio", "Generate audio", optional=True)
        if c.get("supportsHdr"):
            self.add_checkbox("hdr", "HDR")
        if c.get("supportsDraftMode", seedance25):
            self.add_checkbox("draft", "480p draft", optional=True)
            self.add_text("draft_task_id", "Upgrade draft ID", "Queue ID of a completed draft")
        if c.get("negative_prompt", not wan3):
            self.add_text("negative_prompt", "Negative prompt", max_length=32000)

        if image_mode and (
            c.get("end_image") or c.get("supportsEndImage")
            or ("image-to-video" in model_id and model_id.startswith(
                ("wan-", "seedance-", "veo3.1", "kling-")
            ))
            or kling_elements or "-transition" in model_id or "-first-last-frame-" in model_id
        ):
            edit = self.add_text("end_image_url", "Final clip end image", "Image URL or local file")
            browse = QPushButton("Browse…")
            browse.clicked.connect(lambda: self.browse_end_image(edit))
            remote = QPushButton("MediaMan…")
            remote.clicked.connect(lambda: self.choose_remote_image(edit))
            actions = QHBoxLayout()
            actions.addWidget(browse)
            actions.addWidget(remote)
            self.form.addRow("", actions)
        if c.get("image_strength") or c.get("supportsImageStrength"):
            self.add_number("image_strength", "Image strength", 1)
        if c.get("audio_input") and not (seedance and reference):
            self.add_text("audio_url", "Input audio", "WAV or MP3 URL")
        if model_id.startswith(("seedance-2-0", "seedance-2-5")):
            self.add_choices("bitrate_mode", "Output bitrate", ("standard", "high"))
        if seedance25 and reference:
            self.add_choices(
                "omni_reference_task_type", "Reference task",
                ("auto", "reference", "edit", "extend"),
            )
        if reference and (seedance or wan3 or c.get("per_reference_audio") or c.get("video_input")):
            self.add_list(
                "reference_video_urls", "Reference video URLs",
                5 if wan3 or c.get("per_reference_audio") else 10 if seedance25 else 3,
                '["https://example.com/clip.mp4"]',
            )
            if seedance:
                self.add_number(
                    "reference_video_total_duration", "Reference video seconds for quote",
                    30 if seedance25 else 15,
                )
        if reference and (seedance or wan3):
            self.add_list(
                "reference_audio_urls", "Reference audio URLs",
                5 if wan3 else 10 if seedance25 else 3,
                '["https://example.com/voice.mp3"]',
            )
        if reference and (c.get("per_reference_audio") or model_id.startswith("pixverse-c1")):
            example = (
                '[{"image_url":"https://example.com/image.png","type":"subject","ref_name":"Image1"}]'
                if model_id.startswith("pixverse-c1")
                else '[{"image_url":"https://example.com/image.png","audio_url":"https://example.com/voice.mp3"}]'
            )
            self.add_list("image_references", "Structured image references", self.model.max_reference_images, example)
        if reference and c.get("per_reference_audio"):
            self.add_list(
                "video_references", "Structured video references", 5,
                '[{"video_url":"https://example.com/clip.mp4","audio_url":"https://example.com/voice.mp3"}]',
            )
        if kling_elements:
            self.add_list(
                "elements", "Character or object elements", 4,
                '[{"frontal_image_url":"https://example.com/image.png"}]',
            )
            self.add_list(
                "scene_image_urls", "Scene image URLs", 4,
                '["https://example.com/scene.png"]',
            )
        if c.get("keyframes") or c.get("supportsKeyframes"):
            self.add_list(
                "keyframes", "Keyframes", 10,
                '[{"image_url":"https://example.com/image.png","frame_index":0}]',
            )
        if model_id == "minimax-h3-max-multi-angle":
            self.add_list(
                "camera_trajectory", "Camera trajectory", 12,
                '[{"time":0,"azimuth":0,"elevation":0,"distance":1},'
                '{"time":1,"azimuth":45,"elevation":10,"distance":1}]',
            )

    def browse_end_image(self, edit):
        """Choose a local image to send as the last frame."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose End Image", "", "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            edit.setText(path)

    def choose_remote_image(self, edit):
        """Pick the final frame from the MediaMan library."""
        try:
            images = mediaman.pick(self, current=edit.text())
        except RuntimeError as exc:
            QMessageBox.warning(self, "MediaMan", str(exc))
            return
        if images:
            edit.setText(images[0])

    def accept(self):
        """Validate selections and keep only values relevant to the chosen model."""
        try:
            values = {key: read() for key, read in self.readers.items()}
            if values.get("hdr") and values["resolution"] not in self.model.constraints.get("hdrResolutions", ()):
                resolutions = ", ".join(self.model.constraints.get("hdrResolutions", ()))
                raise ValueError(f"Select an HDR resolution ({resolutions}) or turn HDR off.")
            draft_id = values.get("draft_task_id")
            if values.get("draft") and values["resolution"] not in (None, "480p"):
                raise ValueError("Select 480p or Model default for a draft.")
            if draft_id:
                try:
                    values["draft_task_id"] = str(UUID(draft_id))
                except ValueError as exc:
                    raise ValueError("Enter the draft's queue ID as a UUID.") from exc
                if values.get("draft") or values["resolution"] not in (None, "1080p", "4k"):
                    raise ValueError("Turn off draft mode and select 1080p, 4k, or Model default to upgrade.")
                values.pop("draft", None)
            end_image = values.get("end_image_url")
            if (
                end_image and not end_image.startswith(("http://", "https://", "data:image:", "mediaman:"))
                and not Path(end_image).is_file()
            ):
                raise ValueError("Choose an existing end image or enter an image URL.")
            if end_image and mediaman.remote(end_image):
                mediaman.parse(end_image)
            frames = values.get("keyframes") or []
            indices = [frame.get("frame_index") for frame in frames]
            if any(type(index) is not int or index < 0 for index in indices):
                raise ValueError("Each keyframe needs a nonnegative integer frame_index.")
            if len(set(indices)) != len(indices) or any(not frame.get("image_url") for frame in frames):
                raise ValueError("Each keyframe needs an image_url and a unique frame_index.")
            videos = values.get("reference_video_urls")
            if values["aspect_ratio"] and values["aspect_ratio"] not in model_aspect_ratios(
                    self.model, reference_video=bool(videos)):
                raise ValueError("Select a fixed aspect ratio or supply a reference video.")
            if videos and values.get("video_references"):
                raise ValueError("Use either reference video URLs or structured video references.")
            if not videos:
                values.pop("reference_video_total_duration", None)
            elif "reference_video_total_duration" in values and not values["reference_video_total_duration"]:
                raise ValueError("Enter the combined reference video duration for the price quote.")
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid model settings", str(exc))
            return

        common_fields = {"resolution", "aspect_ratio"}
        self.values = {
            key: value for key, value in values.items()
            if value is not None or key in common_fields
        }
        super().accept()


class PromptEdit(QTextEdit):
    """Plain-text prompt editor."""

    def __init__(self):
        super().__init__()

        self.setAcceptRichText(False)
        self.setPlaceholderText(
            "Describe the complete video..."
        )


class VideoWindow(QMainWindow):
    """Main GUI window."""

    def __init__(self):
        super().__init__()

        self.thread = None
        self.worker = None
        self.model_thread = None
        self.model_worker = None
        self.generating = False
        self.model_settings = {}
        self.project_path = None
        self.project_lock = None
        self.production = None
        self.project = None
        self.pending_render = None
        self.input_workspace = None
        self.history_unsaved = False
        self.catalog = {}
        self.filtered_model = None
        self.clip_choices = {}

        self.api_key = "" if keyring_enabled() else (get_environment_api_key() or "").strip()
        self.settings = QSettings(
            SETTINGS_ORG,
            SETTINGS_APP,
        )

        self.setWindowTitle(
            "Venice AI Video"
        )
        self.resize(980, 790)
        file_menu = self.menuBar().addMenu("&File")
        self.project_actions = [
            file_menu.addAction("New Project…", self.new_project, "Ctrl+N"),
            file_menu.addAction("Open Project…", self.open_project, "Ctrl+O"),
            file_menu.addAction("Save Project", self.save_project, "Ctrl+S"),
        ]
        file_menu.addSeparator()
        self.load_prompt_action = file_menu.addAction("Open Prompt…", self.load_prompt_text)
        self.save_prompt_action = file_menu.addAction("Save Prompt…", self.save_prompt_text)
        self.retry_upload_action = file_menu.addAction("Retry MediaMan Upload", self.retry_upload)
        self.retry_upload_action.setEnabled(False)
        file_menu.addSeparator()
        add_quit_action(self, file_menu)
        add_full_screen_menu(self)
        add_about_menu(self, "Venice AI Video Generator",
                       "Create variable-length image-to-video and text-to-video productions with Venice models.")

        self.source_file_edit = QLineEdit()
        self.source_file_edit.setPlaceholderText(
            "Required for image-to-video"
        )
        self.source_file_edit.setText(
            self.load_starting_image_path()
        )
        self.source_file_edit.textChanged.connect(
            self.save_starting_image_path
        )

        self.source_file_button = QPushButton(
            "Browse..."
        )
        self.source_file_button.clicked.connect(
            self.choose_source_file
        )
        self.remote_source_button = QPushButton("MediaMan…")
        self.remote_source_button.clicked.connect(self.choose_remote_source)

        self.reference_files_edit = QLineEdit()
        self.reference_files_edit.setReadOnly(True)
        self.reference_files_edit.setPlaceholderText(
            "Optional for reference-to-video models"
        )
        self.reference_files = []

        self.reference_files_button = QPushButton(
            "Browse..."
        )
        self.reference_files_button.clicked.connect(
            self.choose_reference_files
        )
        self.remote_reference_button = QPushButton("MediaMan…")
        self.remote_reference_button.clicked.connect(self.choose_remote_references)

        self.clear_reference_files_button = QPushButton(
            "Clear"
        )
        self.clear_reference_files_button.clicked.connect(
            self.clear_reference_files
        )

        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText("Defaults to the project folder")
        self.output_dir_button = QPushButton("Browse...")
        self.output_dir_button.clicked.connect(self.choose_output_directory)
        self.remote_output_button = QPushButton("MediaMan…")
        self.remote_output_button.clicked.connect(self.choose_remote_output)
        self.output_dir_edit.textChanged.connect(self.update_output_preview)
        self.project_name_edit = QLineEdit()
        self.project_name_edit.setPlaceholderText("Create a project to set its name")
        self.project_name_edit.setEnabled(False)
        self.project_name_edit.textChanged.connect(self.update_output_preview)

        self.character_names = []
        self.character_summary = QLineEdit()
        self.character_summary.setReadOnly(True)
        self.character_summary.setPlaceholderText("No characters selected")
        self.choose_characters_button = QPushButton("Choose…")
        self.choose_characters_button.clicked.connect(self.choose_characters)
        self.character_editor_button = QPushButton("Character Editor…")
        self.character_editor_button.clicked.connect(self.open_character_editor)
        self.output_preview = QLabel("Choose a project name to preview the filename.")
        self.output_preview.setTextFormat(Qt.PlainText)

        self.clip_length_combo = QComboBox()
        self.clip_length_combo.currentIndexChanged.connect(self.clip_length_changed)
        self.multiplier_label = QLabel("Multiplier")
        self.multiplier_spin = QSpinBox()
        self.multiplier_spin.setRange(1, MAX_SECONDS)
        self.multiplier_spin.setPrefix("× ")
        self.multiplier_spin.valueChanged.connect(self.update_duration)
        self.output_seconds_spin = QSpinBox()
        self.output_seconds_spin.setRange(1, MAX_SECONDS)
        self.output_seconds_spin.setValue(60)
        self.output_seconds_spin.setSuffix(" s")
        self.output_seconds_spin.valueChanged.connect(self.update_duration)
        self.duration_label = QLabel()

        self.retain_intermediate_checkbox = QCheckBox(
            "Retain intermediate files"
        )
        self.retain_intermediate_checkbox.setChecked(
            self.load_retain_intermediate_files()
        )
        self.retain_intermediate_checkbox.stateChanged.connect(
            self.save_retain_intermediate_files
        )

        self.generation_mode_combo = QComboBox()
        self.generation_mode_combo.addItem(
            "Image-to-video",
            IMAGE_TO_VIDEO_MODE,
        )
        self.generation_mode_combo.addItem(
            "Text-to-video",
            TEXT_TO_VIDEO_MODE,
        )
        self.generation_mode_combo.currentIndexChanged.connect(
            self.generation_mode_changed
        )

        self.video_model_combo = QComboBox()
        self.video_model_combo.addItem(
            DEFAULT_IMAGE_VIDEO_MODEL,
            DEFAULT_IMAGE_VIDEO_MODEL,
        )
        self.video_model_combo.currentIndexChanged.connect(self.model_changed)
        self.uncensored_only = QCheckBox("Uncensored models only")
        self.uncensored_only.setToolTip(
            "Show only models Venice marks as uncensored. Each model applies its own content rules."
        )
        self.uncensored_only.toggled.connect(self.filter_video_models)
        self.aspect_ratio_combo = QComboBox()
        self.aspect_ratio_combo.currentIndexChanged.connect(self.aspect_ratio_changed)

        self.refresh_models_button = QPushButton(
            "Refresh Models"
        )
        self.refresh_models_button.clicked.connect(
            self.load_video_models
        )

        self.model_settings_button = QPushButton("Model Settings…")
        self.model_settings_button.clicked.connect(self.edit_model_settings)

        self.prompt_input = PromptEdit()
        self.scene_prompts = []
        self.manual_scenes = QCheckBox("Manual scenes")
        self.manual_scenes.setToolTip("Write and render one scene at a time without AI prompt generation.")
        self.manual_scenes.toggled.connect(self.update_prompt_mode)
        self.continue_from_previous = QCheckBox("Use previous frame")
        self.continue_from_previous.setToolTip(
            "Start scene 1 from references alone. For each later scene, send the preceding clip's last frame "
            "as the starting image alongside the same references."
        )
        self.source_file_edit.textChanged.connect(self.update_continuation_control)
        self.scene_combo = QComboBox()
        self.scene_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.scene_combo.currentIndexChanged.connect(self.show_scene_prompt)
        self.scene_input = PromptEdit()
        self.scene_input.setPlaceholderText("Enter the exact prompt for this scene…")
        self.scene_input.setToolTip("The scene text is sent as written. Selected reference images are sent separately.")
        self.scene_input.textChanged.connect(self.store_scene_prompt)
        self.load_scene_plan_button = QPushButton("Load Scene Plan…")
        self.load_scene_plan_button.clicked.connect(self.load_scene_plan)
        self.assemble_button = QPushButton("Assemble Video")
        self.assemble_button.clicked.connect(self.assemble_video)

        self.load_prompt_button = QPushButton(
            "Load Prompt"
        )
        self.load_prompt_button.clicked.connect(
            self.load_prompt_text
        )

        self.save_prompt_button = QPushButton(
            "Save Prompt"
        )
        self.save_prompt_button.clicked.connect(
            self.save_prompt_text
        )

        self.log_display = QTextBrowser()
        self.log_display.setReadOnly(True)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat(
            "Segment %v of %m"
        )

        self.generate_button = QPushButton(
            "Generate"
        )
        self.generate_button.clicked.connect(
            self.generate
        )

        self.status_label = QLabel("Ready")
        self.status_label.setTextInteractionFlags(
            Qt.TextSelectableByMouse
        )

        self.build_layout()
        self.model_changed()
        add_theme_menu(self, self.settings, on_change=self.apply_style)
        fit_window_to_available_screen(self, center=True)

        QTimer.singleShot(
            0,
            self.startup,
        )

    def build_layout(self):
        """Build the GUI layout."""
        source_row = QHBoxLayout()
        source_row.addWidget(
            self.source_file_edit,
            1,
        )
        source_row.addWidget(
            self.source_file_button
        )
        source_row.addWidget(self.continue_from_previous)
        source_row.addWidget(self.remote_source_button)

        reference_row = QHBoxLayout()
        reference_row.addWidget(
            self.reference_files_edit,
            1,
        )
        reference_row.addWidget(
            self.reference_files_button
        )
        reference_row.addWidget(
            self.clear_reference_files_button
        )
        reference_row.addWidget(self.remote_reference_button)

        output_row = QHBoxLayout()
        output_row.addWidget(self.output_dir_edit, 1)
        output_row.addWidget(self.output_dir_button)
        output_row.addWidget(self.remote_output_button)

        duration_row = QHBoxLayout()
        duration_row.addWidget(self.clip_length_combo)
        duration_row.addWidget(self.multiplier_label)
        duration_row.addWidget(self.multiplier_spin)
        duration_row.addWidget(self.output_seconds_spin)
        duration_row.addWidget(self.duration_label, 1)

        model_row = QHBoxLayout()
        model_row.addWidget(
            self.video_model_combo,
            1,
        )
        model_row.addWidget(self.uncensored_only)
        model_row.addWidget(self.model_settings_button)
        model_row.addWidget(
            self.refresh_models_button
        )

        project_row = QHBoxLayout()
        project_row.addWidget(self.project_name_edit, 1)
        self.project_buttons = []
        for label, action in zip(("New…", "Open…", "Save"), self.project_actions):
            button = QPushButton(label)
            button.clicked.connect(action.trigger)
            project_row.addWidget(button)
            self.project_buttons.append(button)

        character_row = QHBoxLayout()
        character_row.addWidget(self.character_summary, 1)
        character_row.addWidget(self.choose_characters_button)
        character_row.addWidget(self.character_editor_button)

        form = QFormLayout()
        form.addRow("Project name", project_row)
        form.addRow(
            "Mode",
            self.generation_mode_combo,
        )
        form.addRow(
            "Video model",
            model_row,
        )
        form.addRow("Aspect ratio", self.aspect_ratio_combo)
        form.addRow(
            "Starting image",
            source_row,
        )
        form.addRow(
            "Reference images",
            reference_row,
        )
        form.addRow("Characters", character_row)
        form.addRow("Clip length", duration_row)
        form.addRow("Output destination", output_row)
        form.addRow("Next render", self.output_preview)
        form.addRow("", self.retain_intermediate_checkbox)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self.assemble_button)
        button_row.addWidget(
            self.generate_button
        )

        prompt_button_row = QHBoxLayout()
        prompt_button_row.addWidget(self.manual_scenes)
        prompt_button_row.addWidget(self.scene_combo)
        prompt_button_row.addWidget(self.load_scene_plan_button)
        prompt_button_row.addStretch(1)
        prompt_button_row.addWidget(
            self.load_prompt_button
        )
        prompt_button_row.addWidget(
            self.save_prompt_button
        )

        layout = QVBoxLayout()
        layout.addLayout(form)
        self.prompt_label = QLabel("Video prompt")
        layout.addWidget(self.prompt_label)
        layout.addLayout(
            prompt_button_row
        )
        layout.addWidget(
            self.prompt_input,
            2,
        )
        layout.addWidget(self.scene_input, 2)
        self.update_prompt_mode()
        layout.addWidget(
            QLabel("Status log")
        )
        layout.addWidget(
            self.log_display,
            1,
        )
        layout.addWidget(
            self.progress_bar
        )
        layout.addLayout(
            button_row
        )
        layout.addWidget(
            self.status_label
        )

        central_widget = QWidget()
        central_widget.setLayout(layout)

        self.setCentralWidget(
            central_widget
        )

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
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
            QTextBrowser,
            QTextEdit {
                background: #2f3136;
                border: 1px solid #4b4f58;
                border-radius: 4px;
                color: #f1f3f4;
                padding: 7px;
                selection-background-color: #2f80ed; selection-color: palette(highlighted-text);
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

    def project_snapshot(self, name, directory, renders):
        """Capture the currently selected model, inputs, and duration plan."""
        return RenderProject(
            name=name,
            mode=self.selected_generation_mode(),
            model=self.selected_video_option(),
            output_directory=directory,
            starting_image=self.source_file_edit.text().strip(),
            reference_images=list(self.reference_files),
            character_names=list(self.character_names),
            prompt=self.prompt_input.toPlainText(),
            manual_scenes=self.manual_scenes.isChecked(),
            scene_prompts=list(self.scene_prompts),
            scene_index=max(0, self.scene_combo.currentIndex()),
            scene_cache_id=self.project.scene_cache_id if self.project else "",
            continue_from_previous=self.can_continue_from_previous() and self.continue_from_previous.isChecked(),
            model_settings=self.current_model_settings(),
            clip_seconds=self.clip_length_combo.currentData(),
            multiplier=self.multiplier_spin.value(),
            automatic_seconds=self.output_seconds_spin.value(),
            retain_intermediate_files=self.retain_intermediate_checkbox.isChecked(),
            renders=list(renders),
        )

    def confirm_project_change(self):
        """Offer to save edited settings before switching projects or closing."""
        if self.project is None:
            return True
        current = self.project_snapshot(
            self.project_name_edit.text().strip(), self.output_dir_edit.text().strip(), self.project.renders
        )
        if current == self.project and not self.history_unsaved:
            return True
        answer = QMessageBox.question(
            self, "Unsaved project", f"Save changes to {self.project_path.name}?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save,
        )
        return answer == QMessageBox.Discard or (answer == QMessageBox.Save and self.save_project())

    def new_project(self):
        """Start a new render history in its own suite project folder."""
        name, accepted = choose_project_name(self, "New Video Generator project")
        if not accepted or not self.confirm_project_change():
            return False
        try:
            path = new_project_file(name, PROJECT_SUFFIX, matches=lambda data: "renders" in data and
                                    "model" in data and "output_directory" in data)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Project error", str(exc))
            return False
        directory = self.output_dir_edit.text().strip()
        if not mediaman.remote(directory):
            directory = str(path.parent / "video")
        project = self.project_snapshot(path.parent.name, directory, [])
        project.scene_cache_id = uuid4().hex if project.manual_scenes else ""
        project.character_names = [key for key in self.character_names if not key.startswith("project:")]
        return self.activate_project(path, project)

    def open_project(self, *, path=None):
        """Open a saved generator project and restore its model and media choices."""
        if path is None:
            filename, _ = QFileDialog.getOpenFileName(
                self, "Open Video Generator project", str(project_directory()), PROJECT_FILTER
            )
        else:
            filename = str(path)
        if not filename or not self.confirm_project_change():
            return False
        return self.activate_project(Path(filename).resolve())

    def activate_project(self, path, new_project=None, *, image_id=None):
        """Hold an exclusive project lock while editing and rendering."""
        path = shared.manifest_path(path)
        production = None
        is_production = path.name == shared.PROJECT_FILE
        suffix = ".video-generator.lock" if is_production else ".lock"
        lock = self.project_lock if path == self.project_path else QLockFile(str(path) + suffix)
        lock.setStaleLockTime(0)
        if lock is not self.project_lock and not lock.tryLock(0):
            QMessageBox.warning(self, "Project unavailable", f"Could not lock {path}.")
            return False
        try:
            if new_project is None and is_production:
                production = VideoSection(path, shared.VIDEO_GENERATOR)
                data = production.load()
                if data is None:
                    model = VideoModelOption(DEFAULT_IMAGE_VIDEO_MODEL, DEFAULT_IMAGE_VIDEO_MODEL,
                                             durations=fallback_video_durations(DEFAULT_IMAGE_VIDEO_MODEL),
                                             resolutions=fallback_video_resolutions(DEFAULT_IMAGE_VIDEO_MODEL))
                    project = RenderProject(production.name, IMAGE_TO_VIDEO_MODE, model, str(production.output))
                    project.validate_name()
                else:
                    project = RenderProject.from_data(data)
                if image_id:
                    source = str(shared.image_resource(path, image_id))
            elif new_project is None:
                project = RenderProject.load(path)
            else:
                if path.exists():
                    raise FileExistsError("Choose a new filename or open the existing project.")
                project = new_project
                self._save_project_inputs(project, path, new=True)
        except (OSError, ValueError) as exc:
            if lock is not self.project_lock:
                lock.unlock()
            QMessageBox.critical(self, "Project error", str(exc))
            return False
        if self.project_lock is not None and self.project_lock is not lock:
            self.project_lock.unlock()
        self.project_lock = lock
        self.production = production
        self.project_path = path
        self.project = project
        self.history_unsaved = False
        self.setWindowTitle(f"Venice AI Video — {project.name}")
        self.project_name_edit.setEnabled(True)
        self.project_name_edit.setText(project.name)
        self.project_name_edit.setToolTip(str(path))
        self.set_character_names(project.character_names)
        self.output_dir_edit.setReadOnly(bool(production))
        self.output_dir_button.setEnabled(not production)
        self.remote_output_button.setEnabled(not production)
        self.output_dir_edit.setText(project.output_directory)
        self.update_output_preview()
        if new_project is None:
            self.restore_project(project)
            if production and image_id:
                self.use_production_image(source)
        action = "created" if new_project is not None else "opened"
        self.status_label.setText(f"Project {action}: {path.name}")
        return True

    def use_production_image(self, source):
        """Use a selected image as the opening frame or as a reference on reference-only models."""
        if self.selected_generation_mode() != IMAGE_TO_VIDEO_MODE:
            with QSignalBlocker(self.generation_mode_combo):
                self.generation_mode_combo.setCurrentIndex(self.generation_mode_combo.findData(IMAGE_TO_VIDEO_MODE))
            self.populate_models()
        option = self.selected_video_option()
        if option.max_reference_images and not option.allows_reference_start:
            self.reference_files = [source]
            self.update_reference_files_text()
        else:
            self.source_file_edit.setText(source)

    def restore_project(self, project):
        """Restore the saved model offline and refresh choices from a cached catalog."""
        with QSignalBlocker(self.uncensored_only):
            self.uncensored_only.setChecked(False)
        with QSignalBlocker(self.generation_mode_combo):
            self.generation_mode_combo.setCurrentIndex(self.generation_mode_combo.findData(project.mode))
        key = (project.mode, project.model.model_id)
        self.model_settings = {key: dict(project.model_settings)}
        self.clip_choices = {key: project.clip_seconds}
        self.source_file_edit.setText(project.starting_image)
        self.reference_files = list(project.reference_images)
        self.prompt_input.setPlainText(project.prompt)
        self.scene_prompts = list(project.scene_prompts)
        self.continue_from_previous.setChecked(project.continue_from_previous)
        with QSignalBlocker(self.manual_scenes):
            self.manual_scenes.setChecked(project.manual_scenes)
        self.retain_intermediate_checkbox.setChecked(project.retain_intermediate_files)
        self.output_seconds_spin.setValue(project.automatic_seconds)
        self.populate_models(project.model)
        self.multiplier_spin.setValue(project.multiplier)
        self.update_prompt_mode()
        self.scene_combo.setCurrentIndex(min(project.scene_index, self.scene_combo.count() - 1))
        if not self.production and project.mode not in self.catalog and has_venice_credentials(self.api_key):
            self.load_video_models()

    def _save_project_inputs(self, project, path, *, new=False):
        """Save local images beside the manifest, even after the project moves."""
        def install(value):
            if not value or value.startswith(("http://", "https://", "data:image:", "mediaman:")):
                return value
            return str(project_asset(path.parent, value, "images"))

        # Older projects can retain an existing external render destination.
        if not mediaman.remote(project.output_directory) and (
                path != self.project_path or project.output_directory != self.project.output_directory):
            project_destination(path.parent, project.output_directory)
        project.starting_image = install(project.starting_image)
        project.reference_images = [install(value) for value in project.reference_images]
        end = project.model_settings.get("end_image_url")
        if end:
            project.model_settings["end_image_url"] = install(end)
        project.save(path, new=new)
        self.source_file_edit.setText(project.starting_image)
        self.reference_files = list(project.reference_images)
        self.update_reference_files_text()
        self.model_settings[project.mode, project.model.model_id] = dict(project.model_settings)

    def save_project(self):
        """Save the current form while preserving all completed render records."""
        if self.project is None:
            return self.new_project()
        directory = self.output_dir_edit.text().strip()
        if not directory:
            QMessageBox.warning(self, "Missing directory", "Choose an output directory.")
            return False
        project = self.project_snapshot(self.project_name_edit.text().strip(), directory, self.project.renders)
        if project.manual_scenes and not project.scene_cache_id:
            project.scene_cache_id = uuid4().hex
        try:
            if self.production:
                project.save(self.project_path, production=self.production)
            else:
                self._save_project_inputs(project, self.project_path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Save project failed", str(exc))
            return False
        self.project = project
        if self.production:
            self.source_file_edit.setText(project.starting_image)
            self.reference_files = list(project.reference_images)
            self.update_reference_files_text()
            self.model_settings[(project.mode, project.model.model_id)] = dict(project.model_settings)
        self.history_unsaved = False
        self.setWindowTitle(f"Venice AI Video — {project.name}")
        self.project_name_edit.setText(project.name)
        self.update_output_preview()
        self.status_label.setText(f"Saved project: {self.project_path.name}")
        return True

    def update_output_preview(self):
        """Show the next available filename for the selected directory."""
        if self.project is None:
            return
        self.retry_upload_action.setEnabled(
            not self.generating and any("pending_upload" in item for item in self.project.renders)
        )
        directory = self.output_dir_edit.text().strip()
        if not directory:
            self.output_preview.setText("Choose an output directory.")
            return
        try:
            if mediaman.remote(directory):
                self.output_preview.setText(mediaman.parse(directory, output=True)[2])
                return
            preview = replace(self.project, name=self.project_name_edit.text().strip())
            self.output_preview.setText(preview.next_output(directory)[1].name)
        except (OSError, ValueError, RuntimeError) as exc:
            self.output_preview.setText(str(exc))

    def character_library(self):
        """Read current definitions so editor changes are available on the next request."""
        if self.project_path is None:
            return load_characters()
        return load_project_characters(ProjectPaths(self.project_path.parent))

    def set_character_names(self, names):
        """Keep scoped selection keys and display project-local names distinctly."""
        self.character_names = list(names)
        labels = [
            f"{key.removeprefix('project:')} (Project)" if key.startswith("project:") else key
            for key in names
        ]
        self.character_summary.setText(", ".join(labels))

    def choose_characters(self):
        """Select multiple characters, retaining missing keys until explicitly unchecked."""
        try:
            library = {character.selection_key: character for character in self.character_library()}
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "Character library", str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Choose characters")
        dialog.resize(460, 360)
        layout = QVBoxLayout(dialog)
        choices = QListWidget()
        for key in dict.fromkeys([*self.character_names, *library]):
            character = library.get(key)
            item = QListWidgetItem(character.display_name if character else f"{key} (missing)")
            item.setData(Qt.UserRole, key)
            item.setCheckState(Qt.Checked if key in self.character_names else Qt.Unchecked)
            if character:
                item.setToolTip(character.description)
            choices.addItem(item)
        layout.addWidget(choices)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            self.set_character_names([
                choices.item(index).data(Qt.UserRole)
                for index in range(choices.count())
                if choices.item(index).checkState() == Qt.Checked
            ])
        dialog.deleteLater()

    def open_character_editor(self):
        """Open the standalone editor with the active project's library when available."""
        script = Path(__file__).with_name("venice-ai-character-editor.py")
        args = [str(script)]
        if self.project_path is not None:
            args.append(str(self.project_path))
        started, _ = QProcess.startDetached(sys.executable, args)
        if not started:
            QMessageBox.warning(self, "Character Editor", "Could not start the Character Editor.")

    def character_inputs(self, option, reference_count):
        """Append local sheets or deferred MediaMan characters after explicit references."""
        if not self.character_names:
            return "", []
        library = {character.selection_key: character for character in self.character_library()}
        selected = []
        for key in self.character_names:
            if key not in library:
                raise ValueError(f"Character {key!r} is missing. Open Characters → Choose… to update the selection.")
            selected.append(library[key])
        first_index = None
        images = []
        if self.selected_generation_mode() == IMAGE_TO_VIDEO_MODE and option.max_reference_images:
            first_index = reference_count + 1
            for character in selected:
                if character.reference_views:
                    source = character.reference_source()
                    images.append(source if isinstance(source, Character) else str(source))
        return character_continuity(selected, option.model_id, first_image_index=first_index), images

    def choose_remote_source(self):
        """Select the starting image without downloading it until generation."""
        try:
            images = mediaman.pick(self, current=self.source_file_edit.text())
        except RuntimeError as exc:
            QMessageBox.warning(self, "MediaMan", str(exc))
            return
        if images:
            self.source_file_edit.setText(images[0])

    def choose_remote_references(self):
        """Replace the reference set with the ordered MediaMan selection."""
        try:
            images = mediaman.pick(self, limit=self.selected_video_option().max_reference_images,
                                   current=self.reference_files[0] if self.reference_files else "")
        except RuntimeError as exc:
            QMessageBox.warning(self, "MediaMan", str(exc))
            return
        if images:
            self.reference_files = images
            self.update_reference_files_text()

    def choose_remote_output(self):
        """Select the writable folder and requested filename for the final render."""
        name = self.project_name_edit.text().strip() or "video"
        try:
            destinations = mediaman.pick(self, filename=name + ".mp4", current=self.output_dir_edit.text())
        except RuntimeError as exc:
            QMessageBox.warning(self, "MediaMan", str(exc))
            return
        if destinations:
            self.output_dir_edit.setText(destinations[0])

    def choose_source_file(self):
        """Choose the starting reference image."""
        current_path = Path(
            self.source_file_edit.text().strip()
        )
        start_directory = (
            str(current_path.parent)
            if current_path.parent.exists()
            else ""
        )

        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Choose starting image",
            start_directory,
            (
                "Image files "
                "(*.png *.jpg *.jpeg *.webp);;"
                "All files (*)"
            ),
        )

        if filename:
            self.source_file_edit.setText(
                filename
            )
            self.save_starting_image_path()

    def local_directory(self):
        """Keep manual clips and recovery files beside the local project for remote outputs."""
        directory = self.output_dir_edit.text().strip()
        if mediaman.remote(directory):
            return str(self.project_path.parent) if self.project_path else str(Path.home())
        return directory

    def choose_output_directory(self):
        """Choose the directory for future numbered renders."""
        directory = QFileDialog.getExistingDirectory(
            self, "Choose output directory", self.local_directory()
        )
        if directory:
            if self.project_path:
                try:
                    project_destination(self.project_path.parent, directory)
                except ValueError as exc:
                    QMessageBox.warning(self, "Output directory", str(exc))
                    return
            self.output_dir_edit.setText(directory)

    def choose_reference_files(self):
        """Choose ordered reference images for R2V models."""
        option = self.selected_video_option()
        max_images = option.max_reference_images
        if max_images <= 0:
            QMessageBox.information(
                self,
                "Reference images unavailable",
                (
                    "The selected video model does not advertise "
                    "flat reference-image support."
                ),
            )
            return

        filenames, _ = QFileDialog.getOpenFileNames(
            self,
            f"Choose up to {max_images} reference images",
            "",
            (
                "Image files "
                "(*.png *.jpg *.jpeg *.webp);;"
                "All files (*)"
            ),
        )

        if not filenames:
            return

        if len(filenames) > max_images:
            QMessageBox.warning(
                self,
                "Too many reference images",
                (
                    f"The selected model supports up to {max_images} "
                    "reference image(s). Extra images were ignored."
                ),
            )
            filenames = filenames[:max_images]

        self.reference_files = [
            str(Path(filename))
            for filename in filenames
        ]
        self.update_reference_files_text()

    def clear_reference_files(self):
        """Clear selected reference images."""
        self.reference_files = []
        self.update_reference_files_text()

    def update_reference_files_text(self):
        """Update the reference image summary field."""
        if not self.reference_files:
            self.reference_files_edit.clear()
            self.update_source_controls()
            return

        option = self.selected_video_option()
        names = [
            (
                f"{reference_image_tag(option.model_id, index)}="
                f"{mediaman.parse(path)[2] if mediaman.remote(path) else Path(path).name}"
            )
            for index, path in enumerate(
                self.reference_files,
                start=1,
            )
        ]
        self.reference_files_edit.setText(
            "; ".join(names)
        )
        self.update_source_controls()

    def load_prompt_text(self):
        """Load prompt text from a plain-text file."""
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Load prompt",
            self.load_prompt_directory(),
            "Text files (*.txt);;Markdown files (*.md);;All files (*)",
        )

        if not filename:
            return

        path = Path(filename)

        try:
            text = path.read_text(
                encoding="utf-8"
            )
        except UnicodeDecodeError:
            text = path.read_text(
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            QMessageBox.critical(
                self,
                "Load prompt failed",
                f"Could not read prompt file:\n{path}\n\n{exc}",
            )
            return

        editor = self.scene_input if self.manual_scenes.isChecked() else self.prompt_input
        editor.setPlainText(text)
        self.save_prompt_directory(path.parent)
        self.status_label.setText(
            f"Loaded prompt: {path.name}"
        )

    def save_prompt_text(self):
        """Save the current prompt text to a plain-text file."""
        editor = self.scene_input if self.manual_scenes.isChecked() else self.prompt_input
        prompt = editor.toPlainText()

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Save prompt",
            self.load_prompt_directory(),
            "Text files (*.txt);;Markdown files (*.md);;All files (*)",
        )

        if not filename:
            return

        path = Path(filename)

        if not path.suffix:
            path = path.with_suffix(".txt")

        try:
            path.write_text(
                prompt,
                encoding="utf-8",
            )
        except OSError as exc:
            QMessageBox.critical(
                self,
                "Save prompt failed",
                f"Could not write prompt file:\n{path}\n\n{exc}",
            )
            return

        self.save_prompt_directory(path.parent)
        self.status_label.setText(
            f"Saved prompt: {path.name}"
        )

    def load_prompt_directory(self):
        """Return the persisted prompt file directory."""
        directory = str(
            self.settings.value(
                PROMPT_DIRECTORY_KEY,
                "",
            )
            or ""
        )

        if directory and Path(directory).is_dir():
            return directory

        return ""

    def save_prompt_directory(self, directory):
        """Persist the prompt file directory."""
        self.settings.setValue(
            PROMPT_DIRECTORY_KEY,
            str(directory),
        )
        self.settings.sync()

    def ensure_api_key(self):
        """Load or request the Venice API key."""
        if has_venice_credentials(self.api_key):
            return True

        api_key, accepted = QInputDialog.getText(
            self,
            "Venice API key",
            "Enter VENICE_API_KEY:",
            QLineEdit.Password,
        )

        if accepted and api_key.strip():
            self.api_key = api_key.strip()

            self.status_label.setText(
                "API key loaded for this session."
            )

            return True

        self.status_label.setText(
            "VENICE_API_KEY is required."
        )

        return False

    def load_retain_intermediate_files(self):
        """Return the persisted intermediate-file retention setting."""
        value = self.settings.value(
            RETAIN_INTERMEDIATE_FILES_KEY,
            False,
        )

        if isinstance(value, bool):
            return value

        return str(value).strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }

    def save_retain_intermediate_files(self, *_args):
        """Persist the intermediate-file retention setting."""
        if self.project is not None:
            return
        self.settings.setValue(
            RETAIN_INTERMEDIATE_FILES_KEY,
            self.retain_intermediate_checkbox.isChecked(),
        )
        self.settings.sync()

    def load_starting_image_path(self):
        """Return the persisted starting image path."""
        return str(
            self.settings.value(
                STARTING_IMAGE_PATH_KEY,
                "",
            )
            or ""
        )

    def save_starting_image_path(self, *_args):
        """Persist the starting image path."""
        if self.project is not None:
            return
        self.settings.setValue(
            STARTING_IMAGE_PATH_KEY,
            self.source_file_edit.text().strip(),
        )
        self.settings.sync()

    def startup(self):
        """Load session prerequisites after the window is visible."""
        self.update_source_controls()
        if self.production:
            return
        if not keyring_enabled() and self.ensure_api_key():
            self.load_video_models()

    def selected_generation_mode(self):
        """Return the selected generation mode."""
        mode = self.generation_mode_combo.currentData()
        return str(mode or IMAGE_TO_VIDEO_MODE)

    def default_video_model(self):
        """Return the default model for the selected generation mode."""
        if self.selected_generation_mode() == TEXT_TO_VIDEO_MODE:
            return DEFAULT_TEXT_VIDEO_MODEL

        return DEFAULT_IMAGE_VIDEO_MODEL

    def generation_mode_changed(self):
        """Select the mode's default model and update the media controls."""
        with QSignalBlocker(self.uncensored_only):
            self.uncensored_only.setChecked(False)
        if self.selected_generation_mode() == TEXT_TO_VIDEO_MODE:
            self.source_file_edit.clear()
            self.reference_files = []
        self.populate_models()
        self.load_video_models()

    def filter_video_models(self):
        """Filter the current catalog without silently changing the project's model."""
        self.populate_models(self.selected_video_option())

    def populate_models(self, selected=None):
        """Keep the saved model selectable while its catalog is unavailable."""
        mode = self.selected_generation_mode()
        options = self.catalog.get(mode, [])
        filtered = self.uncensored_only.isChecked()
        if filtered:
            options = [option for option in options if option.uncensored]
        model_id = selected.model_id if selected else self.default_video_model()
        self.filtered_model = None
        with QSignalBlocker(self.video_model_combo):
            self.video_model_combo.clear()
            for option in options:
                self.video_model_combo.addItem(option.label, option)
            index = self.find_video_model_index(model_id)
            if index < 0 and filtered:
                self.filtered_model = selected
                self.video_model_combo.setPlaceholderText(
                    "Select a model" if options else "No matches. Refresh Models or clear the filter."
                )
            elif index < 0 and selected:
                self.video_model_combo.addItem(selected.label, selected)
                index = self.video_model_combo.count() - 1
            elif not options:
                self.video_model_combo.addItem(model_id, model_id)
                index = 0
            self.video_model_combo.setCurrentIndex(index if filtered else max(0, index))
        self.model_changed()

    def model_changed(self):
        """List supported clip lengths and restore the model's last selection."""
        self.update_generate_button()
        if self.video_model_combo.currentIndex() < 0:
            return
        self.filtered_model = None
        option = self.selected_video_option()
        self.update_aspect_ratio()
        key = (self.selected_generation_mode(), option.model_id)
        lengths = supported_scene_durations(option)
        fallback = not lengths or not isinstance(self.video_model_combo.currentData(), VideoModelOption)
        if not lengths:
            lengths = sorted(int(value[:-1]) for value in fallback_video_durations(option.model_id))
        with QSignalBlocker(self.clip_length_combo):
            self.clip_length_combo.clear()
            for seconds in lengths:
                label = f"{seconds} s" + (" (estimated)" if fallback else "")
                self.clip_length_combo.addItem(label, seconds)
            self.clip_length_combo.addItem("Automatic", 0)
            choice = self.clip_choices.get(key, lengths[0])
            index = self.clip_length_combo.findData(choice)
            if index < 0:
                self.append_log(f"{option.label} no longer lists {choice} s. Using {lengths[0]} s.")
            self.clip_length_combo.setCurrentIndex(max(0, index))
        self.clip_length_changed()
        self.update_reference_files_text()

    def update_aspect_ratio(self):
        """Show the effective framing for the selected model and project."""
        settings = self.current_model_settings()
        ratios = model_aspect_ratios(
            self.selected_video_option(), reference_video=bool(settings.get("reference_video_urls"))
        )
        with QSignalBlocker(self.aspect_ratio_combo):
            self.aspect_ratio_combo.clear()
            for ratio in ratios:
                self.aspect_ratio_combo.addItem(ratio, ratio)
            if not ratios:
                self.aspect_ratio_combo.addItem("Model default", None)
            self.aspect_ratio_combo.setCurrentIndex(max(0, self.aspect_ratio_combo.findData(settings["aspect_ratio"])))
        self.aspect_ratio_combo.setEnabled(bool(ratios) and not self.generating)

    def aspect_ratio_changed(self):
        """Remember the main selector's choice for the selected model and mode."""
        key = (self.selected_generation_mode(), self.selected_video_model())
        self.model_settings.setdefault(key, {})["aspect_ratio"] = self.aspect_ratio_combo.currentData()

    def clip_length_changed(self):
        """Use the multiplier for fixed clips or the exact total for automatic planning."""
        seconds = self.clip_length_combo.currentData()
        self.clip_choices[self.selected_generation_mode(), self.selected_video_model()] = seconds
        self.multiplier_label.setVisible(bool(seconds))
        self.multiplier_spin.setVisible(bool(seconds))
        self.multiplier_spin.setEnabled(bool(seconds) and not self.generating)
        self.multiplier_spin.setMaximum(MAX_SECONDS // max(1, seconds))
        self.output_seconds_spin.setVisible(not seconds)
        self.update_duration()

    def planned_durations(self):
        """Return one duration per generation in playback order."""
        seconds = self.clip_length_combo.currentData()
        if seconds:
            return [seconds] * self.multiplier_spin.value()
        choices = [
            f"{self.clip_length_combo.itemData(index)}s"
            for index in range(self.clip_length_combo.count() - 1)
        ]
        return VeniceVideoWorker.plan_segment_durations(self.output_seconds_spin.value(), choices)

    def update_duration(self):
        """Display the requested total and the number of generations."""
        try:
            durations = self.planned_durations()
        except ValueError:
            self.duration_label.setText("Unsupported total")
            self.update_scenes([])
            return
        count = len(durations)
        self.duration_label.setText(f"{sum(durations)} s total · {count} clip{'s' if count != 1 else ''}")
        self.progress_bar.setRange(0, count)
        self.progress_bar.setValue(0)
        self.update_scenes(durations)

    def update_prompt_mode(self):
        """Switch between the video concept and independently authored scenes."""
        manual = self.manual_scenes.isChecked()
        self.prompt_input.setVisible(not manual)
        self.scene_input.setVisible(manual)
        self.scene_combo.setVisible(manual)
        self.load_scene_plan_button.setVisible(manual)
        self.assemble_button.setVisible(manual)
        self.retain_intermediate_checkbox.setVisible(not manual)
        self.update_continuation_control()
        self.prompt_label.setText("Scene prompt" if manual else "Video prompt")
        self.generate_button.setText("Render Scene" if manual else "Generate")
        if manual:
            self.update_duration()
        self.update_generate_button()

    def update_scenes(self, durations):
        """Display the elapsed time range for every scene, preserving existing drafts."""
        if not self.manual_scenes.isChecked():
            return
        self.scene_prompts.extend([""] * (len(durations) - len(self.scene_prompts)))
        index = max(0, self.scene_combo.currentIndex())
        with QSignalBlocker(self.scene_combo):
            self.scene_combo.clear()
            start = 0
            for number, duration in enumerate(durations, 1):
                end = start + duration
                self.scene_combo.addItem(f"Scene {number} · {start}–{end} s")
                start = end
            self.scene_combo.setCurrentIndex(min(index, len(durations) - 1))
        self.show_scene_prompt()

    def show_scene_prompt(self):
        """Load the selected scene without changing its saved text."""
        index = self.scene_combo.currentIndex()
        with QSignalBlocker(self.scene_input):
            self.scene_input.setPlainText(self.scene_prompts[index] if index >= 0 else "")
        self.scene_input.setEnabled(index >= 0 and not self.generating)
        self.update_generate_button()

    def store_scene_prompt(self):
        """Retain the current prompt when switching scenes or saving the project."""
        index = self.scene_combo.currentIndex()
        if index >= 0:
            self.scene_prompts[index] = self.scene_input.toPlainText()
        self.update_generate_button()

    def load_scene_plan(self):
        """Read a previously generated plan for review without contacting Venice."""
        filename, _ = QFileDialog.getOpenFileName(
            self, "Load Scene Plan", self.local_directory(), "Segment plans (*-segments.json)"
        )
        if not filename:
            return
        try:
            data = json.loads(Path(filename).read_text(encoding="utf-8"))
            durations = self.planned_durations()
            option = self.selected_video_option()
            mode = self.selected_generation_mode()
            if not isinstance(data, list) or len(data) != len(durations) or any(
                not isinstance(item, dict) or item.get("model") != option.model_id
                or item.get("mode") != mode or item.get("duration") != f"{duration}s"
                for item, duration in zip(data, durations)
            ):
                raise ValueError("Select a plan matching the current model, mode and clip lengths.")
            references = list(self.reference_files) if mode == IMAGE_TO_VIDEO_MODE else []
            character_prompt, images = self.character_inputs(option, len(references))
            worker = VeniceVideoWorker(
                api_key="", prompt="", source_file=self.source_file_edit.text().strip(),
                output_file=filename, video_model=option.model_id, generation_mode=mode,
                total_seconds=sum(durations), segment_durations=durations, video_resolution=None,
                video_aspect_ratio=None, reference_files=references + [
                    image.name if isinstance(image, Character) else image for image in images
                ],
                retain_intermediate_files=False, character_prompt=character_prompt,
            )
            try:
                prompts = [worker.video_prompt_for_segment(segment) for segment in worker.parse_segments(json.dumps(data))]
            finally:
                worker.session.close()
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Load Scene Plan", str(exc))
            return
        if any(self.scene_prompts) and QMessageBox.question(
                self, "Load Scene Plan", "Replace the current manual scene prompts with this plan?"
        ) != QMessageBox.Yes:
            return
        self.scene_prompts = prompts
        self.show_scene_prompt()
        self.status_label.setText("Loaded scene prompts for review. No video requests were sent.")
        path = Path(filename)
        if not path.name.endswith("-segments.json"):
            return
        stem = path.name.removesuffix("-segments.json")
        saved = [(i, path.with_name(f"{stem}-segment-{i + 1:02d}.mp4")) for i in range(len(durations))]
        saved = [(i, clip) for i, clip in saved if clip.is_file()]
        if saved and QMessageBox.question(
                self, "Reuse completed clips",
                f"Use the {len(saved)} existing clip(s) from this plan with the current project settings?"
        ) == QMessageBox.Yes:
            self._reuse_scene_clips(saved, durations, images)

    def _manual_clip_paths(self, durations, references):
        root = self.production.file.parent if self.production else None
        return self.project.manual_clip_paths(durations, references, self.local_directory(), production_root=root)

    def _reuse_scene_clips(self, saved, durations, character_images):
        if not self.save_project():
            return
        references = list(character_images)
        if self.project.mode == IMAGE_TO_VIDEO_MODE:
            references = self.project.reference_images + references
        try:
            targets = self._manual_clip_paths(durations, references)
            for index, clip in saved:
                if not scene_duration_matches(probe_video_duration(clip), durations[index]):
                    raise ValueError(f"Scene {index + 1} does not match the planned duration.")
                if self.project.uses_continuation and index and not targets[index - 1].is_file():
                    raise ValueError(f"Scene {index + 1} needs the previous clip.")
                target = targets[index]
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    publish_new_file(clip, target)
                self.append_log(f"Reused scene {index + 1} from {clip.name}.")
            next_index = next((i for i, clip in enumerate(targets) if not clip.is_file()), len(targets) - 1)
            self.scene_combo.setCurrentIndex(next_index)
            self.save_project()
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Reuse completed clips", str(exc))

    def can_continue_from_previous(self):
        """Check whether the project can opt into chaining after a reference-only first scene."""
        return (
            self.manual_scenes.isChecked()
            and self.selected_generation_mode() == IMAGE_TO_VIDEO_MODE
            and self.selected_video_option().allows_reference_start
            and not self.source_file_edit.text().strip()
        )

    def update_continuation_control(self):
        """Offer frame chaining for manual reference renders without an initial image."""
        available = self.can_continue_from_previous()
        self.continue_from_previous.setVisible(available)
        self.continue_from_previous.setEnabled(available and not self.generating)

    def update_source_controls(self):
        """Enable source-image controls only when the mode needs them."""
        is_image_mode = (
            self.selected_generation_mode()
            == IMAGE_TO_VIDEO_MODE
        )

        self.source_file_edit.setEnabled(
            is_image_mode and not self.generating
        )
        self.source_file_button.setEnabled(
            is_image_mode and not self.generating
        )
        self.remote_source_button.setEnabled(is_image_mode and not self.generating)

        if is_image_mode:
            self.source_file_edit.setPlaceholderText(
                "Required reference image for segment 1"
            )
        else:
            self.source_file_edit.setPlaceholderText(
                "Not used in text-to-video mode"
            )

        option = self.selected_video_option()
        self.update_continuation_control()
        reference_enabled = (
            is_image_mode
            and option.max_reference_images > 0
            and not self.generating
        )
        self.reference_files_edit.setEnabled(
            reference_enabled
        )
        self.reference_files_button.setEnabled(
            reference_enabled
        )
        self.remote_reference_button.setEnabled(reference_enabled)
        self.clear_reference_files_button.setEnabled(
            reference_enabled
            and bool(self.reference_files)
        )

        if is_image_mode and option.max_reference_images > 0:
            self.source_file_edit.setPlaceholderText("Optional when image or video references are supplied")
            first_tag = reference_image_tag(
                option.model_id,
                1,
            )
            second_tag = reference_image_tag(
                option.model_id,
                2,
            )
            self.reference_files_edit.setPlaceholderText(
                f"Optional; up to {option.max_reference_images} images "
                f"as {first_tag}, {second_tag}, ..."
            )
        else:
            self.reference_files_edit.setPlaceholderText(
                "Only available for reference-to-video models"
            )

    def load_video_models(self):
        """Load current video models into the dropdown."""
        if self.model_thread is not None:
            return

        if not self.ensure_api_key():
            return

        generation_mode = self.selected_generation_mode()

        self.status_label.setText(
            f"Loading {generation_mode} models..."
        )
        self.refresh_models_button.setDisabled(True)
        self.generate_button.setDisabled(True)

        self.model_thread = QThread(self)
        self.model_worker = VeniceVideoModelsWorker(
            self.api_key,
            generation_mode,
        )

        self.model_worker.moveToThread(
            self.model_thread
        )

        self.model_thread.started.connect(
            self.model_worker.run
        )

        self.model_worker.finished.connect(
            self.video_models_loaded
        )

        self.model_worker.failed.connect(
            self.video_models_failed
        )

        self.model_worker.finished.connect(
            self.model_thread.quit
        )

        self.model_worker.failed.connect(
            self.model_thread.quit
        )

        self.model_thread.finished.connect(
            self.model_worker.deleteLater
        )

        self.model_thread.finished.connect(
            self.model_thread.deleteLater
        )

        self.model_thread.finished.connect(
            self.clear_model_worker
        )

        self.model_thread.start()

    def video_models_loaded(self, options, message):
        """Populate the video model dropdown with API results."""
        if self.model_worker.generation_mode != self.selected_generation_mode():
            return
        current = self.selected_video_option()
        self.catalog[self.selected_generation_mode()] = options

        for option in options:
            key = (self.selected_generation_mode(), option.model_id)
            saved = self.model_settings.get(key)
            if saved:
                for field_name, allowed in (
                    ("resolution", option.resolutions),
                    ("aspect_ratio", model_aspect_ratios(option, reference_video=bool(saved.get("reference_video_urls")))),
                ):
                    if saved.get(field_name) is not None and saved[field_name] not in allowed:
                        saved.pop(field_name)
                if not option.constraints.get("audio_configurable"):
                    saved.pop("audio", None)
                resolution = saved.get("resolution", default_model_settings(option, key[0])["resolution"])
                if resolution not in option.constraints.get("hdrResolutions", ()):
                    saved.pop("hdr", None)
        keep_current = self.project is not None or any(option.model_id == current.model_id for option in options)
        self.populate_models(current if keep_current else None)
        self.status_label.setText(message)
        self.append_log(message)
        self.update_source_controls()

    def video_models_failed(self, message):
        """Report model-loading failures while preserving fallback model."""
        self.status_label.setText(
            "Could not load video models."
        )
        self.append_log(
            f"Model load error: {message}"
        )

    def clear_model_worker(self):
        """Clear model-loader references after thread termination."""
        previous_mode = self.model_worker.generation_mode
        self.model_thread = None
        self.model_worker = None
        if self.thread is None:
            self.refresh_models_button.setDisabled(False)
            self.update_generate_button()
            if previous_mode != self.selected_generation_mode():
                self.load_video_models()

    def find_video_model_index(self, model_id):
        """Find a model option by model ID."""
        for index in range(self.video_model_combo.count()):
            option = self.video_model_combo.itemData(index)
            if isinstance(option, VideoModelOption):
                if option.model_id == model_id:
                    return index
            elif option == model_id:
                return index

        return -1

    def selected_video_option(self):
        """Return the selected model option with constraints."""
        if self.video_model_combo.currentIndex() < 0 and self.filtered_model is not None:
            return self.filtered_model
        option = self.video_model_combo.currentData()
        if isinstance(option, VideoModelOption):
            return option

        model_id = (
            str(option).strip()
            if option
            else self.video_model_combo.currentText().strip()
        )

        if not model_id:
            model_id = self.default_video_model()

        model_id_lower = model_id.lower()
        return VideoModelOption(
            model_id=model_id,
            label=model_id,
            preferred=is_preferred_video_model_id(model_id_lower),
            durations=fallback_video_durations(model_id),
            resolutions=fallback_video_resolutions(model_id),
            aspect_ratios=(
                fallback_video_aspect_ratios(model_id)
                if (self.selected_generation_mode() == TEXT_TO_VIDEO_MODE
                    or model_id_lower.startswith("wan-3")
                    or (model_id_lower.startswith("seedance-") and fallback_reference_image_limit(model_id)))
                else ()
            ),
            max_reference_images=fallback_reference_image_limit(model_id),
        )

    def selected_video_model(self):
        """Return the selected Venice video model ID."""
        return self.selected_video_option().model_id

    def current_model_settings(self):
        """Return remembered choices and generation defaults for this model."""
        model = self.selected_video_option()
        key = (self.selected_generation_mode(), model.model_id)
        defaults = default_model_settings(model, key[0])
        settings = {**defaults, **self.model_settings.get(key, {})}
        ratios = model_aspect_ratios(model, reference_video=bool(settings.get("reference_video_urls")))
        if settings["aspect_ratio"] not in ratios:
            settings["aspect_ratio"] = defaults["aspect_ratio"]
        return settings

    def edit_model_settings(self):
        """Edit generation parameters for the currently selected model."""
        model = self.selected_video_option()
        key = (self.selected_generation_mode(), model.model_id)
        dialog = VideoSettingsDialog(model, key[0], self.current_model_settings(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.model_settings[key] = dialog.values
            self.update_aspect_ratio()

    def assemble_video(self):
        """Join all matching manual clips locally without a new Venice request."""
        self.generate(assemble=True)

    def stage_images(self, source, references, settings):
        """Download remote frames once per job, leaving the saved settings untouched."""
        end = settings.get("end_image_url")
        if not any(mediaman.remote(value) or isinstance(value, Character) for value in (source, *references, end)):
            return source, references
        self.input_workspace = tempfile.TemporaryDirectory(prefix="venice-images-")
        directory = Path(self.input_workspace.name)

        def resolve(value):
            if isinstance(value, Character):
                return str(value.reference_image(directory, parent=self))
            return mediaman.download(self, value, directory) if mediaman.remote(value) else value

        if mediaman.remote(end):
            settings["end_image_url"] = resolve(end)
        return resolve(source), [resolve(value) for value in references]

    def clear_images(self):
        """Remove downloaded frames after the worker has released them."""
        if self.input_workspace:
            self.input_workspace.cleanup()
            self.input_workspace = None

    def generate(self, *, assemble=False):
        """Validate input and start generation."""
        if self.thread is not None or self.model_thread is not None or self.video_model_combo.currentIndex() < 0:
            return

        manual = self.manual_scenes.isChecked()
        editor = self.scene_input if manual else self.prompt_input
        prompt = editor.toPlainText().strip()

        generation_mode = self.selected_generation_mode()
        video_option = self.selected_video_option()
        video_model = video_option.model_id
        source_file = ""
        reference_files = []
        if generation_mode == IMAGE_TO_VIDEO_MODE:
            source_file = (
                self.source_file_edit
                .text()
                .strip()
            )
            reference_files = list(self.reference_files)
        try:
            character_prompt, character_images = self.character_inputs(video_option, len(reference_files))
            reference_files.extend(character_images)
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "Character inputs", str(exc))
            return
        settings = self.current_model_settings()
        video_resolution = settings.pop("resolution")
        video_aspect_ratio = settings.pop("aspect_ratio")
        try:
            segment_durations = self.planned_durations()
        except ValueError as exc:
            QMessageBox.warning(self, "Unsupported video length", str(exc))
            return
        total_seconds = sum(segment_durations)
        retain_intermediate_files = self.retain_intermediate_checkbox.isChecked()

        if (
            generation_mode == IMAGE_TO_VIDEO_MODE and not source_file
            and not settings.get("draft_task_id")
            and not reference_files and not has_visual_references(settings)
        ):
            QMessageBox.warning(
                self,
                "Missing starting image",
                "Choose a starting image or provide visual media for a reference-to-video model.",
            )
            return

        if (
            generation_mode == IMAGE_TO_VIDEO_MODE
            and source_file
            and not mediaman.remote(source_file)
            and not Path(source_file).is_file()
        ):
            QMessageBox.warning(
                self,
                "Invalid starting image",
                f"The selected file does not exist:\n{source_file}",
            )
            return

        if source_file and video_option.max_reference_images and not video_option.allows_reference_start:
            QMessageBox.warning(
                self, "Starting image unavailable",
                "Grok reference-to-video accepts reference images only. Clear Starting image.",
            )
            return

        if reference_files:
            if generation_mode != IMAGE_TO_VIDEO_MODE:
                QMessageBox.warning(
                    self,
                    "Reference images unavailable",
                    (
                        "Reference images can only be used in "
                        "image-to-video mode."
                    ),
                )
                return

            if video_option.max_reference_images <= 0:
                QMessageBox.warning(
                    self,
                    "Reference images unavailable",
                    (
                        "The selected video model does not advertise "
                        "flat reference-image support."
                    ),
                )
                return

            if len(reference_files) > video_option.max_reference_images:
                QMessageBox.warning(
                    self,
                    "Too many reference images",
                    (
                        f"The selected model supports up to "
                        f"{video_option.max_reference_images} "
                        "reference image(s), including character images."
                    ),
                )
                return

            missing_reference_files = [
                path
                for path in reference_files
                if not isinstance(path, Character) and not mediaman.remote(path) and not Path(path).is_file()
            ]
            if missing_reference_files:
                QMessageBox.warning(
                    self,
                    "Invalid reference image",
                    (
                        "The selected reference file does not exist:\n"
                        + missing_reference_files[0]
                    ),
                )
                return

        if not prompt and not assemble:
            QMessageBox.warning(
                self,
                "Missing prompt",
                "Enter a video prompt.",
            )
            return

        if not video_model:
            QMessageBox.warning(
                self,
                "Missing video model",
                "Choose a video model first.",
            )
            return

        if settings.get("draft_task_id") and len(segment_durations) != 1:
            QMessageBox.warning(
                self, "Draft upgrade requires one clip",
                "Choose the draft clip length and set Multiplier to 1.",
            )
            return

        requires_end_image = (
            "-transition" in video_model or "-first-last-frame-" in video_model
        )
        if requires_end_image and (
            not settings.get("end_image_url") or len(segment_durations) != 1
        ):
            QMessageBox.warning(
                self, "Start and end frames required",
                "Set an end image in Model Settings and choose an output length "
                "that produces one clip.",
            )
            return

        if reference_files and settings.get("image_references"):
            QMessageBox.warning(
                self, "Two sets of image references",
                "Use either the Reference images picker or Structured image "
                "references in Model Settings.",
            )
            return

        if settings.get("reference_audio_urls") and not (
            reference_files or has_visual_references(settings)
        ):
            QMessageBox.warning(
                self, "Missing visual reference",
                "Reference audio requires at least one reference image or video.",
            )
            return

        if video_model.startswith("wan-2-7") and (
            len(reference_files) + sum(len(settings.get(key, [])) for key in (
                "image_references", "reference_video_urls", "video_references",
            )) > 5
        ):
            QMessageBox.warning(
                self, "Too many references",
                "Wan 2.7 supports up to five reference images and videos combined.",
            )
            return

        for frame in settings.get("keyframes", []):
            if frame["frame_index"] > min(segment_durations) * 24:
                QMessageBox.warning(
                    self, "Keyframe is beyond the clip",
                    "Each keyframe must fit within the shortest planned clip.",
                )
                return

        if not self.save_project():
            return
        # Use the saved copies for both the scene cache and the worker.
        if generation_mode == IMAGE_TO_VIDEO_MODE:
            source_file = self.project.starting_image
            reference_files = self.project.reference_images + character_images
        if "end_image_url" in settings:
            settings["end_image_url"] = self.project.model_settings["end_image_url"]
        manual_plan = None
        try:
            directory = self.local_directory()
            index, output_path = self.project.next_output(directory)
            if manual:
                prompts = [text.strip() for text in self.scene_prompts[:len(segment_durations)]]
                clips = self._manual_clip_paths(segment_durations, reference_files)
                scene_index = None if assemble else self.scene_combo.currentIndex()
                manual_plan = ManualScenePlan(prompts, clips, scene_index, self.project.continue_from_previous)
                if assemble:
                    missing = [str(i + 1) for i, clip in enumerate(clips) if not clip.is_file()]
                    if missing:
                        raise ValueError("Render the missing scenes first: " + ", ".join(missing))
                    prompt = "\n\n".join(prompts)
                elif self.project.uses_continuation and scene_index > 0 and not clips[scene_index - 1].is_file():
                    raise ValueError("Render the previous scene first to supply its final frame.")
                elif clips[scene_index].is_file():
                    self.status_label.setText(f"Scene {scene_index + 1} is already rendered for this prompt.")
                    return
            if not assemble and not self.ensure_api_key():
                return
            if not assemble:
                source_file, reference_files = self.stage_images(source_file, reference_files, settings)
            else:
                reference_files = []
            output_path.parent.mkdir(parents=True, exist_ok=True)
            # Isolate the worker's temporary files even if another project uses the same name.
            parts = Path(tempfile.mkdtemp(prefix=f"{output_path.stem}-parts-", dir=output_path.parent))
        except (OSError, ValueError, RuntimeError) as exc:
            self.clear_images()
            QMessageBox.critical(self, "Preparing video failed", str(exc))
            return
        self.pending_render = {
            "index": index, "output": str(output_path), "prompt": prompt,
            "mode": generation_mode, "model": video_model, "segment_durations": segment_durations,
        }
        if self.character_names:
            self.pending_render["character_names"] = list(self.character_names)
        if manual_plan:
            self.pending_render["scene_files"] = [str(path) for path in manual_plan.clips]
        elif retain_intermediate_files:
            self.pending_render["parts_directory"] = str(parts)

        self.log_display.clear()
        self.progress_bar.setRange(
            0,
            len(segment_durations),
        )
        self.progress_bar.setValue(0)
        self.set_generating(True)

        if manual_plan:
            self.append_log("Assembling saved clips locally." if assemble else f"Rendering scene {scene_index + 1}.")
        else:
            self.append_log(f"Text model: {SEGMENT_MODEL}")
        self.append_log(
            f"Video model: {video_model}"
        )
        self.append_log(
            (
                f"Plan: {total_seconds} seconds across "
                f"{len(segment_durations)} segment(s): "
                + ", ".join(
                    f"{duration}s"
                    for duration in segment_durations
                )
            )
        )
        if self.character_names:
            self.append_log(f"Characters: {self.character_summary.text()}")
        self.append_log(
            "Resolution: " + (video_resolution or "model default")
        )
        self.append_log(
            f"Mode: {generation_mode}"
        )
        if video_aspect_ratio or generation_mode == TEXT_TO_VIDEO_MODE:
            self.append_log(
                "Aspect ratio: "
                + (video_aspect_ratio or "model default")
            )
        else:
            self.append_log(
                "Aspect ratio: derived from source image"
            )
        if settings:
            self.append_log(
                "Additional model settings "
                + VeniceVideoWorker.describe_payload(settings)
            )
        if generation_mode == IMAGE_TO_VIDEO_MODE:
            if source_file or (manual_plan and manual_plan.continue_from_previous):
                self.append_log(
                    "Continuity: each segment uses the preceding final frame"
                )
            if reference_files:
                self.append_log(
                    "Reference images: "
                    + "; ".join(
                        (
                            f"{reference_image_tag(video_model, index)}="
                            f"{Path(path).name}"
                        )
                        for index, path in enumerate(
                            reference_files,
                            start=1,
                        )
                    )
                )
        else:
            self.append_log(
                "Continuity: each segment prompt continues the previous one"
            )
        if manual_plan:
            self.append_log("Manual scene clips are retained for local assembly.")
        else:
            self.append_log(
                "Intermediate files: "
                + (
                    "retained"
                    if retain_intermediate_files
                    else "removed after final MP4 is saved"
                )
            )
        self.append_log(
            "Starting generation..."
        )

        self.thread = QThread(self)

        self.worker = VeniceVideoWorker(
            api_key=self.api_key,
            prompt=prompt,
            source_file=source_file,
            output_file=str(parts / output_path.name),
            video_model=video_model,
            generation_mode=generation_mode,
            total_seconds=total_seconds,
            segment_durations=segment_durations,
            video_resolution=video_resolution,
            video_aspect_ratio=video_aspect_ratio,
            reference_files=reference_files,
            retain_intermediate_files=retain_intermediate_files,
            model_settings=settings,
            character_prompt=character_prompt,
            manual_plan=manual_plan,
        )

        self.worker.moveToThread(
            self.thread
        )

        self.thread.started.connect(
            self.worker.run
        )

        self.worker.progress.connect(
            self.update_progress
        )

        self.worker.segment_ready.connect(
            self.segment_ready
        )

        self.worker.seedance_consent_required.connect(
            self.handle_seedance_consent_required
        )

        self.worker.finished.connect(
            self.generation_finished
        )

        self.worker.failed.connect(
            self.generation_failed
        )

        self.worker.finished.connect(
            self.thread.quit
        )

        self.worker.failed.connect(
            self.thread.quit
        )

        self.thread.finished.connect(
            self.worker.deleteLater
        )

        self.thread.finished.connect(
            self.thread.deleteLater
        )

        self.thread.finished.connect(
            self.clear_worker
        )

        self.thread.start()

    def update_progress(self, value, message):
        """Update GUI progress."""
        self.progress_bar.setValue(value)
        self.status_label.setText(message)
        self.append_log(message)

    def segment_ready(self, path):
        """Log a completed segment."""
        self.append_log(
            f"Saved {Path(path).name}"
        )

    def handle_seedance_consent_required(
        self,
        segment_number,
        policy_text,
        roles_text,
        docs_url,
    ):
        """Show Seedance face-media consent and notify the worker."""
        checkbox = QCheckBox(
            (
                "I confirm these terms, legal likeness rights, "
                "and screening acknowledgement."
            )
        )
        message = QMessageBox(self)
        message.setIcon(QMessageBox.Warning)
        message.setWindowTitle("Seedance consent required")
        message.setText(
            f"Seedance detected face-bearing media in segment {segment_number}."
        )
        details = policy_text
        if roles_text:
            details += f"\n\nDetected media roles: {roles_text}"
        if docs_url:
            details += f"\n\nDocs: {docs_url}"
        message.setInformativeText(details)
        message.setCheckBox(checkbox)
        message.setStandardButtons(
            QMessageBox.Ok | QMessageBox.Cancel
        )
        message.setDefaultButton(QMessageBox.Cancel)

        accepted = (
            message.exec() == QMessageBox.Ok
            and checkbox.isChecked()
        )

        if not accepted:
            self.append_log(
                "Seedance consent was not confirmed."
            )

        if self.worker is not None:
            self.worker.set_seedance_consent_response(
                accepted
            )

    def generation_finished(self, final_path):
        """Publish the validated MP4 without overwriting a competing render."""
        if self.worker.manual_plan and self.worker.manual_plan.scene_index is not None:
            index = self.worker.manual_plan.scene_index
            self.pending_render = None
            try:
                self.worker.destination_dir.rmdir()
            except OSError as exc:
                self.append_log(f"Could not remove temporary files: {exc}")
            self.set_generating(False)
            self.append_log(f"Saved scene {index + 1}: {final_path}")
            if index + 1 < self.scene_combo.count():
                self.scene_combo.setCurrentIndex(index + 1)
                message = f"Scene {index + 1} saved. Review the next prompt before rendering."
            else:
                message = f"Scene {index + 1} saved. Select Assemble Video when all scenes are ready."
            self.save_project()
            self.status_label.setText(message)
            return
        staged = Path(final_path)
        render = self.pending_render
        if mediaman.remote(self.project.output_directory):
            render["segment_prompts"] = list(self.worker.segment_prompts)
            render["output"] = str(staged)
            render["pending_upload"] = self.project.output_directory
            self.project.renders.append(render)
            self.pending_render = None
            self.history_unsaved = True
            self.publish_remote(render)
            return
        output = Path(render["output"])
        try:
            publish_new_file(staged, output)
        except OSError as exc:
            self.generation_failed(f"Could not publish {output}: {exc}\nCompleted video: {staged}")
            return

        render["segment_prompts"] = list(self.worker.segment_prompts)
        self.project.renders.append(render)
        self.pending_render = None
        self.history_unsaved = True
        self.update_output_preview()
        self.progress_bar.setValue(self.progress_bar.maximum())
        self.append_log(f"Final output: {output}")
        try:
            staged.unlink()
            if "parts_directory" not in render:
                staged.parent.rmdir()
        except OSError as exc:
            self.append_log(f"Could not remove temporary files: {exc}")
        self.set_generating(False)
        if not self.save_project():
            self.status_label.setText(f"Saved {output}. Render history needs saving.")
            return
        self.status_label.setText(f"Finished: {output}")
        QMessageBox.information(self, "Generation complete", f"Saved final MP4:\n{output}")

    def retry_upload(self):
        """Retry a saved render without generating another video."""
        pending = [item for item in self.project.renders if "pending_upload" in item]
        if not pending:
            return
        render = pending[-1]
        if len(pending) > 1:
            choices = [item["output"] for item in pending]
            choice, accepted = QInputDialog.getItem(self, "Retry MediaMan Upload", "Completed video",
                                                    choices, len(choices) - 1, False)
            if not accepted:
                return
            render = pending[choices.index(choice)]
        if QMessageBox.question(self, "Retry MediaMan Upload",
                                f"Upload {render['output']} to\n{render['pending_upload']}?") == QMessageBox.Yes:
            self.set_generating(True)
            self.publish_remote(render)

    def publish_remote(self, render):
        """Keep the completed MP4 until MediaMan confirms it and the receipt is saved."""
        staged = Path(render["output"])
        try:
            output = mediaman.upload(self, render["pending_upload"], staged)
        except (RuntimeError, ValueError, OSError) as exc:
            self.set_generating(False)
            self.save_project()
            self.status_label.setText("Upload failed. Use File → Retry MediaMan Upload.")
            self.append_log(f"Upload failed: {exc}\nCompleted video: {staged}")
            QMessageBox.critical(self, "MediaMan upload failed",
                                 f"{exc}\n\nSaved locally: {staged}\nUse File → Retry MediaMan Upload.")
            return
        render["output"] = output
        del render["pending_upload"]
        self.history_unsaved = True
        self.set_generating(False)
        self.progress_bar.setValue(self.progress_bar.maximum())
        self.append_log(f"MediaMan output: {output}")
        if not self.save_project():
            self.status_label.setText(f"Uploaded to MediaMan. Save the project to record {output}.")
            return
        try:
            staged.unlink()
            if "parts_directory" not in render:
                staged.parent.rmdir()
        except OSError as exc:
            self.append_log(f"Could not remove temporary files: {exc}")
        name = mediaman.parse(output)[2]
        self.status_label.setText(f"Uploaded to MediaMan: {name}")
        QMessageBox.information(self, "Generation complete", f"Saved to MediaMan:\n{name}")

    def generation_failed(self, message):
        """Leave the index available and preserve any generated parts for recovery."""
        self.pending_render = None
        if self.worker is not None:
            directory = self.worker.destination_dir
            try:
                directory.rmdir()
            except OSError:
                self.append_log(f"Recovery files: {directory}")
        self.update_output_preview()
        self.status_label.setText(
            "Generation failed."
        )

        self.append_log(
            f"Error: {message}"
        )

        self.set_generating(False)

        QMessageBox.critical(
            self,
            "Generation failed",
            message,
        )

    def clear_worker(self):
        """Clear worker references after thread termination."""
        self.clear_images()
        self.thread = None
        self.worker = None
        self.update_source_controls()

    def update_generate_button(self):
        """Require a visible model choice before allowing a render."""
        ready = not self.generating and self.model_thread is None and self.video_model_combo.currentIndex() >= 0
        manual = self.manual_scenes.isChecked()
        self.generate_button.setEnabled(ready and (not manual or bool(self.scene_input.toPlainText().strip())))
        self.assemble_button.setEnabled(ready and manual and self.scene_combo.count() > 0)

    def set_generating(self, generating):
        """Enable or disable controls."""
        self.generating = generating
        self.load_prompt_action.setDisabled(generating)
        self.save_prompt_action.setDisabled(generating)

        self.update_generate_button()
        self.uncensored_only.setDisabled(generating)
        self.manual_scenes.setDisabled(generating)
        self.scene_combo.setDisabled(generating)
        self.scene_input.setEnabled(not generating and self.scene_combo.currentIndex() >= 0)
        self.load_scene_plan_button.setDisabled(generating)

        for action in self.project_actions:
            action.setDisabled(generating)
        for button in self.project_buttons:
            button.setDisabled(generating)
        self.project_name_edit.setEnabled(not generating and self.project is not None)
        self.choose_characters_button.setDisabled(generating)
        self.character_editor_button.setDisabled(generating)
        self.output_dir_button.setDisabled(generating or self.production is not None)
        self.remote_output_button.setDisabled(generating or self.production is not None)
        self.retry_upload_action.setEnabled(
            not generating and self.project is not None
            and any("pending_upload" in item for item in self.project.renders)
        )
        self.output_dir_edit.setDisabled(generating)
        self.clip_length_combo.setDisabled(generating)
        self.multiplier_spin.setEnabled(not generating and bool(self.clip_length_combo.currentData()))

        self.output_seconds_spin.setDisabled(
            generating
        )

        self.generation_mode_combo.setDisabled(
            generating
        )

        self.model_settings_button.setDisabled(generating)
        self.aspect_ratio_combo.setEnabled(not generating and bool(model_aspect_ratios(self.selected_video_option())))

        self.video_model_combo.setDisabled(
            generating
        )

        self.refresh_models_button.setDisabled(
            generating or self.model_thread is not None
        )

        self.retain_intermediate_checkbox.setDisabled(
            generating
        )

        self.prompt_input.setDisabled(
            generating
        )

        self.load_prompt_button.setDisabled(
            generating
        )

        self.save_prompt_button.setDisabled(
            generating
        )

        self.update_source_controls()

    def append_log(self, message):
        """Append a line to the status log."""
        self.log_display.append(
            str(message)
        )

    def closeEvent(self, event):
        """Prevent closing while generation is active."""
        if (
            self.thread is not None
            and self.thread.isRunning()
        ):
            QMessageBox.warning(
                self,
                "Generation in progress",
                (
                    "Wait for video generation to finish "
                    "before closing the application."
                ),
            )

            event.ignore()
            return

        if (
            self.model_thread is not None
            and self.model_thread.isRunning()
        ):
            QMessageBox.warning(
                self,
                "Model loading in progress",
                (
                    "Wait for model loading to finish "
                    "before closing the application."
                ),
            )

            event.ignore()
            return

        if not self.confirm_project_change():
            event.ignore()
            return
        if self.project_lock is not None:
            self.project_lock.unlock()
        event.accept()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    """Start the GUI application."""
    app = QApplication(sys.argv)

    window = VideoWindow()
    if sys.argv[1:2] == ["--project"]:
        open_startup_project(app, window.open_project)
    elif len(sys.argv) > 1:
        image_id = sys.argv[2] if len(sys.argv) > 2 else None
        if not window.activate_project(Path(sys.argv[1]), image_id=image_id):
            return
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
