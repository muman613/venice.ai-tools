#!/usr/bin/env python3
"""Build an audio-length video from an editable queue of Venice scenes."""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import threading
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, replace
from fractions import Fraction
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from uuid import uuid4

import requests
from PySide6.QtCore import QObject, QProcess, QSettings, QSignalBlocker, Qt, QThread, QTime, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices, QImageReader, QKeySequence
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFontComboBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QStyle,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from modules.music_video import (
    DEFAULT_TITLE_ALIGNMENT,
    OperationCancelled,
    ProjectPaths,
    SubtitleCue,
    TITLE_CAPTION_POSITIONS,
    align_lyrics_to_words,
    burn_subtitles,
    copy_project_asset,
    cues_from_words,
    extract_vocals,
    format_srt,
    normalize_caption_text,
    normalize_video_1080p,
    offset_cues,
    parse_srt,
    prepend_title_card,
    resolve_project_path,
    stored_project_path,
    title_caption_alignment,
    transcribe_words,
    validate_cues,
)
from modules import mediaman
from modules.title_preview import StillTitlePreview
from modules.scene_input_preview import SceneInputPreview
from modules.project_wizard import (
    LYRICS_FILE_FILTER, MODEL_KIND_LABELS, NewProjectWizard, OrganizeProjectDialog, RendererOptions,
    TitleImageOptions, TitleVideoOptions,
    read_lyrics_file,
)
from modules.slideshow_project import DEFAULT_TEXT_MODEL, fetch_text_image_models, text_image_payload
from modules.scene_planning import plan_video_prompts, scene_windows
from modules.qt_window import fit_window_to_available_screen
from modules.suite_storage import project_directory
from modules.qt_menus import RecentProjects, add_about_menu, add_full_screen_menu, add_quit_action
from modules.qt_theme import add_theme_menu, theme_stylesheet
from modules.venice_credentials import (
    CredentialError, VeniceRequestAuth, get_environment_api_key, keyring_enabled,
    has_venice_credentials, require_venice_api_key,
)
from modules.venice_pricing import image_unit_price, model_pricing, usd_amount
from modules.venice_budget import ProjectBudget

from modules.video_project import (
    CHARACTERS_PATH,
    TAIL_DURATIONS,
    Character,
    Scene,
    build_scene_prompt,
    create_project_document,
    is_wan_reference_model,
    load_characters,
    load_project_characters,
    misplaced_project_assets,
    mux_project_audio,
    new_project_paths,
    organize_project_document,
    plan_scene_durations,
    probe_audio_duration,
    probe_video_dimensions,
    probe_video_duration,
    project_slug,
    project_document_root,
    remap_project_assets,
    update_character,
    save_project,
    scene_clip_path,
    scene_duration_matches,
    stitch_mixed_clips,
    supported_scene_durations,
    trim_overlong_video,
    uses_character_elements,
)


def load_video_module():
    """Load the existing generator so this tool shares its API plumbing."""
    path = Path(__file__).with_name("venice-ai-video.py")
    spec = importlib.util.spec_from_file_location("venice_ai_video_base", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module



video = load_video_module()
DEFAULT_PROJECT_MODEL = "seedance-2-5-reference-to-video-basic"
PROJECT_IMAGE_MODEL = DEFAULT_TEXT_MODEL
IMAGE_GENERATE_URL = f"{video.API_BASE_URL}/image/generate"
ACCOUNT_BALANCE_URL = f"{video.API_BASE_URL}/api_keys/rate_limits"
STATUS_HTTP_TIMEOUT = (5, 12)


def model_kind(model):
    """Return the supported project mode for live model metadata."""
    model_id = video.model_identifier(model).lower()
    mode = str(video.model_constraints(model).get("model_type", "")).lower()
    reference_metadata = f"{model_id} {mode}" if mode else video.model_text(model)
    reference_markers = ("reference-to-video", "reference to video", "reference_to_video", "r2v")
    if any(marker in reference_metadata for marker in reference_markers):
        return "reference"
    if video.is_text_to_video_model(model):
        return "text"
    if "-transition" in model_id or "-first-last-frame-" in model_id:
        return ""
    if video.is_image_to_video_model(model):
        return "image"
    return ""


def project_scene_prompt(overall_style, scene, characters, model_id, kind):
    """Build the scene prompt with image tags for reference-to-video models."""
    return build_scene_prompt(
        overall_style, scene, characters, model_id, include_reference_images=kind == "reference"
    )


def project_render_prompt(option, segment, *, image_mode, has_source, reference_count):
    """Build the queued scene prompt, fitting automatic continuity guidance to the model limit."""
    if uses_character_elements(option.model_id):
        # The scene description already names each element. Flat image tags would refer to different inputs.
        reference_count = 0
    full_prompt = video.VeniceVideoWorker.compose_segment_prompt(
        segment, model_id=option.model_id, has_source=has_source, reference_count=reference_count,
    )
    limit = project_prompt_limit(option)
    if limit is None or prompt_character_count(full_prompt) <= limit:
        return full_prompt

    validate_project_video_prompt(option, segment.description, f"Scene {segment.number}")
    if image_mode:
        guidance = (
            "Use the input image as the exact first frame. Preserve identity, composition, lighting and style.",
            "Use input image as the exact first frame.",
        )
    else:
        guidance = ("Preserve visual and character continuity from the preceding scene.",) if segment.number > 1 else ()
    for instruction in guidance:
        prompt = f"{instruction}\n\n{segment.description}"
        if prompt_character_count(prompt) <= limit:
            return prompt
    return segment.description


def reference_limit(option):
    """Return the model's reference limit, including any frame used as an image reference."""
    limit = option.max_reference_images
    if is_wan_reference_model(option.model_id):
        return min(limit or 10, 10)
    return min(limit or 4, 4) if uses_character_elements(option.model_id) else limit


def reference_scene_characters(scenes, characters, option):
    """Validate pending reference scenes and return the image-bearing characters by selection key."""
    available = {character.selection_key: character for character in characters if character.reference_views}
    selected = {}
    missing = []
    limit = reference_limit(option)
    for scene in scenes:
        keys = set(scene.character_names).intersection(available)
        if not keys:
            missing.append(scene.number)
        if scene.use_previous_frame and is_wan_reference_model(option.model_id) and len(keys) >= limit:
            raise ValueError(f"Scene {scene.number}: the previous frame uses one of {limit} reference images. "
                             f"Choose at most {limit - 1} characters with images.")
        if limit and len(keys) > limit:
            raise ValueError(f"Scene {scene.number} exceeds the model's limit of {limit} character images.")
        if uses_character_elements(option.model_id):
            for key in keys:
                if not available[key].image_path:
                    raise ValueError(f"Scene {scene.number}: add a front view for {available[key].display_name}.")
        selected.update((key, available[key]) for key in keys)
    if missing:
        numbers = ", ".join(map(str, missing))
        message = f"Scene {numbers} needs" if len(missing) == 1 else f"Scenes {numbers} need"
        raise ValueError(
            f"{option.label} requires a reference image for each new clip.\n"
            f"{message} a reference image.\n\n"
            "In Scenes & Characters, select a character with an image for each listed scene.\n\n"
            "For continuous shots without character references, choose an Image-to-video model on the "
            "Project tab. Leave Starting image blank to generate the first frame from scene 1."
        )
    return selected


def project_prompt_limit(option):
    """Return the live model's prompt limit, including the known LongCat fallback."""
    limit = option.constraints.get("prompt_character_limit") or option.constraints.get("promptCharacterLimit")
    if isinstance(limit, int) and limit > 0:
        return limit
    if option.model_id.startswith("longcat-"):
        # The LongCat family currently omits the limit from its catalog entries.
        return 2500
    return None


def prompt_character_count(prompt):
    """Count characters as UTF-16 code units, matching Venice's request validation."""
    return len(prompt.encode("utf-16-le")) // 2


def validate_project_video_prompt(option, prompt, label):
    """Report overlong authored project prompts before a video request is charged."""
    limit = project_prompt_limit(option)
    length = prompt_character_count(prompt)
    if limit is not None and length > limit:
        raise ValueError(f"{label}: the combined prompt is {length:,} characters; {option.model_id} allows "
                         f"{limit:,}. Shorten the overall style, scene prompt, or character descriptions.")


def rejected_video_prompt_limit(error):
    """Read a prompt length limit from an explicit Venice queue validation rejection."""
    if error.status_code != 400 or error.url != video.VIDEO_QUEUE_URL:
        return None
    try:
        data = json.loads(error.body)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
        return None
    for issue in data["issues"]:
        if isinstance(issue, dict) and issue.get("path") == ["prompt"] and issue.get("code") == "too_big":
            maximum = issue.get("maximum")
            if isinstance(maximum, int) and maximum > 0:
                return maximum if issue.get("inclusive", True) else maximum - 1
    return None


def starting_image_data_url(path):
    """Read a supported opening image and encode it for Venice."""
    if not path:
        raise ValueError("Choose a starting image for Image-to-video.")
    path = Path(path).expanduser()
    if not QImageReader(str(path)).canRead():
        raise ValueError(f"Could not read the starting image:\n{path}")
    return video.VeniceVideoWorker.image_to_data_url(path)


def opening_image_request(paths, slug, scene, characters, overall_style, aspect_ratio):
    """Build a first-scene still request and its project cache path."""
    character_details = "\n".join(
        f"{character.name}: {character.description}"
        for character in characters
        if character.selection_key in scene.character_names and character.description
    )
    prompt = "\n\n".join(part for part in (
        "Create a single still showing the opening moment before this scene's action. "
        "Use the opening composition and character appearances. Omit captions, text, and logos.",
        scene.prompt.strip(),
        overall_style.strip(),
        character_details,
    ) if part)
    return project_image_request(paths, f"{slug}-generated-starting-image", prompt, aspect_ratio)


def _title_image_aspect_ratio(ratio, supported):
    desired = f"{ratio.numerator}:{ratio.denominator}"
    if not supported or desired in supported:
        return desired
    choices = []
    for value in supported:
        try:
            width, height = value.split(":")
            candidate = Fraction(width) / Fraction(height)
            if candidate > 0:
                choices.append((abs(math.log(float(candidate / ratio))), value))
        except (ValueError, ZeroDivisionError):
            continue
    return min(choices)[1] if choices else supported[0]


def project_image_request(paths, prefix, prompt, aspect_ratio, *, image_model=None):
    """Build a model-aware text-to-image request and its project cache path."""
    try:
        ratio = Fraction((aspect_ratio or "16:9").replace(":", "/"))
    except (ValueError, ZeroDivisionError):
        ratio = Fraction(16, 9)
    ratio = min(Fraction(4), max(Fraction(1, 4), ratio))
    if image_model is None or image_model.model_id == PROJECT_IMAGE_MODEL:
        # Keep the original SD3.5 request and cache key for existing project assets.
        payload = {
            "model": PROJECT_IMAGE_MODEL,
            "prompt": prompt[:1500].rstrip(),
            "width": round(16 * min(1, ratio)) * 64,
            "height": round(16 / max(1, ratio)) * 64,
            "format": "png",
            "variants": 1,
            "return_binary": False,
            "hide_watermark": True,
        }
    else:
        constraints = image_model.constraints
        pricing = image_model.pricing
        ratios = constraints.get("aspectRatios") or constraints.get("aspect_ratios") or ()
        resolutions = constraints.get("resolutions") or pricing.get("resolutions") or pricing.get("quality") or ()
        limit = constraints.get("promptCharacterLimit") or constraints.get("prompt_character_limit")
        if limit and len(prompt) > limit:
            raise ValueError(f"Title image prompt exceeds the model's {limit:,}-character limit.")
        settings = {
            "aspect_ratio": _title_image_aspect_ratio(ratio, ratios),
            "image_sizing": "auto" if ratios or resolutions else "pixels",
            "image_resolution": constraints.get("defaultResolution") or next(iter(resolutions), "1K"),
        }
        payload = text_image_payload(settings, prompt, image_model)
        if constraints.get("defaultQuality"):
            payload["quality"] = constraints["defaultQuality"]
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    return paths.images / f"{prefix}-{digest}.png", payload


def usable_project_image(path):
    """Check that the generated PNG is readable and can be reused."""
    return path.is_file() and not QImageReader(str(path), b"png").read().isNull()


def cached_opening_image(path):
    """Read a generated opening image if it can still be reused."""
    if usable_project_image(path):
        try:
            return starting_image_data_url(path)
        except (OSError, ValueError):
            pass
    return None


def title_video_path(paths, slug, request):
    """Locate a title clip by the exact model, framing, duration, and prompt."""
    digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    return paths.scenes / "titles" / f"{slug}-title-{digest}.mp4"


def usable_title_video(path, duration):
    """Check that a cached title clip is playable at the requested length."""
    try:
        return path.is_file() and scene_duration_matches(probe_video_duration(path), duration)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return False


class TitleAsset:
    """A title file and, for generated titles, the request that produces it."""

    def __init__(self, path, duration, request=None, *, video=False):
        self.path = path
        self.duration = duration
        self.request = request
        self.video = video

    def is_ready(self):
        """Check for a reusable title file."""
        if self.video:
            return usable_title_video(self.path, self.duration)
        if self.request:
            return usable_project_image(self.path)
        return self.path.is_file()


def project_title_asset(paths, slug, image, duration, still_request=None, video_request=None):
    """Resolve a user image or generated title to its project file."""
    if video_request:
        return TitleAsset(title_video_path(paths, slug, video_request), duration, video_request, video=True)
    if still_request:
        path, request = still_request
        return TitleAsset(path, duration, request)
    return TitleAsset(Path(image), duration) if image else None


def audacity_command():
    """Find Audacity on PATH or in standard desktop installation directories."""
    executable = shutil.which("audacity")
    if executable:
        return [executable]
    if sys.platform == "darwin":
        for applications in (Path("/Applications"), Path.home() / "Applications"):
            bundle = applications / "Audacity.app"
            if bundle.is_dir():
                return ["/usr/bin/open", "-a", str(bundle)]
    elif sys.platform == "win32":
        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            if directory := os.environ.get(variable):
                executable = Path(directory) / "Audacity" / "Audacity.exe"
                if executable.is_file():
                    return [str(executable)]
    return []


class ImageSceneClips:
    """Locate chained scene clips by their render inputs and predecessor."""

    def __init__(self, paths, slug, source_data_url, model_id, resolution, aspect_ratio):
        self.directory = paths.scenes / "image-to-video"
        self.slug = slug
        self.source_digest = hashlib.sha256(source_data_url.encode("ascii")).hexdigest()
        self.framing = (model_id, resolution, aspect_ratio)

    def path_for(self, scene, prompt, previous_clip):
        """Return a cache path tied to the actual predecessor used for this clip."""
        source = self.source_digest
        if previous_clip is not None:
            stat = previous_clip.stat()
            source = (previous_clip.name, stat.st_size, stat.st_mtime_ns)
        inputs = json.dumps((self.framing, scene.duration_seconds, prompt, source)).encode("utf-8")
        digest = hashlib.sha256(inputs).hexdigest()[:24]
        return self.directory / f"{self.slug}-scene-{scene.number}-{digest}.mp4"


def independent_scene_cache_key(model_id, resolution, aspect_ratio, render_settings, plan_id):
    """Keep legacy clip paths until a new plan gives independent shots their own cache."""
    framing = (model_id, resolution, aspect_ratio)
    if plan_id:
        return (*framing, plan_id)
    return framing if render_settings else None


class SceneRenderer(NamedTuple):
    """A resolved scene model, its saved framing and the independent clip cache key."""

    model_id: str
    kind: str
    resolution: str | None
    aspect_ratio: str | None
    cache_framing: tuple | None
    option: object = None
    durations: tuple = ()

    @property
    def supports_reference_frame(self):
        """Allow the previous frame as a visual reference or as a separate starting image."""
        if self.kind != "reference" or "grok" in self.model_id.lower():
            return False
        constraints = self.option.constraints if self.option else {}
        return is_wan_reference_model(self.model_id) or uses_character_elements(self.model_id) or any(
            constraints.get(key) is True for key in ("supportsStartImage", "supportsStartFrame", "start_image")
        )

    def chained(self, scene):
        """Return whether this shot depends on an opening image or the preceding final frame."""
        return self.kind == "image" or (self.kind == "reference" and scene.use_previous_frame and scene.number > 1)

    def frame_reference(self, scene):
        """Return whether the preceding frame occupies a Wan reference slot."""
        return self.chained(scene) and is_wan_reference_model(self.model_id)

    def uses_start_frame(self, scene):
        """Return whether the frame belongs in image_url as a fixed opening input."""
        return self.chained(scene) and not self.frame_reference(scene)

    def clip_path(self, paths, slug, scene, prompt, previous, source, characters=()):
        """Return the expected clip, or None until the required input becomes available."""
        if not self.chained(scene):
            return scene_clip_path(paths, slug, scene.number, self.cache_framing)
        if not previous and (scene.number != 1 or not source):
            return None
        if self.kind == "reference":
            # A changed portrait must invalidate the continuation, even when its description is unchanged.
            selected = {character.selection_key: character for character in characters}
            identities = [selected[key].reference_identity() for key in scene.character_names if key in selected]
            prompt = json.dumps(("reference-continuation", prompt, identities))
        clips = ImageSceneClips(paths, slug, "" if previous else source,
                                self.model_id, self.resolution, self.aspect_ratio)
        return clips.path_for(scene, prompt, previous)


def scene_prompts(scenes, characters, style, renderers):
    """Build prompts with the correct model and reference tags for each scene."""
    return {scene.number: project_scene_prompt(
        style, scene, characters, renderers[scene.number].model_id, renderers[scene.number].kind
    ) for scene in scenes}


def inventory_scene_clips(paths, slug, scenes, renderers, prompts, source=None, *, trim=None, characters=()):
    """Validate reusable clips, following each image scene's immediate predecessor."""
    reusable, missing, invalid = {}, [], []
    for scene in scenes:
        renderer = renderers[scene.number]
        previous = reusable.get(scene.number - 1)
        try:
            path = renderer.clip_path(paths, slug, scene, prompts[scene.number], previous, source, characters)
        except (OSError, ValueError):
            missing.append(scene)
            continue
        if not path or not path.is_file():
            missing.append(scene)
            continue
        try:
            duration = probe_video_duration(path)
            if not scene_duration_matches(duration, scene.duration_seconds):
                if duration < scene.duration_seconds:
                    raise ValueError(f"duration is {duration:.2f}s; expected {scene.duration_seconds}s")
                if trim:
                    duration = trim(scene, path, duration)
                else:
                    # A local trim will change the input for the next scene.
                    missing.append(scene)
                    continue
                if not scene_duration_matches(duration, scene.duration_seconds):
                    raise ValueError(f"duration is {duration:.2f}s; expected {scene.duration_seconds}s")
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            invalid.append((scene, path, exc))
        else:
            reusable[scene.number] = path
    return reusable, missing, invalid


def validate_scene_inputs(scenes, characters, renderers, prompts, *, require_prompt=True):
    """Validate only pending scenes and return the references needed for generation."""
    references = {}
    groups = {}
    for scene in scenes:
        renderer = renderers[scene.number]
        if not renderer.option:
            raise ValueError(f"Scene {scene.number}: refresh models and select an available video model.")
        if scene.use_previous_frame and (scene.number == 1 or not renderer.supports_reference_frame):
            raise ValueError(f"Scene {scene.number}: choose a compatible reference model or clear Use previous frame.")
        validate_video_framing(renderer.option, renderer.resolution, renderer.aspect_ratio)
        if scene.duration_seconds not in renderer.durations:
            raise ValueError(f"Scene {scene.number}: adjust the model or segment limit for "
                             f"{scene.duration_seconds}-second scenes.")
        if require_prompt and not scene.prompt.strip():
            raise ValueError(f"Enter a prompt for scene {scene.number}.")
        validate_project_video_prompt(renderer.option, prompts[scene.number], f"Scene {scene.number}")
        if renderer.kind == "reference":
            groups.setdefault(renderer.model_id, []).append(scene)
    for group in groups.values():
        references.update(reference_scene_characters(group, characters, renderers[group[0].number].option))
    return references


def render_quote_requests(paths, slug, scenes, characters, style, renderers, starting_image, title):
    """Price only missing scenes and title assets, using each scene's own model."""
    video_quotes, images = [], []
    prompts = scene_prompts(scenes, characters, style, renderers)
    source = None
    first = renderers[scenes[0].number]
    if first.kind == "image":
        if starting_image:
            source = starting_image_data_url(starting_image)
        else:
            path, payload = opening_image_request(paths, slug, scenes[0], characters, style, first.aspect_ratio)
            source = cached_opening_image(path)
            if not source:
                images.append(("opening image", payload))
    reusable, _, _ = inventory_scene_clips(paths, slug, scenes, renderers, prompts, source, characters=characters)
    pending = [scene for scene in scenes if scene.number not in reusable]
    validate_scene_inputs(pending, characters, renderers, prompts, require_prompt=False)
    for scene in pending:
        renderer = renderers[scene.number]
        quote = {"model": renderer.model_id, "duration": f"{scene.duration_seconds}s"}
        if renderer.resolution:
            quote["resolution"] = renderer.resolution
        if renderer.aspect_ratio:
            quote["aspect_ratio"] = renderer.aspect_ratio
        if renderer.aspect_ratio == "auto" and source and scene.number == 1:
            quote["image_url"] = source
        video_quotes.append(quote)
    if title and title.request and not title.is_ready():
        if title.video:
            video_quotes.append({key: value for key, value in title.request.items() if key != "prompt"})
        else:
            images.append(("title image", title.request))
    return video_quotes, images, reusable


def validate_video_framing(option, resolution, aspect_ratio):
    """Reject saved framing values outside the live video model's capabilities."""
    if resolution is not None and option.resolutions and resolution not in option.resolutions:
        raise ValueError("Select a resolution supported by the current video model.")
    if aspect_ratio is not None and option.aspect_ratios and aspect_ratio not in option.aspect_ratios:
        raise ValueError("Select an aspect ratio supported by the current video model.")


class ProjectModelsWorker(QObject):
    """Discover Venice models that can render the supported scene workflows."""

    finished = Signal(object, str)
    failed = Signal(str)
    image_models_ready = Signal(object)
    image_models_failed = Signal(str)

    def __init__(self, api_key):
        super().__init__()
        self.api_key = api_key

    def run(self):
        """Fetch the image and video catalogs without making generation requests."""
        try:
            self.image_models_ready.emit(fetch_text_image_models(self.api_key, timeout=STATUS_HTTP_TIMEOUT))
        except CredentialError as exc:
            self.image_models_failed.emit(str(exc))
            self.failed.emit(str(exc))
            return
        except Exception as exc:
            self.image_models_failed.emit(f"{type(exc).__name__}: {exc}")
        try:
            response = requests.get(
                video.MODELS_URL,
                headers={"Authorization": f"Bearer {require_venice_api_key(self.api_key)}", "Accept": "application/json"},
                params={"type": "video"},
                timeout=video.HTTP_TIMEOUT,
            )
            if not response.ok:
                raise video.VeniceAPIError(
                    response.status_code,
                    video.MODELS_URL,
                    video.VeniceVideoWorker.response_diagnostic(response),
                )
            options = []
            for model in video.normalize_model_list(response.json()):
                kind = model_kind(model)
                option = video.model_option(model)
                if kind and supported_scene_durations(option):
                    options.append((option, kind))
            options.sort(
                key=lambda item: (
                    item[1] != "reference",
                    item[0].model_id != DEFAULT_PROJECT_MODEL,
                    item[0].label.lower(),
                )
            )
            if not options:
                raise RuntimeError("No compatible project video models were found.")
            self.finished.emit(options, f"Loaded {len(options)} project video models.")
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class ProjectBalanceWorker(QObject):
    """Fetch the balance buckets reported for the current Venice key."""

    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, api_key, *, unlock=True):
        super().__init__()
        self.api_key = api_key
        self.unlock = unlock

    def run(self):
        """Read and validate the account's reported USD, DIEM, and bundled credits."""
        try:
            key = require_venice_api_key(self.api_key, unlock=self.unlock)
            response = requests.get(ACCOUNT_BALANCE_URL, headers={"Authorization": f"Bearer {key}"},
                                    timeout=STATUS_HTTP_TIMEOUT)
            response.raise_for_status()
            reported = response.json()["data"]["balances"]
            balances = {}
            for name in ("USD", "DIEM", "BUNDLED_CREDITS"):
                value = reported.get(name)
                if value is not None and not isinstance(value, bool):
                    amount = usd_amount(value)
                    if amount is not None and math.isfinite(amount):
                        balances[name] = amount
            if not balances:
                raise ValueError("Venice did not report an account balance.")
            self.finished.emit(balances)
        except Exception as exc:
            self.failed.emit(str(exc))


class ProjectCostWorker(QObject):
    """Inventory cached media and price the remaining render requests."""

    finished = Signal(float, int, object, object)
    failed = Signal(str)

    def __init__(self, api_key, plan, *, unlock=True):
        super().__init__()
        self.api_key = api_key
        self.plan = plan
        self.unlock = unlock

    def run(self):
        """Fetch and sum prices for uncached scenes, titles, and opening images."""
        session = requests.Session()
        session.auth = VeniceRequestAuth(self.api_key, unlock=self.unlock)
        session.headers.update(
            {
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
        )
        try:
            quotes, images, reusable = self.plan()
            total = 0.0
            grouped = Counter(tuple(sorted(payload.items())) for payload in quotes)
            for fields, count in grouped.items():
                response = session.post(video.VIDEO_QUOTE_URL, json=dict(fields), timeout=STATUS_HTTP_TIMEOUT)
                if not response.ok:
                    raise video.VeniceAPIError(
                        response.status_code,
                        video.VIDEO_QUOTE_URL,
                        video.VeniceVideoWorker.response_diagnostic(response),
                    )
                try:
                    data = response.json()
                except ValueError as exc:
                    raise RuntimeError("Venice returned a non-JSON quote response.") from exc
                quote = video.VeniceVideoWorker.find_first_value(
                    data,
                    {"quote", "cost", "price", "amount"},
                )
                amount = usd_amount(quote)
                if amount is None or not math.isfinite(amount) or amount < 0:
                    raise RuntimeError("The quote response did not include a valid price.")
                total += amount * count
            image_cost, unpriced = self.estimate_images(session, images)
            self.finished.emit(total + image_cost, len(quotes) + len(images), unpriced, reusable)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            session.close()

    def estimate_images(self, session, images):
        """Use live model pricing and report image requests without a known price."""
        if not images:
            return 0.0, []
        try:
            response = session.get(video.MODELS_URL, params={"type": "image"}, timeout=STATUS_HTTP_TIMEOUT)
            response.raise_for_status()
            prices = {video.model_identifier(model): model_pricing(model)
                      for model in video.normalize_model_list(response.json())}
        except (requests.RequestException, ValueError, TypeError):
            return 0.0, [label for label, _ in images]
        total, unpriced = 0.0, []
        for label, payload in images:
            amount, _ = image_unit_price(prices.get(payload["model"]), payload)
            if amount is None or not math.isfinite(amount) or amount < 0:
                unpriced.append(label)
            else:
                total += amount * payload.get("variants", 1)
        return total, unpriced


class ProjectMediaWorker(video.VeniceVideoWorker):
    """Generate and cache standalone assets used by a video project."""

    billing_state = Signal(bool)
    cancelled = Signal(str)

    def generate_project_image(self, path, payload, label, progress):
        """Generate one PNG and publish it to the project image cache."""
        self.check_cancelled()
        self.progress.emit(progress, f"Generating {label} with {payload['model']}...")
        self.billing_state.emit(True)
        try:
            response = self.post_json(IMAGE_GENERATE_URL, payload)
        finally:
            self.billing_state.emit(False)
        self.check_cancelled()
        images = response.get("images") if isinstance(response, dict) else None
        if not isinstance(images, list) or not images or not isinstance(images[0], str):
            raise RuntimeError(f"Venice did not return the {label}.")
        try:
            image = base64.b64decode(images[0].split(",", 1)[-1], validate=True)
        except ValueError as exc:
            raise RuntimeError(f"Venice returned invalid data for the {label}.") from exc

        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as directory:
            temporary_image = Path(directory) / path.name
            temporary_image.write_bytes(image)
            if not usable_project_image(temporary_image):
                raise RuntimeError(f"Venice returned an unreadable {label}.")
            temporary_image.replace(path)
        self.progress.emit(progress, f"Saved {label}: {path}")

    def render_title_asset(self, asset, progress=0):
        """Use an existing title file or generate the corresponding cached asset."""
        if asset.is_ready():
            self.progress.emit(progress, f"Using title asset: {asset.path.name}")
        elif asset.video:
            self.generate_title_video(asset, progress)
        elif asset.request:
            self.generate_project_image(asset.path, asset.request, "title image", progress)
        else:
            raise FileNotFoundError(f"The title image does not exist:\n{asset.path}")
        return asset.path

    def generate_title_video(self, asset, progress):
        """Generate a text-to-video title and install the validated clip."""
        self.check_cancelled()
        asset.path.parent.mkdir(parents=True, exist_ok=True)
        request = asset.request
        segment = video.Segment(0, int(asset.duration), request["prompt"])
        self.progress.emit(progress, f"Generating the title video with {request['model']}...")
        with TemporaryDirectory(dir=asset.path.parent) as directory:
            temporary = Path(directory) / "title-video.mp4"
            self.billing_state.emit(True)
            try:
                self.queue_video_segment(segment, temporary, request.copy())
            finally:
                self.billing_state.emit(False)
            self.check_cancelled()
            if not usable_title_video(temporary, asset.duration):
                raise RuntimeError(f"The title renderer did not return a playable {asset.duration:g}-second clip.")
            temporary.replace(asset.path)


class ProjectTitleWorker(ProjectMediaWorker):
    """Prepare a missing title without rendering the rest of the project."""

    def __init__(self, api_key, asset, *, budget=None):
        request = asset.request
        seconds = int(asset.duration)
        super().__init__(
            api_key=api_key, prompt=request["prompt"], source_file=None, output_file=str(asset.path),
            video_model=request["model"], generation_mode=video.TEXT_TO_VIDEO_MODE,
            total_seconds=seconds, segment_durations=[seconds], video_resolution=request.get("resolution"),
            video_aspect_ratio=request.get("aspect_ratio"), reference_files=[], retain_intermediate_files=True,
            budget=budget,
        )
        self.asset = asset

    @Slot()
    def run(self):
        """Prepare just the enabled title and deliver its filename to the editor."""
        try:
            self.finished.emit(str(self.render_title_asset(self.asset)))
        except video.GenerationCancelled as exc:
            self.cancelled.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            self.session.close()


class ProjectGenerationWorker(ProjectMediaWorker):
    """Generate user-authored scenes, stitch them, and install final audio."""

    scene_ready = Signal(int, str, bool, float)
    project_saved = Signal(str)
    title_ready = Signal(str)

    @staticmethod
    def format_generation_cost(total):
        """Display the scene generation quote in USD."""
        return f"Estimated scene generation cost: ${total:.4f} USD"

    def __init__(
        self,
        api_key,
        scenes,
        characters,
        overall_style,
        project_paths,
        project_name,
        audio_path,
        remove_generated_audio,
        video_option,
        model_kind_value,
        resolution,
        aspect_ratio,
        title_image="",
        title_duration=5,
        srt_path="",
        burn_srt=False,
        subtitle_font="DejaVu Sans",
        subtitle_size=22,
        starting_image="",
        project_file=None,
        project_data=None,
        title_caption="",
        title_video_request=None,
        title_still_request=None,
        title_alignment=DEFAULT_TITLE_ALIGNMENT,
        scene_renderers=None,
    ):
        self.scenes = scenes
        self.characters = characters
        self.overall_style = overall_style
        self.project_name = project_name
        self.project_paths = project_paths
        self.audio_path = audio_path
        self.remove_generated_audio = remove_generated_audio
        self.video_option = video_option
        self.model_kind_value = model_kind_value
        self.project_file = project_file
        self.project_data = project_data
        cache_settings = project_data or {}
        self.framing = independent_scene_cache_key(
            video_option.model_id, resolution, aspect_ratio,
            cache_settings.get("render_settings"), cache_settings.get("scene_plan_id"),
        )
        self.default_renderer = SceneRenderer(video_option.model_id, model_kind_value, resolution, aspect_ratio,
                                              self.framing, video_option, supported_scene_durations(video_option))
        self.scene_renderers = scene_renderers or {scene.number: self.default_renderer for scene in scenes}
        self.framing = self.scene_renderers[scenes[0].number].cache_framing if scenes else self.framing
        self.title_duration = float(title_duration)
        self.title_asset = project_title_asset(
            project_paths, project_name, title_image, self.title_duration, title_still_request, title_video_request,
        )
        self.title_caption = normalize_caption_text(title_caption) if self.title_asset else ""
        self.title_alignment = title_caption_alignment(title_alignment)
        self.srt_path = srt_path
        self.burn_srt = bool(burn_srt)
        self.subtitle_font = subtitle_font
        self.subtitle_size = int(subtitle_size)
        final_path = project_paths.output / f"{project_name}.mp4"
        super().__init__(
            api_key=api_key,
            prompt=overall_style,
            source_file=starting_image if scenes and self.scene_renderers[scenes[0].number].kind == "image" else "",
            output_file=str(final_path),
            video_model=video_option.model_id,
            generation_mode=video.IMAGE_TO_VIDEO_MODE if model_kind_value == "image" else video.TEXT_TO_VIDEO_MODE,
            total_seconds=sum(scene.duration_seconds for scene in scenes),
            segment_durations=[scene.duration_seconds for scene in scenes],
            video_resolution=resolution,
            video_aspect_ratio=aspect_ratio,
            reference_files=[],
            retain_intermediate_files=True,
            budget=ProjectBudget(project_paths.root, "Video Project Builder"),
        )

    def generate_starting_image(self, path, payload):
        """Generate and persist the opening image for a new Image-to-video chain."""
        self.generate_project_image(path, payload, "starting image", 0)
        self.source_file = path
        return starting_image_data_url(path)

    def title_card_media(self):
        """Supply the selected title asset, generating it when necessary."""
        if self.title_asset:
            return self.render_title_asset(self.title_asset, len(self.scenes))
        return ""

    def video_prompt_for_segment(self, segment):
        """Fit automatic continuity guidance to the model's remaining prompt budget."""
        return project_render_prompt(
            self.video_option, segment, image_mode=self.is_image_to_video,
            has_source=bool(self.is_image_to_video and (self.source_file or segment.number > 1)),
            reference_count=len(self.reference_files),
        )

    def queue_video_segment(self, segment, output_path, payload):
        """Retry an explicitly rejected scene prompt with the server's actual limit."""
        try:
            return super().queue_video_segment(segment, output_path, payload)
        except video.VeniceAPIError as exc:
            limit = rejected_video_prompt_limit(exc)
            if (not limit or segment.number < 1 or payload.get("model") != self.video_option.model_id
                    or prompt_character_count(payload.get("prompt", "")) <= limit):
                raise
            self.video_option = replace(self.video_option, constraints={
                **self.video_option.constraints, "prompt_character_limit": limit,
            })
            prompt = self.video_prompt_for_segment(segment)
            self.progress.emit(segment.number - 1, f"Scene {segment.number}: Venice rejected the prompt length; "
                               f"retrying with its {limit:,}-character limit.")
            return super().queue_video_segment(segment, output_path, {**payload, "prompt": prompt})

    def validate_pending_scenes(self, scenes, prompts, workspace=None):
        """Validate pending scenes and prepare their character reference paths before billing."""
        references = validate_scene_inputs(scenes, self.characters, self.scene_renderers, prompts)
        self.element_views = {}
        sheets = {}
        for scene in scenes:
            renderer = self.scene_renderers[scene.number]
            if renderer.kind != "reference":
                continue
            for key in scene.character_names:
                if key not in references:
                    continue
                character = references[key]
                if uses_character_elements(renderer.model_id):
                    if key not in self.element_views:
                        self.element_views[key] = character.staged_reference_views(workspace)
                elif key not in sheets:
                    sheets[key] = character.reference_image(workspace)
        return sheets

    def _reference_inputs(self, scene, sheets, frame=None):
        self.reference_files = []
        self.model_settings.pop("elements", None)
        if self.model_kind_value != "reference":
            return []
        if uses_character_elements(self.video_model):
            elements = []
            for key in scene.character_names:
                if key not in self.element_views:
                    continue
                views = [self.image_to_data_url(path) for _, path in self.element_views[key]]
                element = {"frontal_image_url": views[0]}
                if len(views) > 1:
                    element["reference_image_urls"] = views[1:]
                elements.append(element)
            self.model_settings["elements"] = elements
            return []
        self.reference_files = [sheets[key] for key in scene.character_names if key in sheets]
        if frame:
            self.reference_files.insert(0, frame)
        return [self.image_to_data_url(path) for path in self.reference_files]

    def _select_renderer(self, scene):
        renderer = self.scene_renderers[scene.number]
        self.video_option = renderer.option
        self.video_model = renderer.model_id
        self.model_kind_value = renderer.kind
        self.generation_mode = video.IMAGE_TO_VIDEO_MODE if renderer.uses_start_frame(scene) else video.TEXT_TO_VIDEO_MODE
        self.video_resolution = renderer.resolution
        self.video_aspect_ratio = renderer.aspect_ratio

    def _quote_scenes(self, pending):
        # The API prices different models and framing separately, even for equal durations.
        groups = {}
        for scene in pending:
            renderer = self.scene_renderers[scene.number]
            key = (renderer.model_id, renderer.resolution, renderer.aspect_ratio)
            groups.setdefault(key, []).append(scene)
        for group in groups.values():
            self._select_renderer(group[0])
            self.estimate_generation_cost([scene.duration_seconds for scene in group])

    def trim_scene_clip(self, scene, path, duration):
        """Fit excess provider footage to the planned scene without requesting another clip."""
        self.progress.emit(scene.number - 1, f"Scene {scene.number}: trimming {duration:.2f}s to {scene.duration_seconds}s locally...")
        return trim_overlong_video(path, scene.duration_seconds, self.cancel_event)

    @Slot()
    def run(self):
        """Reuse or generate the scene queue, then render the final project video."""
        workspace = None
        try:
            if not self.scenes:
                raise ValueError("Add at least one scene to the queue.")
            for scene in self.scenes:
                if scene.number not in self.scene_renderers:
                    if scene.renderer:
                        raise ValueError(f"Scene {scene.number} needs a resolved video model.")
                    self.scene_renderers[scene.number] = self.default_renderer
            self.project_paths.create()
            workspace = TemporaryDirectory(prefix="render-", dir=self.project_paths.temporary)
            temp_dir = Path(workspace.name)
            self.verify_dependencies()
            prompts = scene_prompts(self.scenes, self.characters, self.overall_style, self.scene_renderers)
            first = self.scene_renderers[self.scenes[0].number]
            opening = None
            opening_request = None
            if first.kind == "image":
                if self.source_file:
                    opening = starting_image_data_url(self.source_file)
                else:
                    path, payload = opening_image_request(
                        self.project_paths, self.project_name, self.scenes[0], self.characters,
                        self.overall_style, first.aspect_ratio,
                    )
                    opening = cached_opening_image(path)
                    if opening:
                        self.source_file = path
                        self.progress.emit(0, f"Reusing starting image: {path.name}")
                    else:
                        opening_request = (path, payload)
            self.progress.emit(0, "Checking existing scene clips...")
            segment_files, _, invalid = inventory_scene_clips(
                self.project_paths, self.project_name, self.scenes, self.scene_renderers, prompts, opening,
                trim=self.trim_scene_clip, characters=self.characters,
            )
            for scene, path, exc in invalid:
                self.progress.emit(len(segment_files), f"Scene {scene.number}: regenerating {path.name} ({exc}).")
            for number, path in segment_files.items():
                self.scene_ready.emit(number, str(path), True, probe_video_duration(path))
            scenes_to_generate = [scene for scene in self.scenes if scene.number not in segment_files]
            self.check_cancelled()
            character_references = self.validate_pending_scenes(scenes_to_generate, prompts, temp_dir)
            if self.project_file is not None:
                save_project(self.project_file, self.project_data)
                self.project_saved.emit(str(self.project_file))
            if opening_request:
                opening = self.generate_starting_image(*opening_request)
            self.check_cancelled()
            if scenes_to_generate:
                self._quote_scenes(scenes_to_generate)
            else:
                self.progress.emit(0, "All scene clips are reusable.")

            for scene in scenes_to_generate:
                self.check_cancelled()
                self.progress.emit(scene.number - 1, f"Preparing scene {scene.number} of {len(self.scenes)}...")
                renderer = self.scene_renderers[scene.number]
                self._select_renderer(scene)
                previous = segment_files.get(scene.number - 1)
                output_path = renderer.clip_path(self.project_paths, self.project_name, scene,
                                                 prompts[scene.number], previous, opening, self.characters)
                if output_path is None:
                    raise RuntimeError(f"Scene {scene.number} is missing its starting frame.")
                output_path.parent.mkdir(parents=True, exist_ok=True)
                download_path = temp_dir / f"scene-{scene.number}.mp4"
                source_data_url = opening if self.is_image_to_video else None
                reference_frame = None
                if renderer.chained(scene) and previous:
                    self.progress.emit(scene.number - 1, "Extracting the preceding scene's final frame...")
                    continuation_frame = temp_dir / "continuation.jpg"
                    self.extract_final_frame(previous, continuation_frame, exact=True)
                    if renderer.frame_reference(scene):
                        reference_frame = continuation_frame
                    else:
                        source_data_url = self.image_to_data_url(continuation_frame)
                    self.check_cancelled()
                reference_urls = self._reference_inputs(scene, character_references, reference_frame)
                segment = video.Segment(
                    number=scene.number,
                    duration_seconds=scene.duration_seconds,
                    description=prompts[scene.number],
                )
                self.billing_state.emit(True)
                try:
                    self.generate_video_segment(
                        segment=segment,
                        output_path=download_path,
                        source_data_url=source_data_url,
                        reference_data_urls=reference_urls,
                    )
                finally:
                    self.billing_state.emit(False)
                self.validate_media_file(download_path, f"scene {scene.number}")
                duration = probe_video_duration(download_path)
                # Publish the paid download before processing so a failed or cancelled
                # local trim can be retried on the next render without purchasing it again.
                download_path.replace(output_path)
                if duration > scene.duration_seconds and not scene_duration_matches(duration, scene.duration_seconds):
                    duration = self.trim_scene_clip(scene, output_path, duration)
                if not scene_duration_matches(duration, scene.duration_seconds):
                    raise RuntimeError(
                        f"Generated scene {scene.number} is {duration:.2f}s; expected "
                        f"{scene.duration_seconds}s (±1.00s):\n{output_path}"
                    )
                segment_files[scene.number] = output_path
                self.scene_ready.emit(scene.number, str(output_path), False, duration)
                self.progress.emit(scene.number, f"Saved {output_path.name} ({duration:.2f}s)")

            stitched = temp_dir / "stitched-scenes.mp4"
            self.progress.emit(len(self.scenes), "Stitching generated scenes...")
            ordered_segment_files = [segment_files[scene.number] for scene in self.scenes]
            if len({(renderer.model_id, renderer.resolution, renderer.aspect_ratio)
                    for renderer in self.scene_renderers.values()}) > 1:
                stitch_mixed_clips(ordered_segment_files, stitched, self.cancel_event,
                                   preserve_audio=not self.remove_generated_audio)
            else:
                self.stitch_segments(ordered_segment_files, stitched, self.cancel_event)
            self.check_cancelled()
            visual_input = stitched
            audio_delay = 0
            title_media = self.title_card_media()
            if title_media:
                if self.title_asset.request:
                    if self.project_file is not None:
                        field = "title_video_path" if self.title_asset.video else "title_image_path"
                        self.project_data["music_video"][field] = stored_project_path(title_media, self.project_paths.root)
                        save_project(self.project_file, self.project_data)
                        self.project_saved.emit(str(self.project_file))
                    self.title_ready.emit(str(title_media))
                self.progress.emit(len(self.scenes), "Prepending the title card...")
                visual_input = temp_dir / "title-and-scenes.mp4"
                prepend_title_card(
                    stitched,
                    title_media,
                    visual_input,
                    self.title_duration,
                    self.cancel_event,
                    preserve_audio=not self.remove_generated_audio,
                    frame_size=probe_video_dimensions(stitched) if self.framing else (1920, 1080),
                    generated_video=self.title_asset.video,
                )
                audio_delay = self.title_duration
            elif not self.framing:
                self.progress.emit(len(self.scenes), "Normalizing the final video to 1920x1080...")
                visual_input = temp_dir / "normalized-scenes.mp4"
                normalize_video_1080p(
                    stitched, visual_input, self.cancel_event,
                    preserve_audio=not self.remove_generated_audio,
                )
            self.progress.emit(len(self.scenes), "Installing the project audio track...")
            mixed_output = temp_dir / "mixed.mp4" if self.title_caption else self.output_file
            mux_project_audio(
                visual_input,
                mixed_output,
                self.audio_path,
                self.remove_generated_audio,
                audio_delay_seconds=audio_delay,
                cancel_event=self.cancel_event,
                timeout=video.FFMPEG_STITCH_TIMEOUT_SECONDS,
            )
            if self.title_caption:
                with TemporaryDirectory(prefix="venice-title-") as directory:
                    title_srt = Path(directory) / "title.srt"
                    title_srt.write_text(
                        format_srt([SubtitleCue(0, self.title_duration, self.title_caption)]), encoding="utf-8"
                    )
                    burn_subtitles(mixed_output, title_srt, self.output_file, self.subtitle_font,
                                   self.subtitle_size, self.cancel_event, alignment=self.title_alignment)
            self.validate_media_file(self.output_file, "final video")
            final_output = self.output_file
            if self.burn_srt:
                self.check_cancelled()
                self.progress.emit(len(self.scenes), "Burning subtitles into the final video...")
                captioned = self.project_paths.output / f"{self.project_name}-captioned.mp4"
                burn_subtitles(
                    self.output_file,
                    self.srt_path,
                    captioned,
                    self.subtitle_font,
                    self.subtitle_size,
                    self.cancel_event,
                )
                final_output = captioned
            self.finished.emit(str(final_output))

        except (video.GenerationCancelled, OperationCancelled) as exc:
            self.cancelled.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            self.billing_state.emit(False)
            self.session.close()
            if workspace is not None:
                workspace.cleanup()


class ScenePlanningDialog(QDialog):
    """Choose the creative direction and subtitle clock for a scene plan."""

    def __init__(self, parent, scenes, brief, has_srt, subtitle_offset, title_seconds):
        super().__init__(parent)
        self.setWindowTitle("Plan Scene Prompts")
        self.resize(540, 310)
        layout = QVBoxLayout(self)
        note = QLabel("Plan every scene again using its current length, the overall style, characters and "
                      "timed lyrics. Planning uses credits and replaces all scene prompts. Existing clips "
                      "stay on disk. Rendering the new plan may require new clips.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.timing = QComboBox()
        self.timing.addItem("Song time", 0)
        offset = subtitle_offset or title_seconds
        if has_srt and offset:
            self.timing.addItem(f"Video time (includes {offset:g} s opening title)", offset)
            self.timing.setCurrentIndex(1 if subtitle_offset else 0)
            form = QFormLayout()
            form.addRow("SRT timing", self.timing)
            layout.addLayout(form)
        layout.addWidget(QLabel("Planning brief (optional)"))
        self.brief = QPlainTextEdit(brief)
        self.brief.setPlaceholderText("Describe the story, recurring imagery, camera movement and ending…")
        layout.addWidget(self.brief)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.addButton(f"Plan Prompts ({len(scenes)})", QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class ScenePlanningWorker(QObject):
    """Plan a snapshot of the queue without editing widgets on the worker thread."""

    progress = Signal(str)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal(str)

    def __init__(self, operation, brief, subtitle_offset):
        super().__init__()
        self.operation = operation
        self.brief = brief
        self.subtitle_offset = subtitle_offset
        self.cancel_event = threading.Event()

    def cancel(self):
        """Stop before the next request or discard a response still in flight."""
        self.cancel_event.set()

    @Slot()
    def run(self):
        """Return the full plan or a single error to the editor."""
        try:
            prompts = self.operation(self.cancel_event, self.progress.emit)
        except Exception as exc:
            if not self.cancel_event.is_set() and not isinstance(exc, OperationCancelled):
                self.failed.emit(str(exc))
                return
        else:
            if not self.cancel_event.is_set():
                self.finished.emit(prompts)
                return
        self.cancelled.emit("Scene planning cancelled.")


class MusicPreparationWorker(QObject):
    """Extract vocals and create a draft SRT without blocking the GUI."""

    progress = Signal(str)
    finished = Signal(str, str, str)
    failed = Signal(str)
    cancelled = Signal(str)

    def __init__(
        self,
        mode,
        audio_path,
        vocal_path,
        audio_directory,
        temporary_directory,
        srt_path,
        lyrics,
        whisper_model,
        subtitle_offset,
    ):
        super().__init__()
        self.mode = mode
        self.audio_path = Path(audio_path)
        self.vocal_path = Path(vocal_path) if vocal_path else None
        self.audio_directory = Path(audio_directory)
        self.temporary_directory = Path(temporary_directory)
        self.srt_path = Path(srt_path)
        self.lyrics = lyrics
        self.whisper_model = whisper_model
        self.subtitle_offset = float(subtitle_offset)
        self.cancel_event = threading.Event()
        self.active_process = None

    def cancel(self):
        self.cancel_event.set()
        process = self.active_process
        if process is not None and process.poll() is None:
            process.terminate()

    def _set_process(self, process):
        self.active_process = process

    def run(self):
        try:
            vocals = self.vocal_path
            if self.mode in {"vocals", "subtitles"} and (not vocals or not vocals.is_file()):
                self.progress.emit("Separating the vocal stem with Demucs...")
                self.temporary_directory.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(prefix="vocals-", dir=self.temporary_directory) as directory:
                    temporary_vocals = extract_vocals(
                        self.audio_path, Path(directory), self.cancel_event, self._set_process,
                    )
                    vocals = copy_project_asset(
                        temporary_vocals, self.audio_directory, f"{self.audio_path.stem}-vocals.wav",
                    )
            if self.mode == "vocals":
                self.finished.emit(str(vocals), "", "")
                return

            self.progress.emit(f"Transcribing vocals with faster-whisper ({self.whisper_model})...")
            words = transcribe_words(vocals, self.whisper_model, self.cancel_event)
            if self.lyrics.strip():
                cues = align_lyrics_to_words(self.lyrics, words)
                short_lines = sum(cue.end - cue.start < 1 and len(cue.text.split()) > 3 for cue in cues)
                if short_lines:
                    self.progress.emit(f"Review lyric timing: {short_lines} multiword cues are shorter than one second.")
                transcript = self.lyrics.strip()
            else:
                cues = cues_from_words(words)
                transcript = "\n".join(cue.text for cue in cues)
            if self.subtitle_offset:
                cues = offset_cues(cues, self.subtitle_offset)
            text = format_srt(cues)
            self.srt_path.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=self.srt_path.parent) as directory:
                draft = Path(directory) / self.srt_path.name
                draft.write_text(text, encoding="utf-8")
                if self.cancel_event.is_set():
                    raise OperationCancelled("Subtitle preparation cancelled.")
                draft.replace(self.srt_path)
            self.finished.emit(str(vocals), str(self.srt_path), transcript)
        except OperationCancelled as exc:
            self.cancelled.emit(str(exc))
        except Exception as exc:
            if self.cancel_event.is_set():
                self.cancelled.emit("Operation cancelled.")
            else:
                self.failed.emit(f"{type(exc).__name__}: {exc}")


class CharacterDialog(QDialog):
    """Edit one reusable character."""

    def __init__(self, parent=None, character=None, project_available=False):
        super().__init__(parent)
        self.original = character
        self.setWindowTitle("Character")
        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Global", "global")
        if project_available or (character and character.scope == "project"):
            self.scope_combo.addItem("Project", "project")
        if character:
            self.scope_combo.setCurrentIndex(self.scope_combo.findData(character.scope))
            self.scope_combo.setEnabled(False)
        self.name_edit = QLineEdit(character.name if character else "")
        self.description_edit = QTextEdit(character.description if character else "")
        self.description_edit.setMinimumHeight(130)
        self.image_edit = QLineEdit(character.image_path if character else "")
        browse = QPushButton("Browse...")
        browse.clicked.connect(self.choose_image)
        remote = QPushButton("MediaMan…")
        remote.clicked.connect(self.choose_remote_image)
        image_row = QHBoxLayout()
        image_row.addWidget(self.image_edit, 1)
        image_row.addWidget(browse)
        image_row.addWidget(remote)
        form = QFormLayout()
        form.addRow("Library", self.scope_combo)
        form.addRow("Name", self.name_edit)
        form.addRow("Description", self.description_edit)
        form.addRow("Reference image", image_row)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def choose_image(self):
        """Choose a local primary character reference image."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose Character Image", self.image_edit.text(), "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self.image_edit.setText(path)

    def choose_remote_image(self):
        """Select the primary view without copying it into the character library."""
        try:
            images = mediaman.pick(self, current=self.image_edit.text().strip())
        except (ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "MediaMan", str(exc))
            return
        if images:
            self.image_edit.setText(images[0])

    def validate_and_accept(self):
        """Validate the character name and selected primary reference before saving."""
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "Missing name", "Enter a character name.")
            return
        path = self.image_edit.text().strip()
        if mediaman.remote(path):
            try:
                mediaman.parse(path)
            except ValueError as exc:
                QMessageBox.warning(self, "Invalid image", str(exc))
                return
        if path and not mediaman.remote(path) and not Path(path).is_file():
            QMessageBox.warning(self, "Invalid image", f"The reference image does not exist:\n{path}")
            return
        self.accept()

    def character(self):
        """Return revised details while preserving generation prompt and additional views."""
        return replace(
            self.original or Character(""),
            scope=self.scope_combo.currentData(),
            name=self.name_edit.text().strip(),
            description=self.description_edit.toPlainText().strip(),
            image_path=self.image_edit.text().strip(),
        )


class ProjectWindow(QMainWindow):
    """Edit, preview, and render a scene-based Venice video project."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Venice AI Video Project Builder")
        self.resize(1180, 820)
        self.api_key = "" if keyring_enabled() else (get_environment_api_key() or "").strip()
        self.characters = []
        self.scenes = []
        self.current_project_file = None
        self.ready_scene_paths = {}
        self.current_scene_index = -1
        self.thread = None
        self.worker = None
        self.model_thread = None
        self.model_worker = None
        self.cost_thread = None
        self.cost_worker = None
        self.balance_thread = None
        self.balance_worker = None
        self.estimate_revision = 0
        self.cost_revision = 0
        self.cost_is_manual = False
        self.status_closing = False
        self.music_thread = None
        self.music_worker = None
        self.title_thread = None
        self.title_worker = None
        self.pending_title_document = None
        self.billed_generation_active = False
        self.settings = QSettings("VeniceAITools", "VideoProjectBuilder")
        self.live_models = []
        self.live_image_models = []
        self.setup_wizard = None
        self.render_settings = None
        self.saved_model_kind = ""
        self.build_controls()
        self.build_menu()
        self.build_layout()
        self.build_status_bar()
        add_theme_menu(self, self.settings, on_change=self.apply_style)
        self.reload_characters()
        self._reset_project()
        fit_window_to_available_screen(self, center=True)

    def startup_project(self, project_path=None):
        """Keep the editor behind the startup choice until a project is ready."""
        if project_path:
            self.load_project(project_path)
        while self.current_project_file is None:
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Video Project Builder")
            dialog.setText("Create a video project or open an existing one.")
            create = dialog.addButton("New Project…", QMessageBox.AcceptRole)
            open_project = dialog.addButton("Open Project…", QMessageBox.ActionRole)
            dialog.addButton("Quit", QMessageBox.RejectRole)
            dialog.setDefaultButton(create)
            dialog.exec()
            if dialog.clickedButton() is create:
                self.new_project()
            elif dialog.clickedButton() is open_project:
                self.load_project_dialog()
            else:
                self.stop_status_refreshes()
                self.hide()
                self.finish_status_close()
                return
        self.refresh_balance()

    def build_menu(self):
        """Add project file commands and model refresh to the menu bar."""
        file_menu = self.menuBar().addMenu("&File")
        self.new_action = QAction("&New Project…", self)
        self.open_action = QAction("&Open Project…", self)
        self.save_action = QAction("&Save Project", self)
        self.organize_action = QAction("Organize Project &Files…", self)
        self.organize_action.setEnabled(False)
        self.new_action.setShortcuts(QKeySequence.StandardKey.New)
        self.open_action.setShortcuts(QKeySequence.StandardKey.Open)
        self.save_action.setShortcuts(QKeySequence.StandardKey.Save)
        self.new_action.triggered.connect(self.new_project)
        self.open_action.triggered.connect(self.load_project_dialog)
        self.save_action.triggered.connect(self.save_project_dialog)
        self.organize_action.triggered.connect(self.organize_current_project)
        file_menu.addActions([self.new_action, self.open_action, self.save_action, self.organize_action])
        add_quit_action(self, file_menu, budget_root=lambda: self.project_paths().root if self.current_project_file else None)
        self.recent_projects = RecentProjects(
            self.file_menu, self.settings, self.open_action, self.load_project, kind="venice-video-project"
        )
        add_full_screen_menu(self)
        tools_menu = self.menuBar().addMenu("&Tools")
        self.refresh_models_action = QAction("&Refresh Models", self)
        self.refresh_models_action.triggered.connect(lambda: self.load_models())
        tools_menu.addAction(self.refresh_models_action)
        refresh_balance = QAction("Refresh &Balance", self)
        refresh_balance.triggered.connect(self.request_balance)
        tools_menu.addAction(refresh_balance)
        add_about_menu(self, "Venice AI Video Project Builder",
                       "Create scene-based music videos with reusable characters, rendered clips, titles and timed subtitles.")

    def build_controls(self):
        """Create the project editor widgets and connect their controls."""
        self.project_name_edit = QLineEdit()
        self.project_name_edit.setPlaceholderText("Enter project name")
        self.project_name_edit.textChanged.connect(self.clear_scene_file_status)
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.textChanged.connect(self.clear_scene_file_status)
        self.output_dir_edit.setReadOnly(True)
        self.output_row = QHBoxLayout()
        self.output_row.addWidget(self.output_dir_edit, 1)
        self.audio_edit = QLineEdit()
        audio_button = QPushButton("Choose Soundtrack…")
        audio_button.clicked.connect(self.choose_audio)
        self.soundtrack_play_button = QPushButton()
        self.soundtrack_play_button.setEnabled(False)
        self.soundtrack_play_button.clicked.connect(self.toggle_soundtrack_playback)
        self.soundtrack_audio = QAudioOutput(self)
        self.soundtrack_player = QMediaPlayer(self)
        self.soundtrack_player.setAudioOutput(self.soundtrack_audio)
        self.soundtrack_player.playbackStateChanged.connect(self.update_soundtrack_play_button)
        self.soundtrack_player.errorOccurred.connect(self.soundtrack_playback_failed)
        self.audio_edit.textChanged.connect(self.soundtrack_changed)
        self.update_soundtrack_play_button(QMediaPlayer.PlaybackState.StoppedState)
        self.audio_row = QHBoxLayout()
        self.audio_row.addWidget(self.audio_edit, 1)
        self.audio_row.addWidget(self.soundtrack_play_button)
        self.audio_row.addWidget(audio_button)
        self.audio_info = QLabel()
        self.remove_audio_checkbox = QCheckBox("Remove audio from generated clips")
        self.model_combo = QComboBox()
        self.model_combo.addItem(DEFAULT_PROJECT_MODEL, None)
        self.renderer_options = RendererOptions()
        self.renderer_options.changed.connect(self.renderer_options_changed)
        self.style_edit = QTextEdit()
        self.style_edit.setPlaceholderText("Cinematography, visual language, palette, period, lens, lighting, pacing...")
        self.style_edit.setMaximumHeight(130)

        self.scene_list = QListWidget()
        self.scene_list.currentRowChanged.connect(self.scene_changed)
        self.plan_scene_button = QPushButton("Plan Scene Prompts…")
        self.plan_scene_button.clicked.connect(self.plan_scene_prompts)
        add_scene_button = QPushButton("Add Scene")
        add_scene_button.clicked.connect(self.add_default_scene)
        remove_scene_button = QPushButton("Remove Scene")
        remove_scene_button.clicked.connect(self.remove_scene)
        rebuild_button = QPushButton("Rebuild from Audio")
        rebuild_button.clicked.connect(self.rebuild_from_audio)
        self.scene_buttons = QHBoxLayout()
        self.scene_buttons.addWidget(add_scene_button)
        self.scene_buttons.addWidget(remove_scene_button)
        self.scene_buttons.addWidget(rebuild_button)

        self.scene_model_combo = QComboBox()
        self.scene_model_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.scene_model_combo.setMinimumContentsLength(18)
        self.scene_model_combo.setToolTip("An Image-to-video scene starts from the preceding clip's last frame.")
        self.scene_model_combo.currentIndexChanged.connect(self.scene_model_changed)
        self.use_previous_frame = QCheckBox("Use previous frame")
        self.use_previous_frame.setToolTip(
            "Send the preceding clip’s last frame together with this scene’s character references."
        )
        self.use_previous_frame.toggled.connect(self.previous_frame_changed)
        self.duration_combo = QComboBox()
        self.duration_combo.currentIndexChanged.connect(self.scene_editor_changed)
        self.scene_prompt_edit = QTextEdit()
        self.scene_prompt_edit.setAcceptRichText(False)
        self.scene_prompt_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.scene_prompt_edit.setPlaceholderText("Describe this cut-scene's action, camera movement, composition, and end state...")
        self.scene_prompt_edit.textChanged.connect(self.scene_editor_changed)
        self.scene_characters = QListWidget()
        self.scene_characters.itemChanged.connect(self.scene_editor_changed)

        self.character_list = QListWidget()
        self.character_list.itemDoubleClicked.connect(lambda _item: self.edit_character())
        new_character = QPushButton("New")
        new_character.clicked.connect(self.new_character)
        edit_character = QPushButton("Inspect / Edit")
        edit_character.clicked.connect(self.edit_character)
        delete_character = QPushButton("Delete")
        delete_character.clicked.connect(self.delete_character)
        self.character_buttons = QVBoxLayout()
        basic_character_buttons = QHBoxLayout()
        basic_character_buttons.addWidget(new_character)
        basic_character_buttons.addWidget(edit_character)
        basic_character_buttons.addWidget(delete_character)
        self.character_buttons.addLayout(basic_character_buttons)
        editor_buttons = QHBoxLayout()
        reload_characters = QPushButton("Reload")
        reload_characters.clicked.connect(self.reload_characters)
        editor_buttons.addWidget(reload_characters)
        character_editor = QPushButton("Character Editor…")
        character_editor.clicked.connect(self.open_character_editor)
        editor_buttons.addWidget(character_editor)
        self.character_buttons.addLayout(editor_buttons)

        self.log = QTextBrowser()
        self.progress = QProgressBar()
        self.new_button = QPushButton("New Project")
        self.new_button.clicked.connect(self.new_project)
        self.estimate_button = QPushButton("Estimate Cost")
        self.estimate_button.clicked.connect(self.estimate_cost)
        self.generate_button = QPushButton("Start Generation")
        self.generate_button.clicked.connect(self.generate)
        self.cancel_button = QPushButton("Cancel Generation")
        self.cancel_button.clicked.connect(self.cancel_generation)
        self.cancel_button.setEnabled(False)

        self.starting_image_edit = QLineEdit()
        self.starting_image_edit.setPlaceholderText("Leave blank to generate from the first scene")
        self.starting_image_edit.setToolTip("Generating an opening image uses a separate Venice image request.")
        starting_image_button = QPushButton("Browse...")
        starting_image_button.clicked.connect(self.choose_starting_image)
        self.starting_image_row = QHBoxLayout()
        self.starting_image_row.addWidget(self.starting_image_edit, 1)
        self.starting_image_row.addWidget(starting_image_button)

        self.title_image_edit = QLineEdit()
        self.title_image_edit.setPlaceholderText("Leave blank to generate from the overall video style")
        self.title_source_combo = QComboBox()
        self.title_source_combo.addItem("No title card", "none")
        self.title_source_combo.addItem("Still image", "image")
        self.title_source_combo.addItem("Generated video", "generate")
        self.title_source_combo.addItem("Generated still image", "generate_image")
        self.title_video = TitleVideoOptions()
        self.title_image_model = TitleImageOptions()
        self.rendered_title_edit = QLineEdit()
        self.rendered_title_edit.setReadOnly(True)
        self.generate_title_image_button = QPushButton("Generate Title Image")
        self.generate_title_image_button.clicked.connect(self.generate_title_image)
        self.preview_title_button = QPushButton("Preview Title Card")
        self.preview_title_button.clicked.connect(self.preview_title_card)
        title_button = QPushButton("Browse...")
        title_button.clicked.connect(self.choose_title_image)
        self.title_image_row = QHBoxLayout()
        self.title_image_row.addWidget(self.title_image_edit, 1)
        self.title_image_row.addWidget(title_button)
        self.title_duration_spin = QSpinBox()
        self.title_duration_spin.setRange(5, 10)
        self.title_duration_spin.setSuffix(" seconds")
        self.title_caption_edit = QPlainTextEdit()
        self.title_caption_edit.setPlaceholderText("Press Enter to add another line")
        self.title_caption_edit.setMaximumHeight(80)
        self.title_alignment_combo = QComboBox()
        for value, label in TITLE_CAPTION_POSITIONS:
            self.title_alignment_combo.addItem(label, value)
        self.title_alignment_combo.setCurrentIndex(self.title_alignment_combo.findData(DEFAULT_TITLE_ALIGNMENT))

        self.lyrics_edit = QTextEdit()
        self.lyrics_edit.setPlaceholderText(
            "Enter the actual sung lyrics, with one desired subtitle phrase per line."
        )
        self.srt_edit = QTextEdit()
        self.srt_edit.setPlaceholderText("Generated or imported SRT can be reviewed and edited here.")
        self.vocal_edit = QLineEdit()
        self.vocal_edit.setReadOnly(True)
        self.open_vocal_button = QPushButton("Open in Audacity")
        self.open_vocal_button.setEnabled(False)
        self.open_vocal_button.clicked.connect(self.open_vocals_in_audacity)
        self.vocal_edit.textChanged.connect(lambda value: self.open_vocal_button.setEnabled(bool(value.strip())))
        self.srt_path_edit = QLineEdit()
        self.srt_path_edit.setReadOnly(True)
        self.whisper_model_combo = QComboBox()
        for model_name in ("tiny", "base", "small", "medium", "large-v3"):
            self.whisper_model_combo.addItem(model_name)
        self.import_lyrics_button = QPushButton("Import Lyrics...")
        self.import_lyrics_button.clicked.connect(self.import_lyrics)
        self.import_srt_button = QPushButton("Import SRT...")
        self.import_srt_button.clicked.connect(self.import_srt)
        self.extract_vocals_button = QPushButton("Extract Vocals")
        self.extract_vocals_button.clicked.connect(lambda: self.start_music_preparation("vocals"))
        self.prepare_srt_button = QPushButton("Transcribe / Align SRT")
        self.prepare_srt_button.clicked.connect(lambda: self.start_music_preparation("subtitles"))
        self.export_srt_button = QPushButton("Export Edited SRT")
        self.export_srt_button.clicked.connect(self.export_srt)

        self.subtitle_font_combo = QFontComboBox()
        self.subtitle_size_spin = QSpinBox()
        self.subtitle_size_spin.setRange(8, 144)
        self.burn_subtitles_checkbox = QCheckBox("Burn approved subtitles into a captioned final MP4")
        self.preview_button = QPushButton("Preview Selected Scene")
        self.preview_button.clicked.connect(lambda: self.tabs.setCurrentWidget(self.player_tab))

    def build_preview_tab(self):
        """Show render settings and allow scene cast changes beside the visual inputs."""
        self.preview_tab = QWidget()
        layout = QVBoxLayout(self.preview_tab)
        selection = QHBoxLayout()
        self.preview_scene = QComboBox()
        self.preview_scene.currentIndexChanged.connect(self.scene_list.setCurrentRow)
        selection.addWidget(QLabel("Scene"))
        selection.addWidget(self.preview_scene)
        self.preview_add_character = QPushButton("Add Character…")
        self.preview_remove_character = QPushButton("Remove Character…")
        self.preview_add_character.clicked.connect(self.add_preview_character)
        self.preview_remove_character.clicked.connect(self.remove_preview_character)
        self.preview_settings_button = QPushButton("Render Settings…")
        self.preview_settings_button.clicked.connect(self.show_render_settings)
        selection.addStretch()
        selection.addWidget(self.preview_add_character)
        selection.addWidget(self.preview_remove_character)
        selection.addWidget(self.preview_settings_button)
        layout.addLayout(selection)
        self.input_status = QLabel()
        self.input_status.setTextFormat(Qt.PlainText)
        self.input_status.setWordWrap(True)
        layout.addWidget(self.input_status)
        self.input_preview = SceneInputPreview(video.VeniceVideoWorker.extract_final_frame)
        self.input_preview.viewer_error.connect(lambda message: self.statusBar().showMessage(message, 8000))
        layout.addWidget(self.input_preview.thumbnails)
        layout.addWidget(self.input_preview)
        self.tabs.addTab(self.preview_tab, "Preview")

    def build_player_tab(self):
        """Provide a full-size scene preview with an independent playback timeline."""
        self.player_tab = QWidget()
        layout = QVBoxLayout(self.player_tab)
        selection = QHBoxLayout()
        self.player_scene = QComboBox()
        self.player_scene.currentIndexChanged.connect(self.scene_list.setCurrentRow)
        self.player_status = QLabel()
        self.player_status.setTextFormat(Qt.PlainText)
        self.player_status.setWordWrap(True)
        selection.addWidget(QLabel("Scene"))
        selection.addWidget(self.player_scene)
        selection.addWidget(self.player_status, 1)
        layout.addLayout(selection)

        self.preview_video = QVideoWidget()
        self.preview_video.setMinimumHeight(220)
        layout.addWidget(self.preview_video, 1)
        self.preview_audio = QAudioOutput(self)
        self.preview_player = QMediaPlayer(self)
        self.preview_player.setAudioOutput(self.preview_audio)
        self.preview_player.setVideoOutput(self.preview_video)
        controls = QHBoxLayout()
        self.player_play = QPushButton("Play")
        self.player_play.clicked.connect(self.toggle_scene_playback)
        self.player_stop = QPushButton("Stop")
        self.player_stop.clicked.connect(self.preview_player.stop)
        self.player_seek = QSlider(Qt.Horizontal)
        self.player_seek.setAccessibleName("Scene playback position")
        self.player_seek.setRange(0, 0)
        self.player_seek.setTracking(False)
        self.player_seek.valueChanged.connect(self.preview_player.setPosition)
        self.player_time = QLabel("00:00 / 00:00")
        self.player_mute = QCheckBox("Mute")
        if self.preview_audio is None:
            self.player_mute.setEnabled(False)
        else:
            self.player_mute.toggled.connect(self.preview_audio.setMuted)
        controls.addWidget(self.player_play)
        controls.addWidget(self.player_stop)
        controls.addWidget(self.player_seek, 1)
        controls.addWidget(self.player_time)
        controls.addWidget(self.player_mute)
        layout.addLayout(controls)
        self.preview_player.playbackStateChanged.connect(self.update_player_controls)
        self.preview_player.seekableChanged.connect(self.update_player_controls)
        self.preview_player.positionChanged.connect(self.update_player_time)
        self.preview_player.durationChanged.connect(self.update_player_time)
        self.preview_player.errorOccurred.connect(self.scene_playback_error)
        self.update_player_controls()
        self.tabs.addTab(self.player_tab, "Player")

    def build_layout(self):
        """Arrange the editor tabs and buttons that apply across the window."""
        self.tabs = QTabWidget()

        self.project_tab = QWidget()
        project_form = self.project_form = QFormLayout()
        project_form.addRow("Project name", self.project_name_edit)
        project_form.addRow("Project directory", self.output_row)
        project_form.addRow("Soundtrack", self.audio_row)
        project_form.addRow("Audio duration", self.audio_info)
        project_form.addRow("", self.remove_audio_checkbox)
        self.refresh_models_button = QPushButton("Refresh Models")
        self.refresh_models_button.clicked.connect(self.refresh_models_action.trigger)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_models_button)
        project_form.addRow("Video model", model_row)
        project_form.addRow(self.renderer_options)
        project_form.addRow("Starting image (optional)", self.starting_image_row)
        project_form.setRowVisible(self.starting_image_row, False)
        self.reference_note = QLabel("Reference-to-video needs a character with an image in each new scene.")
        self.reference_note.setWordWrap(True)
        project_form.addRow(self.reference_note)
        self.model_combo.currentIndexChanged.connect(self.model_selected)
        self.starting_image_edit.textChanged.connect(self.clear_image_scene_status)
        self.style_edit.textChanged.connect(self.clear_image_scene_status)
        project_layout = QVBoxLayout(self.project_tab)
        project_layout.addLayout(project_form)
        project_layout.addWidget(QLabel("Overall video style (prepended to every scene prompt)"))
        project_layout.addWidget(self.style_edit)
        project_layout.addStretch(1)
        self.tabs.addTab(self.project_tab, "Project")

        self.scenes_tab = QWidget()
        scene_left = QWidget()
        scene_left_layout = QVBoxLayout(scene_left)
        scene_left_layout.addWidget(QLabel("Scene queue"))
        scene_left_layout.addWidget(self.plan_scene_button)
        scene_left_layout.addWidget(self.scene_list, 1)
        scene_left_layout.addLayout(self.scene_buttons)
        scene_left_layout.addWidget(self.preview_button)
        scene_right = QWidget()
        scene_right_layout = QVBoxLayout(scene_right)
        scene_right_layout.addWidget(QLabel("Scene model"))
        scene_right_layout.addWidget(self.scene_model_combo)
        scene_right_layout.addWidget(self.use_previous_frame)
        scene_right_layout.addWidget(QLabel("Selected scene duration"))
        scene_right_layout.addWidget(self.duration_combo)
        scene_right_layout.addWidget(QLabel("Scene prompt"))
        scene_right_layout.addWidget(self.scene_prompt_edit, 2)
        scene_right_layout.addWidget(QLabel("Characters in this scene"))
        scene_right_layout.addWidget(self.scene_characters, 1)
        scenes_splitter = QSplitter(Qt.Horizontal)
        scenes_splitter.addWidget(scene_left)
        scenes_splitter.addWidget(scene_right)
        scenes_splitter.setStretchFactor(1, 2)

        character_widget = QWidget()
        character_layout = QVBoxLayout(character_widget)
        character_layout.addWidget(QLabel("Character libraries (global / project)"))
        character_layout.addWidget(self.character_list, 1)
        character_layout.addLayout(self.character_buttons)

        content_splitter = QSplitter(Qt.Horizontal)
        content_splitter.addWidget(scenes_splitter)
        content_splitter.addWidget(character_widget)
        content_splitter.setStretchFactor(0, 3)
        content_splitter.setStretchFactor(1, 1)
        scenes_layout = QVBoxLayout(self.scenes_tab)
        scenes_layout.addWidget(content_splitter)
        self.tabs.addTab(self.scenes_tab, "Scenes && Characters")
        self.build_preview_tab()
        self.build_player_tab()

        self.music_tab = QWidget()
        music_layout = QVBoxLayout(self.music_tab)
        music_actions = QHBoxLayout()
        music_actions.addWidget(self.import_lyrics_button)
        music_actions.addWidget(self.extract_vocals_button)
        music_actions.addWidget(self.prepare_srt_button)
        music_actions.addWidget(self.import_srt_button)
        music_actions.addWidget(self.export_srt_button)
        music_actions.addStretch(1)
        music_layout.addLayout(music_actions)
        music_form = QFormLayout()
        music_form.addRow("Whisper model", self.whisper_model_combo)
        vocal_row = QHBoxLayout()
        vocal_row.addWidget(self.vocal_edit, 1)
        vocal_row.addWidget(self.open_vocal_button)
        music_form.addRow("Vocal stem", vocal_row)
        music_form.addRow("SRT file", self.srt_path_edit)
        music_layout.addLayout(music_form)
        lyric_splitter = QSplitter(Qt.Horizontal)
        lyrics_widget = QWidget()
        lyrics_layout = QVBoxLayout(lyrics_widget)
        lyrics_layout.addWidget(QLabel("Authoritative lyrics (one cue per line)"))
        lyrics_layout.addWidget(self.lyrics_edit)
        srt_widget = QWidget()
        srt_layout = QVBoxLayout(srt_widget)
        srt_layout.addWidget(QLabel("Editable SRT"))
        srt_layout.addWidget(self.srt_edit)
        lyric_splitter.addWidget(lyrics_widget)
        lyric_splitter.addWidget(srt_widget)
        music_layout.addWidget(lyric_splitter, 1)
        self.tabs.addTab(self.music_tab, "Music && Subtitles")

        self.render_tab = QWidget()
        render_layout = QVBoxLayout(self.render_tab)
        render_form = self.render_form = QFormLayout()
        render_form.addRow("Title card source", self.title_source_combo)
        render_form.addRow("Still title image (optional)", self.title_image_row)
        render_form.addRow("Title image model", self.title_image_model)
        render_form.addRow("Title duration", self.title_duration_spin)
        render_form.addRow(self.title_video)
        render_form.addRow("Rendered title file", self.rendered_title_edit)
        render_form.addRow(self.generate_title_image_button)
        render_form.addRow(self.preview_title_button)
        render_form.addRow("Title caption (optional)", self.title_caption_edit)
        render_form.addRow("Title text position", self.title_alignment_combo)
        render_form.addRow("Subtitle font", self.subtitle_font_combo)
        render_form.addRow("Subtitle size", self.subtitle_size_spin)
        render_form.addRow("", self.burn_subtitles_checkbox)
        self.still_title_panel = QWidget()
        preview_layout = QVBoxLayout(self.still_title_panel)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.addWidget(QLabel("Still title preview"))
        self.still_title_preview = StillTitlePreview()
        preview_layout.addWidget(self.still_title_preview, 1)
        self.title_preview_status = QLabel()
        self.title_preview_status.setWordWrap(True)
        self.title_preview_status.hide()
        preview_layout.addWidget(self.title_preview_status)
        self.still_title_preview.status_changed.connect(self.show_title_preview_status)
        render_settings = QVBoxLayout()
        render_settings.addLayout(render_form)
        render_settings.addStretch(1)
        render_content = QHBoxLayout()
        render_content.addLayout(render_settings, 3)
        render_content.addWidget(self.still_title_panel, 2)
        self.title_source_combo.currentIndexChanged.connect(self.update_title_controls)
        self.title_image_edit.textChanged.connect(self.update_title_controls)
        self.rendered_title_edit.textChanged.connect(self.update_title_controls)
        for changed in (self.title_caption_edit.textChanged, self.title_alignment_combo.currentIndexChanged,
                        self.subtitle_font_combo.currentFontChanged, self.subtitle_size_spin.valueChanged,
                        self.starting_image_edit.textChanged, self.renderer_options.changed):
            changed.connect(self.update_title_caption_preview)
        for changed in (self.project_name_edit.textChanged, self.output_dir_edit.textChanged,
                        self.style_edit.textChanged, self.title_source_combo.currentIndexChanged,
                        self.title_image_edit.textEdited, self.renderer_options.changed, self.model_combo.activated,
                        self.title_video.model.activated, self.title_video.duration.activated,
                        self.title_image_model.currentIndexChanged):
            changed.connect(self.invalidate_title_preview)
        self.update_title_controls()
        render_layout.addLayout(render_content, 1)
        render_layout.addWidget(
            QLabel(
                "The title card is prepended before the song. The original soundtrack is delayed by the title duration, "
                "and generated SRT timing includes that offset."
            )
        )
        self.tabs.addTab(self.render_tab, "Render")
        self.tabs.currentChanged.connect(self.tab_changed)

        self.status_tab = QWidget()
        status_layout = QVBoxLayout(self.status_tab)
        status_layout.addWidget(QLabel("Status log"))
        status_layout.addWidget(self.log, 1)
        status_layout.addWidget(self.progress)
        self.tabs.addTab(self.status_tab, "Status")

        actions = QHBoxLayout()
        actions.addWidget(self.new_button)
        actions.addStretch(1)
        actions.addWidget(self.estimate_button)
        actions.addWidget(self.generate_button)
        actions.addWidget(self.cancel_button)
        tabs_scroll = QScrollArea()
        tabs_scroll.setWidgetResizable(True)
        tabs_scroll.setFrameShape(QScrollArea.NoFrame)
        tabs_scroll.setMinimumSize(0, 0)
        tabs_scroll.setWidget(self.tabs)
        layout = QVBoxLayout()
        layout.addWidget(tabs_scroll, 1)
        layout.addLayout(actions)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)

    def build_status_bar(self):
        """Display the account balance and keep the current render quote visible."""
        self.balance_label = QLabel("Venice balance: —")
        self.estimate_label = QLabel("Render estimate: —")
        for label in (self.estimate_label, self.balance_label):
            label.setTextFormat(Qt.PlainText)
            label.setMargin(5)
        status = self.statusBar()
        status.addWidget(self.estimate_label, 1)
        status.addPermanentWidget(self.balance_label)

        self.balance_timer = QTimer(self)
        self.balance_timer.setInterval(60_000)
        self.balance_timer.timeout.connect(self.refresh_balance)
        self.balance_timer.start()
        self.estimate_timer = QTimer(self)
        self.estimate_timer.setSingleShot(True)
        self.estimate_timer.setInterval(700)
        self.estimate_timer.timeout.connect(self.refresh_estimate)
        for changed in (
            self.project_name_edit.textChanged, self.output_dir_edit.textChanged, self.style_edit.textChanged,
            self.starting_image_edit.textChanged, self.title_source_combo.currentIndexChanged,
            self.title_image_edit.textChanged, self.title_video.model.currentIndexChanged,
            self.title_video.duration.currentIndexChanged, self.title_duration_spin.valueChanged,
            self.title_image_model.currentIndexChanged,
        ):
            changed.connect(self.schedule_estimate_refresh)

    def request_balance(self):
        """Refresh the Venice balance, requesting credentials only when asked."""
        if self.ensure_api_key():
            self.refresh_balance(manual=True)

    def refresh_balance(self, manual=False):
        """Fetch the account balance without blocking the editor."""
        if self.status_closing or self.balance_thread is not None:
            return
        if not has_venice_credentials(self.api_key):
            self.balance_label.setText("Venice balance: API key required")
            return
        self.balance_label.setToolTip("Refreshing Venice balance…")
        self.balance_thread = QThread(self)
        self.balance_worker = ProjectBalanceWorker(self.api_key, unlock=manual)
        self.balance_worker.moveToThread(self.balance_thread)
        self.balance_thread.started.connect(self.balance_worker.run)
        self.balance_worker.finished.connect(self.show_balance)
        self.balance_worker.failed.connect(self.balance_unavailable)
        self.balance_worker.finished.connect(self.balance_thread.quit)
        self.balance_worker.failed.connect(self.balance_thread.quit)
        self.balance_thread.finished.connect(self.clear_balance_worker)
        self.balance_thread.start()

    @Slot(object)
    def show_balance(self, balances):
        """Show each reported balance separately in its original currency."""
        amounts = []
        if "USD" in balances:
            amounts.append(f"${balances['USD']:,.2f} USD")
        if "DIEM" in balances:
            amounts.append(f"{balances['DIEM']:,.4f} DIEM")
        if "BUNDLED_CREDITS" in balances:
            amounts.append(f"{balances['BUNDLED_CREDITS']:,.4f} bundled credits")
        self.balance_label.setText("Venice balance: " + " · ".join(amounts))
        self.balance_label.setToolTip("Account balances reported by Venice")

    @Slot(str)
    def balance_unavailable(self, message):
        """Display a balance lookup failure unobtrusively."""
        self.balance_label.setText("Venice balance: unavailable")
        self.balance_label.setToolTip(message)

    def clear_balance_worker(self):
        """Release the balance request after it finishes."""
        self.balance_worker.deleteLater()
        self.balance_thread.deleteLater()
        self.balance_worker = None
        self.balance_thread = None
        self.finish_status_close()

    def apply_style(self, theme="dark"):
        """Apply the selected style to the editor controls and menus."""
        self.setStyleSheet(theme_stylesheet(
            """
            QMainWindow, QWidget { background: #202124; color: #f1f3f4; font-size: 14px; }
            QMenu { border: 1px solid #4b4f58; }
            QMenuBar::item:selected, QMenu::item:selected { background: #4b4f58; }
            QMenu::item:disabled { color: #8b9098; }
            QLineEdit, QComboBox, QPlainTextEdit, QTextEdit, QTextBrowser, QListWidget {
                background: #2f3136; border: 1px solid #4b4f58; border-radius: 4px;
                color: #f1f3f4; padding: 6px; selection-background-color: #2f80ed; selection-color: palette(highlighted-text);
            }
            QPushButton { background: #3c4043; border: 1px solid #5f6368; border-radius: 4px; padding: 7px 12px; }
            QPushButton:hover { background: #4b4f58; }
            QPushButton:disabled { color: #8b9098; }
            QProgressBar { background: #2f3136; border: 1px solid #4b4f58; text-align: center; min-height: 21px; }
            QProgressBar::chunk { background: #2f80ed; }
            """, theme
        ))

    def ensure_api_key(self, parent=None):
        """Get the Venice API key, prompting in the active editor or wizard."""
        if has_venice_credentials(self.api_key):
            return True
        value, accepted = QInputDialog.getText(parent or self, "Venice API Key", "Enter VENICE_API_KEY:", QLineEdit.Password)
        if accepted and value.strip():
            self.api_key = value.strip()
            self.refresh_balance()
            self.schedule_estimate_refresh()
            return True
        return False

    def choose_audio(self):
        """Select a soundtrack and rebuild the scene plan from its duration."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Soundtrack",
            self.audio_edit.text(),
            "Audio (*.mp3 *.wav *.flac *.m4a *.aac)",
        )
        if not path:
            return
        try:
            self.audio_seconds = probe_audio_duration(path)
        except Exception as exc:
            QMessageBox.critical(self, "Could not read audio", str(exc))
            return
        self.audio_edit.setText(path)
        self.audio_info.setText(f"{self.audio_seconds:.2f} seconds")
        self.rebuild_from_audio()

    def toggle_soundtrack_playback(self):
        """Play the selected local soundtrack or stop its current playback."""
        if self.soundtrack_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.stop_soundtrack()
            return
        path = Path(self.audio_edit.text().strip()).expanduser().resolve()
        if not path.is_file():
            QMessageBox.warning(self, "Cannot play soundtrack", f"The soundtrack file does not exist:\n{path}")
            return
        self.preview_player.stop()
        self.soundtrack_player.setSource(QUrl.fromLocalFile(str(path)))
        self.soundtrack_player.play()

    def update_soundtrack_play_button(self, state):
        """Show the play or stop icon according to the player's current state."""
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        icon = QStyle.StandardPixmap.SP_MediaStop if playing else QStyle.StandardPixmap.SP_MediaPlay
        label = "Stop soundtrack" if playing else "Play soundtrack"
        self.soundtrack_play_button.setIcon(self.style().standardIcon(icon))
        self.soundtrack_play_button.setToolTip(label)
        self.soundtrack_play_button.setAccessibleName(label)

    def stop_soundtrack(self):
        """Stop playback and release the local soundtrack file."""
        self.soundtrack_player.stop()
        self.soundtrack_player.setSource(QUrl())

    def soundtrack_changed(self, path):
        """Stop the previous soundtrack when the selected file changes."""
        self.stop_soundtrack()
        self.soundtrack_play_button.setEnabled(bool(path.strip()))

    def soundtrack_playback_failed(self, error, message):
        """Report local media playback errors and reset the playback control."""
        if error != QMediaPlayer.Error.NoError and not self.soundtrack_player.source().isEmpty():
            self.stop_soundtrack()
            QMessageBox.warning(self, "Cannot play soundtrack", message)

    def project_paths(self, create=False):
        root_text = self.output_dir_edit.text().strip()
        if not root_text:
            raise ValueError("Choose a project directory.")
        paths = ProjectPaths(Path(root_text).expanduser().resolve())
        return paths.create() if create else paths

    def prepare_project_assets(self):
        """Copy selected external resources into the canonical project layout."""
        paths = self.project_paths(create=True)
        resources = [(self.audio_edit, paths.audio, "")]
        if self.title_image_path():
            resources.append((self.title_image_edit, paths.images, "title"))
        if self.uses_image_model():
            resources.append((self.starting_image_edit, paths.images, "starting-image"))
        for field, directory, prefix in resources:
            if not field.text().strip():
                continue
            source = Path(field.text().strip()).expanduser().resolve()
            if not source.is_file():
                raise FileNotFoundError(source)
            # Preserve destinations chosen in the organizer for project-owned resources.
            if not any(source.is_relative_to(folder) for folder in paths.resource_directories):
                name = prefix + source.suffix.lower() if prefix else source.name
                source = copy_project_asset(source, directory, name)
            field.setText(str(source))
        lyrics = self.lyrics_edit.toPlainText().strip()
        if lyrics:
            self.save_project_lyrics(paths, lyrics)
        else:
            self.lyrics_path = ""
        return paths

    def save_project_lyrics(self, paths, lyrics):
        """Save the edited lyrics in metadata, preserving existing source documents."""
        text = lyrics + "\n"
        destination = Path(self.lyrics_path) if self.lyrics_path else None
        if (destination is None or destination.suffix.lower() != ".txt"
                or not destination.is_relative_to(paths.root) or not destination.parent.is_dir()):
            destination = paths.metadata / "lyrics.txt"
            number = 1
            while destination.is_symlink() or destination.exists():
                if (not destination.is_symlink() and destination.is_file()
                        and destination.read_text(encoding="utf-8", errors="replace") == text):
                    break
                number += 1
                destination = paths.metadata / f"lyrics-{number}.txt"
        destination.write_text(text, encoding="utf-8")
        self.lyrics_path = str(destination)

    def project_subtitle_path(self, paths, slug):
        """Use an existing project subtitle reference or the default metadata path."""
        value = self.srt_path_edit.text().strip()
        if value:
            current = Path(value).expanduser().resolve()
            if current.is_relative_to(paths.root) and current.suffix.lower() == ".srt" and current.parent.is_dir():
                return current
        return paths.metadata / f"{slug}.srt"

    def choose_starting_image(self):
        """Choose the opening frame for an Image-to-video project."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Starting Image",
            self.starting_image_edit.text(),
            "Images (*.png *.jpg *.jpeg *.webp)",
        )
        if path:
            self.starting_image_edit.setText(path)

    def choose_title_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Still Title Image",
            self.title_image_edit.text(),
            "Images (*.png *.jpg *.jpeg *.webp)",
        )
        if path:
            self.invalidate_title_preview()
            self.title_image_edit.setText(path)

    def invalidate_title_preview(self):
        """Clear a generated preview when the editor's title inputs change."""
        self.pending_title_document = None
        self.rendered_title_edit.clear()

    def update_title_controls(self):
        """Show the settings for the selected title card source."""
        source = self.title_source_combo.currentData()
        self.render_form.setRowVisible(self.title_image_row, source == "image")
        self.render_form.setRowVisible(self.title_image_model, self.title_source() == "generate_image")
        self.render_form.setRowVisible(self.title_duration_spin, source in ("image", "generate_image"))
        self.render_form.setRowVisible(self.title_video, source == "generate")
        self.render_form.setRowVisible(self.rendered_title_edit, source in ("generate", "generate_image"))
        self.render_form.setRowVisible(self.generate_title_image_button, self.title_source() == "generate_image")
        self.render_form.setRowVisible(self.preview_title_button, source != "none")
        self.render_form.setRowVisible(self.title_caption_edit, source != "none")
        self.render_form.setRowVisible(self.title_alignment_combo, source != "none")
        path = self.title_preview_path()
        self.preview_title_button.setEnabled(bool(path and path.is_file()))
        still = source in ("image", "generate_image")
        self.still_title_panel.setVisible(still)
        self.still_title_preview.set_path(path if still else None)
        self.update_title_caption_preview()

    def show_title_preview_status(self, message):
        """Display progress or errors from the local caption renderer."""
        self.title_preview_status.setText(message)
        self.title_preview_status.setVisible(bool(message))

    def title_preview_frame_size(self):
        """Estimate the final frame aspect ratio from saved or selected rendering settings."""
        if self.render_settings is None:
            return 1280, 720
        ratio = None
        if self.ready_scene_paths:
            first = self.ready_scene_paths[min(self.ready_scene_paths)]
            try:
                # Reuse the measured dimensions while previewing edits to the same clip.
                signature = (first, Path(first).stat().st_mtime_ns)
                if getattr(self, "_title_preview_clip_signature", None) != signature:
                    self._title_preview_clip_ratio = Fraction(*probe_video_dimensions(first))
                    self._title_preview_clip_signature = signature
                ratio = self._title_preview_clip_ratio
            except (OSError, RuntimeError, ValueError, ZeroDivisionError, subprocess.SubprocessError):
                pass
        if ratio is None:
            aspect = self.renderer_framing()[1] or self.render_settings.get("aspect_ratio")
            if aspect and aspect != "auto":
                try:
                    ratio = Fraction(str(aspect).replace(":", "/"))
                except (ValueError, ZeroDivisionError):
                    pass
        if ratio is None and self.uses_image_model():
            opening = self.starting_image_edit.text().strip()
            if not opening and self.scenes and self.output_dir_edit.text().strip():
                try:
                    opening, _ = opening_image_request(
                        self.project_paths(), project_slug(self.project_name_edit.text()), self.scenes[0],
                        self.characters, self.style_edit.toPlainText().strip(), self.renderer_framing()[1],
                    )
                except (OSError, ValueError):
                    pass
            if opening:
                dimensions = QImageReader(str(opening)).size()
                if dimensions.isValid() and dimensions.height() > 0:
                    ratio = Fraction(dimensions.width(), dimensions.height())
        ratio = ratio if ratio and ratio > 0 else Fraction(16, 9)
        return max(2, round(640 * min(1, ratio)) * 2), max(2, round(640 / max(1, ratio)) * 2)

    def update_title_caption_preview(self, *_args):
        """Render the current caption with the selected font, alignment, and output aspect ratio."""
        if self.tabs.currentWidget() is not self.render_tab or not self.still_title_preview.path:
            return
        self.still_title_preview.set_caption(
            self.title_caption_edit.toPlainText(), self.subtitle_font_combo.currentFont().family(),
            self.subtitle_size_spin.value(), self.title_alignment_combo.currentData(), self.title_preview_frame_size(),
        )

    def tab_changed(self, index):
        """Start the selected scene on entry and release its file on exit."""
        page = self.tabs.widget(index)
        if page is self.player_tab:
            if not page.isEnabled():
                self.player_status.setText("Preview is available when the current job finishes.")
                return
            with QSignalBlocker(self.player_scene):
                self.player_scene.clear()
                for scene in self.scenes:
                    self.player_scene.addItem(f"Scene {scene.number} — {scene.duration_seconds}s")
                self.player_scene.setCurrentIndex(self.scene_list.currentRow())
            if not self.ready_scene_paths and any(self.scene_renderer(scene).chained(scene) for scene in self.scenes):
                self.scan_existing_scene_clips(log_results=False)
            self.preview_selected_scene()
            return
        self.release_scene_preview()
        if page is self.preview_tab and page.isEnabled():
            with QSignalBlocker(self.preview_scene):
                self.preview_scene.clear()
                for scene in self.scenes:
                    self.preview_scene.addItem(f"Scene {scene.number} — {scene.duration_seconds}s")
                self.preview_scene.setCurrentIndex(self.scene_list.currentRow())
            self.scan_existing_scene_clips(log_results=False)
            self.preview_scene_inputs()
        else:
            self.input_preview.clear()
        if page is self.render_tab:
            self.update_title_controls()

    def title_preview_path(self):
        """Return the currently selected title file for preview."""
        source = self.title_source_combo.currentData()
        if source == "image":
            path = self.title_image_path()
        elif source in ("generate", "generate_image"):
            path = self.rendered_title_edit.text().strip()
        else:
            return None
        return Path(path).expanduser() if path else None

    def preview_title_card(self):
        """Open the still or video in the desktop's default media viewer."""
        path = self.title_preview_path()
        if not path or not path.is_file():
            self.update_title_controls()
            QMessageBox.warning(self, "Title file unavailable", "The title card file is missing.")
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
            QMessageBox.warning(self, "Could not preview title", f"Could not open:\n{path}")

    def generate_title_image(self):
        """Prepare the selected generated still from the Render tab."""
        if self.title_source() != "generate_image" or any(
            thread is not None for thread in (self.thread, self.title_thread, self.music_thread, self.cost_thread)
        ):
            return
        self.pending_title_document = None
        try:
            slug = project_slug(self.project_name_edit.text())
            path, request = self.title_still_request(self.project_paths(), slug)
            asset = TitleAsset(path, self.title_card_seconds(), request)
        except (OSError, RuntimeError, ValueError) as exc:
            self.title_preparation_failed(str(exc))
            return
        self.prepare_title_asset(asset)

    def title_image_path(self):
        """Return the title image only when the still-image source is selected."""
        return self.title_image_edit.text().strip() if self.title_source_combo.currentData() == "image" else ""

    def title_source(self):
        """Resolve a still title with no selected file to image generation."""
        source = self.title_source_combo.currentData()
        return "generate_image" if source == "image" and not self.title_image_path() else source

    def title_card_seconds(self):
        """Return the title duration to use as the soundtrack and subtitle offset."""
        source = self.title_source_combo.currentData()
        if source == "generate":
            return self.title_video.selection()[2] or 0
        return self.title_duration_spin.value() if source in ("image", "generate_image") else 0

    def title_still_request(self, paths, slug):
        """Build the title image request when the enabled still has no input file."""
        if self.title_source() != "generate_image":
            return None
        return self._generated_title_still_request(paths, slug)

    def _generated_title_still_request(self, paths, slug):
        prompt = self.style_edit.toPlainText().strip()
        if not prompt:
            raise ValueError("Enter an overall video style to use as the title image prompt.")
        _, model = self.title_image_model.selection()
        if model is None:
            raise ValueError("Refresh Models and choose an available title image model.")
        _, aspect_ratio = self.renderer_framing()
        return project_image_request(paths, f"{slug}-generated-title-image", prompt, aspect_ratio, image_model=model)

    def title_video_request(self):
        """Build a text-to-video title request that uses the project's overall video style."""
        if self.title_source_combo.currentData() != "generate":
            return None
        model_id, option, duration = self.title_video.selection()
        if not option or duration not in supported_scene_durations(option):
            raise ValueError("Choose a current text-to-video title model and duration on the Render tab.")
        prompt = self.style_edit.toPlainText().strip()
        if not prompt:
            raise ValueError("Enter an overall video style to use as the title video prompt.")
        validate_project_video_prompt(option, prompt, "Title video")
        resolution, aspect_ratio = self.renderer_framing()
        request = {"model": model_id, "duration": f"{duration}s", "prompt": prompt}
        for key, preferred, supported in (
            ("resolution", resolution, option.resolutions),
            ("aspect_ratio", aspect_ratio, option.aspect_ratios),
        ):
            if supported:
                request[key] = preferred if preferred in supported else supported[0]
        return request

    def import_lyrics(self):
        """Load plain text or Markdown lyrics into the lyrics editor."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Lyrics", self.output_dir_edit.text(), f"{LYRICS_FILE_FILTER};;All files (*)"
        )
        if not path:
            return
        try:
            self.lyrics_edit.setPlainText(read_lyrics_file(path))
        except Exception as exc:
            QMessageBox.critical(self, "Could not import lyrics", str(exc))

    def import_srt(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import SRT", self.output_dir_edit.text(), "SubRip subtitles (*.srt)"
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
            cues = parse_srt(text)
            validate_cues(cues)
            paths = self.prepare_project_assets()
            destination = paths.metadata / f"{project_slug(self.project_name_edit.text())}.srt"
            destination.write_text(format_srt(cues), encoding="utf-8")
            self.srt_path_edit.setText(str(destination))
            self.srt_offset_seconds = 0
            self.srt_edit.setPlainText(format_srt(cues))
        except Exception as exc:
            QMessageBox.critical(self, "Could not import SRT", str(exc))

    def export_srt(self):
        """Validate the edited subtitles and write them to an SRT file."""
        try:
            cues = parse_srt(self.srt_edit.toPlainText())
            if not cues:
                raise ValueError("There are no subtitle cues to export.")
            maximum = (self.audio_seconds or sum(scene.duration_seconds for scene in self.scenes)) + self.title_card_seconds()
            validate_cues(cues, maximum or None)
            paths = self.prepare_project_assets()
            default = paths.metadata / f"{project_slug(self.project_name_edit.text())}.srt"
        except Exception as exc:
            QMessageBox.warning(self, "Cannot export SRT", str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export SRT", str(default), "SubRip subtitles (*.srt)")
        if path:
            Path(path).write_text(format_srt(cues), encoding="utf-8")
            self.srt_path_edit.setText(str(Path(path).resolve()))
            self.srt_edit.document().setModified(False)
            self.append_log(f"Exported subtitles: {path}")

    def preview_scene_inputs(self):
        """Resolve the selected scene's inputs using the same paths as generation and playback."""
        row = self.scene_list.currentRow()
        enabled = 0 <= row < len(self.scenes)
        self.preview_settings_button.setEnabled(enabled)
        if not enabled:
            self.preview_add_character.setEnabled(False)
            self.preview_remove_character.setEnabled(False)
            self.input_preview.clear()
            self.input_status.setText("Select a scene to preview its images.")
            return
        scene = self.scenes[row]
        renderer = self.scene_renderer(scene)
        chained = renderer.chained(scene)
        source = self.starting_image_edit.text().strip() if self.uses_image_model() else ""
        opening = Path(source).expanduser() if source else None
        previous = None
        clip = None
        self.input_status.setText(self._preview_summary(scene))
        try:
            if chained:
                clip = self.ready_scene_paths.get(scene.number)
                if row:
                    previous = self.ready_scene_paths.get(self.scenes[row - 1].number)
                if opening is None and self.uses_image_model():
                    path = self.project_opening_path(self.scene_renderer(self.scenes[0]).aspect_ratio)
                    if path and usable_project_image(path):
                        opening = path
            else:
                clip = self.independent_scene_path(scene.number)
        except (ValueError, OSError) as exc:
            self.input_status.setText(f"{self.input_status.text()}\n{exc}")
        selected = {character.selection_key: character for character in self.characters}
        available = self._available_preview_characters(scene)
        self.preview_add_character.setEnabled(bool(available))
        self.preview_add_character.setToolTip(
            "Choose a character for this scene." if available else "No more characters are available for this scene."
        )
        self.preview_remove_character.setEnabled(bool(scene.character_names))
        self.input_preview.show_scene(
            clip=clip, opening=opening, previous=previous, chained=chained, first_scene=row == 0,
            title=self.title_preview_path(),
            characters=[selected[name] for name in scene.character_names if name in selected],
            reference_model=renderer.model_id if renderer.kind == "reference" else "",
        )

    def _preview_summary(self, scene):
        renderer = self.scene_renderer(scene)
        option, kind = renderer.option, renderer.kind
        fields = [renderer.model_id or "Select a model", MODEL_KIND_LABELS.get(kind, ""),
                  f"{scene.duration_seconds}s", renderer.resolution, renderer.aspect_ratio]
        reusable = scene.number in self.ready_scene_paths
        if reusable:
            fields.append("Saved clip will be reused")
        if kind == "reference":
            if renderer.frame_reference(scene):
                fields.append("Previous frame is a visual guide")
            elif renderer.chained(scene):
                fields.append("Previous frame + character references")
            count = self._reference_count(scene)
            limit = reference_limit(option) if option else 0
            label = "Elements" if uses_character_elements(renderer.model_id) else "Reference images"
            fields.append(f"{label} {count} / {limit}" if limit else f"{label} {count}")
            if not reusable and limit and count > limit:
                fields.append("Over the model limit. Remove a character or choose another model.")
            elif not reusable and count == int(renderer.frame_reference(scene)):
                fields.append("Select a character with an image for a new clip")
        if scene.character_names:
            labels = {character.selection_key: character.display_name for character in self.characters}
            fields.append("Cast " + ", ".join(labels.get(key, f"{key} (missing)") for key in scene.character_names))
        if not option:
            fields.append("Refresh Models to check availability")
        return " · ".join(field for field in fields if field)

    def _reference_count(self, scene):
        count = sum(bool(character.reference_views) for character in self.characters
                    if character.selection_key in scene.character_names)
        return count + int(self.scene_renderer(scene).frame_reference(scene))

    def _available_preview_characters(self, scene):
        renderer = self.scene_renderer(scene)
        limit = reference_limit(renderer.option) if renderer.option and renderer.kind == "reference" else 0
        full = limit > 0 and self._reference_count(scene) >= limit
        return [character for character in self.characters
                if character.selection_key not in scene.character_names and not (full and character.reference_views)]

    def add_preview_character(self):
        """Add an available library character to the current scene within the model's image limit."""
        scene = self.scenes[self.current_scene_index]
        choices = {character.display_name: character.selection_key
                   for character in self._available_preview_characters(scene)}
        if not choices:
            return
        name, accepted = QInputDialog.getItem(self, "Add Character", "Character", list(choices), editable=False)
        if accepted:
            self._set_preview_characters([*scene.character_names, choices[name]])

    def remove_preview_character(self):
        """Remove a selection from this scene while keeping its library record."""
        scene = self.scenes[self.current_scene_index]
        labels = {character.selection_key: character.display_name for character in self.characters}
        choices = {labels.get(key, f"{key} (missing)"): key for key in scene.character_names}
        if not choices:
            return
        name, accepted = QInputDialog.getItem(self, "Remove Character", "Character", list(choices), editable=False)
        if accepted:
            self._set_preview_characters([key for key in scene.character_names if key != choices[name]])

    def _set_preview_characters(self, selected):
        self.populate_scene_characters(selected)
        self.scene_editor_changed()
        self.scan_existing_scene_clips(log_results=False)
        self.preview_scene_inputs()

    def show_render_settings(self):
        """Inspect the selected scene's planned prompt and output settings without submitting a job."""
        scene = self.scenes[self.current_scene_index]
        renderer = self.scene_renderer(scene)
        option, kind = renderer.option, renderer.kind
        description = project_scene_prompt(self.style_edit.toPlainText(), scene, self.characters,
                                           renderer.model_id, kind)
        prompt = description
        if option:
            segment = video.Segment(scene.number, scene.duration_seconds, description)
            try:
                prompt = project_render_prompt(
                    option, segment, image_mode=renderer.uses_start_frame(scene),
                    has_source=renderer.uses_start_frame(scene),
                    reference_count=self._reference_count(scene) if kind == "reference" else 0,
                )
            except ValueError as exc:
                prompt = f"{exc}\n\n{description}"

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Render Settings · Scene {scene.number}")
        dialog.resize(840, 620)
        layout = QVBoxLayout(dialog)
        summary = QLabel(self._preview_summary(scene))
        summary.setTextFormat(Qt.PlainText)
        summary.setWordWrap(True)
        layout.addWidget(summary)
        form = QFormLayout()
        audio = self.audio_edit.text().strip()
        sound = Path(audio).name if audio else "No soundtrack"
        sound += " · " + ("Mute clip audio" if self.remove_audio_checkbox.isChecked() else "Keep clip audio")
        title = self.title_card_seconds()
        subtitles = "Burn into video" if self.burn_subtitles_checkbox.isChecked() else "Off"
        output = Path(self.output_dir_edit.text()) / "video" / "output"
        try:
            output /= f"{project_slug(self.project_name_edit.text())}.mp4"
        except ValueError as exc:
            output = str(exc)
        for label, value in (("Audio", sound), ("Title", f"{title:g}s" if title else "Off"),
                             ("Subtitles", subtitles), ("Output", str(output))):
            field = QLabel(value)
            field.setTextFormat(Qt.PlainText)
            field.setWordWrap(True)
            form.addRow(label, field)
        layout.addLayout(form)
        layout.addWidget(QLabel("Scene prompt for a new clip"))
        text = QPlainTextEdit(prompt)
        text.setReadOnly(True)
        layout.addWidget(text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def independent_scene_path(self, scene_number):
        """Find an independent clip using the current model and framing."""
        scene = self.scenes[scene_number - 1]
        return scene_clip_path(self.project_paths(), project_slug(self.project_name_edit.text()),
                               scene_number, self.scene_renderer(scene).cache_framing)

    def preview_selected_scene(self):
        """Play the current scene's local clip or explain its absence in the player."""
        self.release_scene_preview()
        row = self.scene_list.currentRow()
        if row < 0 or row >= len(self.scenes):
            self.player_status.setText("Select a scene to preview.")
            return
        scene_number = self.scenes[row].number
        if self.scene_renderer(self.scenes[row]).chained(self.scenes[row]):
            clip = self.ready_scene_paths.get(scene_number)
        else:
            try:
                clip = self.independent_scene_path(scene_number)
            except ValueError as exc:
                self.player_status.setText(str(exc))
                return
        if clip is None or not clip.is_file():
            self.player_status.setText("No clip for this scene. Generate the scene to preview it.")
            return
        self.stop_soundtrack()
        self.player_status.setText(clip.name)
        self.preview_player.setSource(QUrl.fromLocalFile(str(clip)))
        self.update_player_controls()
        self.preview_player.play()

    def release_scene_preview(self):
        """Stop playback and discard the previous scene's frame and controls."""
        self.preview_player.stop()
        self.preview_player.setSource(QUrl())
        self.player_status.clear()
        self.update_player_controls()
        self.update_player_time()

    def toggle_scene_playback(self):
        """Pause a playing clip or resume it from the current position."""
        if self.preview_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.preview_player.pause()
        else:
            self.stop_soundtrack()
            self.preview_player.play()

    def update_player_controls(self):
        """Reflect playback and seeking availability in the transport controls."""
        loaded = not self.preview_player.source().isEmpty()
        playing = self.preview_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.player_play.setText("Pause" if playing else "Play")
        self.player_play.setEnabled(loaded)
        self.player_stop.setEnabled(loaded)
        self.player_seek.setEnabled(loaded and self.preview_player.isSeekable())

    def update_player_time(self):
        """Show the clip's elapsed and total time without seeking on position updates."""
        position = self.preview_player.position()
        duration = self.preview_player.duration()
        with QSignalBlocker(self.player_seek):
            self.player_seek.setMaximum(duration)
            if not self.player_seek.isSliderDown():
                self.player_seek.setValue(position)
        start = QTime(0, 0).addMSecs(position).toString("mm:ss")
        end = QTime(0, 0).addMSecs(duration).toString("mm:ss")
        self.player_time.setText(f"{start} / {end}")

    def scene_playback_error(self, error, message):
        """Keep an unreadable clip from leaving stale video or enabled controls."""
        if error != QMediaPlayer.Error.NoError and not self.preview_player.source().isEmpty():
            self.release_scene_preview()
            self.player_status.setText(f"Cannot play this clip. {message}")

    def start_music_preparation(self, mode):
        if any(thread is not None for thread in (self.music_thread, self.thread, self.title_thread)):
            return
        try:
            paths = self.prepare_project_assets()
            slug = project_slug(self.project_name_edit.text())
            audio_path = Path(self.audio_edit.text())
            if not audio_path.is_file():
                raise FileNotFoundError("Choose a valid soundtrack first.")
            vocal_path = self.vocal_edit.text().strip()
            srt_path = self.project_subtitle_path(paths, slug)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot prepare music", str(exc))
            return
        self.music_thread = QThread(self)
        self.music_worker = MusicPreparationWorker(
            mode,
            audio_path,
            vocal_path,
            paths.audio,
            paths.temporary,
            srt_path,
            self.lyrics_edit.toPlainText(),
            self.whisper_model_combo.currentText(),
            self.title_card_seconds(),
        )
        self.music_worker.moveToThread(self.music_thread)
        self.music_thread.started.connect(self.music_worker.run)
        self.music_worker.progress.connect(self.append_log)
        self.music_worker.finished.connect(self.music_preparation_finished)
        self.music_worker.failed.connect(self.music_preparation_failed)
        self.music_worker.cancelled.connect(self.music_preparation_cancelled)
        self.music_worker.finished.connect(self.music_thread.quit)
        self.music_worker.failed.connect(self.music_thread.quit)
        self.music_worker.cancelled.connect(self.music_thread.quit)
        self.music_thread.finished.connect(self.clear_music_worker)
        self.set_generating(True)
        self.append_log("Starting vocal preparation..." if mode == "vocals" else "Starting subtitle preparation...")
        self.music_thread.start()

    @Slot(str, str, str)
    def music_preparation_finished(self, vocal_path, srt_path, transcript):
        """Load a prepared stem or subtitle file and record a generated SRT immediately."""
        self.vocal_edit.setText(vocal_path)
        if transcript and not self.lyrics_edit.toPlainText().strip():
            self.lyrics_edit.setPlainText(transcript)
        if srt_path:
            self.srt_offset_seconds = self.music_worker.subtitle_offset
            self.srt_path_edit.setText(srt_path)
            self.srt_edit.setPlainText(Path(srt_path).read_text(encoding="utf-8"))
            self.append_log(f"Created subtitles: {srt_path}")
            self.record_generated_srt(srt_path)
        else:
            self.append_log(f"Created vocal stem: {vocal_path}")

    def record_generated_srt(self, srt_path):
        """Update just the SRT reference in the saved project after generation."""
        project_file = self.current_project_file
        if project_file is None:
            return
        try:
            data = json.loads(project_file.read_text(encoding="utf-8"))
            root = project_document_root(project_file, data)
            relative_to = root if int(data.get("version", 1)) >= 2 else project_file.parent
            stored = stored_project_path(srt_path, relative_to)
            music = data.get("music_video")
            if not isinstance(music, dict):
                music = data["music_video"] = {}
            previous = music.copy()
            music["srt_path"] = stored
            if self.srt_offset_seconds:
                music["srt_offset_seconds"] = self.srt_offset_seconds
            else:
                music.pop("srt_offset_seconds", None)
            if music != previous:
                save_project(project_file, data)
            saved = self.saved_project_data["music_video"]
            saved["srt_path"] = stored_project_path(srt_path, root)
            if self.srt_offset_seconds:
                saved["srt_offset_seconds"] = self.srt_offset_seconds
            else:
                saved.pop("srt_offset_seconds", None)
        except (OSError, ValueError, TypeError) as exc:
            self.append_log(f"Subtitles were saved, but the project could not record their path: {exc}")

    def open_vocals_in_audacity(self):
        """Open the current vocal stem in an independent Audacity process."""
        path = Path(self.vocal_edit.text()).expanduser()
        if path.suffix.lower() != ".wav" or not path.is_file():
            QMessageBox.warning(self, "Vocal stem unavailable", "Extract a vocal stem or restore its WAV file first.")
            return
        command = audacity_command()
        if not command:
            QMessageBox.information(self, "Audacity unavailable", "Install Audacity to open the vocal stem from here.")
            return
        program, *arguments = command
        started, _ = QProcess.startDetached(program, [*arguments, str(path.absolute())])
        if not started:
            QMessageBox.warning(self, "Could not open Audacity", "Audacity could not be started.")

    def music_preparation_failed(self, message):
        self.append_log("FAILED: " + message)
        QMessageBox.critical(self, "Music preparation failed", message)

    def music_preparation_cancelled(self, message):
        self.append_log(message)

    def clear_music_worker(self):
        if self.music_worker:
            self.music_worker.deleteLater()
        if self.music_thread:
            self.music_thread.deleteLater()
        self.music_worker = None
        self.music_thread = None
        self.set_generating(False)

    def plan_scene_prompts(self):
        """Request a fresh prompt for every scene in the current queue."""
        if self.thread or self.music_thread or self.title_thread or self.cost_is_manual or self.model_thread:
            return
        srt = self.srt_edit.toPlainText().strip()
        if not srt and self.lyrics_edit.toPlainText().strip():
            self.tabs.setCurrentWidget(self.music_tab)
            QMessageBox.information(self, "Plan Scene Prompts",
                                    "Import an SRT or use Transcribe / Align SRT in Music & Subtitles first.")
            return
        if not self.scenes:
            QMessageBox.information(self, "Plan Scene Prompts", "Add scenes or choose Rebuild from Audio first.")
            return
        self.commit_scene_editor()
        dialog = ScenePlanningDialog(self, self.scenes, self.planning_brief, bool(srt),
                                     self.srt_offset_seconds, self.title_card_seconds())
        accepted = dialog.exec()
        direction = dialog.brief.toPlainText().strip()
        subtitle_offset = dialog.timing.currentData()
        dialog.deleteLater()
        if not accepted:
            return
        try:
            windows = scene_windows(self.scenes, self.characters, srt, self.audio_seconds,
                                    subtitle_offset=subtitle_offset)
            style = self.style_edit.toPlainText().strip()
            root = self.project_paths().root
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot plan scenes", str(exc))
            return
        if not self.ensure_api_key():
            return
        continuations = [self.scene_renderer(scene).chained(scene) for scene in self.scenes[1:]]
        if any(continuations) and not all(continuations):
            for window, continues in zip(windows[1:], continuations):
                window["continues_previous"] = continues
        operation = partial(plan_video_prompts, windows, self.api_key, overall_style=style, brief=direction,
                            continuous=bool(continuations) and all(continuations),
                            budget=ProjectBudget(root, "Video Project Builder"))
        self.thread = QThread(self)
        self.worker = ScenePlanningWorker(operation, direction, subtitle_offset)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.append_log)
        self.worker.finished.connect(self._apply_scene_prompts)
        self.worker.failed.connect(self.generation_failed)
        self.worker.cancelled.connect(self.generation_cancelled)
        self.worker.finished.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.worker.cancelled.connect(self.thread.quit)
        self.thread.finished.connect(self.clear_worker)
        self.progress.setRange(0, 0)
        self.set_generating(True)
        self.thread.start()

    @Slot(object)
    def _apply_scene_prompts(self, prompts):
        """Apply the complete response to the scene queue and save the project."""
        if self.worker.cancel_event.is_set():
            return
        if prompts.keys() != {scene.number for scene in self.scenes}:
            self.generation_failed("The plan did not cover every scene. Try planning again.")
            return
        updated = [replace(scene, prompt=prompts[scene.number]) for scene in self.scenes]
        try:
            for scene in updated:
                renderer = self.scene_renderer(scene)
                if renderer.option:
                    text = project_scene_prompt(self.style_edit.toPlainText(), scene, self.characters,
                                                renderer.model_id, renderer.kind)
                    validate_project_video_prompt(renderer.option, text, f"Scene {scene.number}")
        except ValueError as exc:
            self.generation_failed(str(exc))
            return
        row = self.current_scene_index
        self.planning_brief = self.worker.brief
        self.srt_offset_seconds = self.worker.subtitle_offset
        self.scenes = updated
        self.scene_plan_id = uuid4().hex
        self.ready_scene_paths.clear()
        self.current_scene_index = -1
        self.refresh_scene_list()
        self.scene_list.setCurrentRow(max(0, row))
        self.append_log(f"Planned {len(prompts)} scene prompts. Review them in Scenes & Characters.")
        self.save_project_dialog()

    def add_scene(self, duration, prompt="", character_names=None):
        self.commit_scene_editor()
        self.scenes.append(Scene(len(self.scenes) + 1, duration, prompt, list(character_names or [])))
        self.refresh_scene_list()
        self.scene_list.setCurrentRow(len(self.scenes) - 1)
        self.schedule_estimate_refresh()

    def add_default_scene(self):
        """Add a scene at the current maximum supported length."""
        durations = self.scene_duration_choices()
        if not durations:
            QMessageBox.warning(self, "Cannot add scene", "Choose a supported maximum segment length.")
            return
        self.add_scene(durations[-1])

    def remove_scene(self):
        row = self.scene_list.currentRow()
        if row < 0 or len(self.scenes) <= 1:
            return
        self.scenes.pop(row)
        self.scenes[0].use_previous_frame = False
        self.ready_scene_paths.clear()
        for index, scene in enumerate(self.scenes, 1):
            scene.number = index
        self.current_scene_index = -1
        self.refresh_scene_list()
        self.scene_list.setCurrentRow(min(row, len(self.scenes) - 1))
        self.schedule_estimate_refresh()

    def rebuild_from_audio(self):
        """Rebuild the scene queue using the soundtrack and current model lengths."""
        path = self.audio_edit.text().strip()
        if not path:
            QMessageBox.information(self, "No audio", "Choose a soundtrack first.")
            return
        try:
            self.audio_seconds = probe_audio_duration(path)
            durations = plan_scene_durations(self.audio_seconds, self.scene_duration_choices())
        except Exception as exc:
            QMessageBox.critical(self, "Could not plan scenes", str(exc))
            return
        self.commit_scene_editor()
        old = self.scenes
        self.scenes = []
        self.ready_scene_paths.clear()
        for index, duration in enumerate(durations, 1):
            previous = old[index - 1] if index <= len(old) else None
            if previous:
                self.scenes.append(replace(previous, duration_seconds=duration))
            else:
                self.scenes.append(Scene(index, duration))
        self.audio_info.setText(
            f"{self.audio_seconds:.2f} seconds → " + ", ".join(f"{value}s" for value in durations)
        )
        self.current_scene_index = -1
        self.refresh_scene_list()
        self.scene_list.setCurrentRow(0)
        self.schedule_estimate_refresh()

    def refresh_scene_list(self):
        self.scene_list.blockSignals(True)
        self.scene_list.clear()
        for scene in self.scenes:
            if scene.number in self.ready_scene_paths:
                marker = "✓"
            else:
                marker = "•" if scene.prompt.strip() else "○"
            self.scene_list.addItem(f"{marker} Scene {scene.number} — {scene.duration_seconds}s")
        self.scene_list.blockSignals(False)

    def clear_scene_file_status(self, *_args):
        """Clear clip checkmarks when their project path may have changed."""
        if not self.ready_scene_paths:
            return
        self.ready_scene_paths.clear()
        if hasattr(self, "scene_list"):
            self.refresh_scene_list_preserving_row()

    def clear_image_scene_status(self, *_args):
        """Clear image scene checkmarks when a render input is edited."""
        if self.uses_image_model():
            self.clear_scene_file_status()

    def project_opening_path(self, aspect_ratio):
        """Resolve the generated opening image path for the current editor settings."""
        if not self.scenes or not self.output_dir_edit.text().strip():
            return None
        try:
            slug = project_slug(self.project_name_edit.text())
        except ValueError:
            return None
        path, _payload = opening_image_request(
            self.project_paths(), slug, self.scenes[0], self.characters,
            self.style_edit.toPlainText().strip(), aspect_ratio,
        )
        return path

    def cached_project_opening_image(self, aspect_ratio):
        """Find the generated first frame for the current editor settings."""
        path = self.project_opening_path(aspect_ratio)
        return cached_opening_image(path) if path else None

    def scan_existing_scene_clips(self, log_results=True):
        """Inventory reusable scene files for the current project."""
        self.commit_scene_editor()
        try:
            slug = project_slug(self.project_name_edit.text())
        except ValueError:
            self.clear_scene_file_status()
            return list(self.scenes)
        output_text = self.output_dir_edit.text().strip()
        if not output_text:
            self.clear_scene_file_status()
            return list(self.scenes)
        paths = self.project_paths()
        renderers = self._scene_renderers()
        prompts = scene_prompts(self.scenes, self.characters, self.style_edit.toPlainText().strip(), renderers)
        source = None
        if self.scenes and self.uses_image_model():
            starting_image = self.starting_image_edit.text().strip()
            try:
                if starting_image:
                    source = starting_image_data_url(starting_image)
                else:
                    source = self.cached_project_opening_image(renderers[self.scenes[0].number].aspect_ratio)
            except (OSError, ValueError):
                source = None
        reusable, missing, invalid = inventory_scene_clips(
            paths, slug, self.scenes, renderers, prompts, source, characters=self.characters
        )
        self.ready_scene_paths = reusable
        self.refresh_scene_list_preserving_row()
        pending = [scene for scene in self.scenes if scene.number not in reusable]
        if log_results:
            detail = f"{len(missing)} missing, {len(invalid)} invalid"
            self.append_log(f"Scene file scan: {len(reusable)} reusable, {len(pending)} need generation ({detail}).")
            for scene, path, exc in invalid:
                self.append_log(f"Scene {scene.number} is not reusable ({path.name}): {exc}")
        return pending

    def scene_changed(self, row):
        """Show the selected scene and its duration choices."""
        self.commit_scene_editor()
        self.current_scene_index = row
        enabled = 0 <= row < len(self.scenes)
        self.duration_combo.setEnabled(enabled)
        self.scene_prompt_edit.setEnabled(enabled)
        self.scene_characters.setEnabled(enabled)
        self.scene_model_combo.setEnabled(enabled)
        self._update_scene_models()
        if self.tabs.currentWidget() is self.preview_tab:
            with QSignalBlocker(self.preview_scene):
                self.preview_scene.setCurrentIndex(row)
            self.preview_scene_inputs()
        if self.tabs.currentWidget() is self.player_tab:
            with QSignalBlocker(self.player_scene):
                self.player_scene.setCurrentIndex(row)
            self.preview_selected_scene()
        if not enabled:
            return
        scene = self.scenes[row]
        self.set_scene_duration_choices(scene.duration_seconds)
        self.scene_prompt_edit.blockSignals(True)
        self.scene_prompt_edit.setPlainText(scene.prompt)
        self.scene_prompt_edit.blockSignals(False)
        self.populate_scene_characters(scene.character_names)

    def scene_editor_changed(self, *_args):
        self.commit_scene_editor()
        self.refresh_scene_list_preserving_row()
        self.schedule_estimate_refresh()

    def commit_scene_editor(self):
        """Save scene controls and invalidate affected clip checkmarks."""
        row = self.current_scene_index
        if row < 0 or row >= len(self.scenes):
            return
        scene = self.scenes[row]
        duration = self.duration_combo.currentData() or scene.duration_seconds
        prompt = self.scene_prompt_edit.toPlainText().strip()
        characters = [
            self.scene_characters.item(index).data(Qt.UserRole)
            for index in range(self.scene_characters.count())
            if self.scene_characters.item(index).checkState() == Qt.Checked
        ]
        if duration != scene.duration_seconds or (
                self.scene_renderer(scene).chained(scene)
                and (prompt, characters) != (scene.prompt, scene.character_names)):
            self._invalidate_scene_chain(row)
        scene.duration_seconds = duration
        scene.prompt = prompt
        scene.character_names = characters

    def _invalidate_scene_chain(self, row):
        self.ready_scene_paths.pop(self.scenes[row].number, None)
        for successor in self.scenes[row + 1:]:
            if not self.scene_renderer(successor).chained(successor):
                break
            self.ready_scene_paths.pop(successor.number, None)

    def refresh_scene_list_preserving_row(self):
        row = self.current_scene_index
        self.refresh_scene_list()
        if row >= 0:
            self.scene_list.blockSignals(True)
            self.scene_list.setCurrentRow(row)
            self.scene_list.blockSignals(False)

    def populate_scene_characters(self, selected):
        """Display scoped selections and retain names whose references are missing."""
        self.scene_characters.blockSignals(True)
        self.scene_characters.clear()
        known = {character.selection_key: character for character in self.characters}
        for key in dict.fromkeys([*known, *selected]):
            character = known.get(key)
            item = QListWidgetItem(character.display_name if character else f"{key} (missing)")
            item.setData(Qt.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if key in selected else Qt.Unchecked)
            self.scene_characters.addItem(item)
        self.scene_characters.blockSignals(False)

    def reload_characters(self):
        """Refresh the shared and project character libraries and scene status."""
        try:
            characters = load_characters()
            if self.current_project_file:
                characters = load_project_characters(self.project_paths(), characters)
            self.characters = characters
        except Exception as exc:
            QMessageBox.critical(self, "Character library error", str(exc))
            self.characters = []
        self.character_list.clear()
        for character in self.characters:
            path = character.image_path
            name = mediaman.parse(path)[2] if mediaman.remote(path) else Path(path).name
            suffix = f" — {name}" if name else ""
            self.character_list.addItem(character.display_name + suffix)
        selected = self.scenes[self.current_scene_index].character_names if 0 <= self.current_scene_index < len(self.scenes) else []
        self.populate_scene_characters(selected)
        self.clear_image_scene_status()
        self.schedule_estimate_refresh()

    def open_character_editor(self):
        """Launch the standalone editor with this project's library available."""
        args = [str(Path(__file__).with_name("venice-ai-character-editor.py"))]
        if self.current_project_file:
            args.append(str(self.current_project_file))
        QProcess.startDetached(sys.executable, args)

    def new_character(self):
        """Create a shared or project-local character and import its selected image."""
        dialog = CharacterDialog(self, project_available=self.current_project_file is not None)
        if dialog.exec() == QDialog.Accepted and self.save_character_library(None, dialog.character()):
            self.reload_characters()

    def edit_character(self):
        """Save revised details and update the current project's scene selections."""
        row = self.character_list.currentRow()
        if row < 0:
            return
        original = self.characters[row]
        dialog = CharacterDialog(self, original)
        if dialog.exec() != QDialog.Accepted:
            return
        updated = dialog.character()
        if not self.save_character_library(original, updated):
            return
        for scene in self.scenes:
            scene.character_names = [updated.selection_key if name == original.selection_key else name
                                     for name in scene.character_names]
        self.reload_characters()

    def delete_character(self):
        """Remove one character from its library and the current project's scenes."""
        row = self.character_list.currentRow()
        if row < 0:
            return
        character = self.characters[row]
        if QMessageBox.question(self, "Delete character", f"Delete '{character.display_name}' from its library?") != QMessageBox.Yes:
            return
        if not self.save_character_library(character, None):
            return
        for scene in self.scenes:
            scene.character_names = [name for name in scene.character_names if name != character.selection_key]
        self.reload_characters()

    def save_character_library(self, original, updated):
        """Save one change in the appropriate library and report conflicts."""
        try:
            character = updated if updated is not None else original
            path = self.project_paths().character_library if character.scope == "project" else CHARACTERS_PATH
            update_character(original, updated, path)
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.critical(self, "Character library error", str(exc))
            return False
        return True

    def load_models(self, parent=None):
        """Start a background refresh of the available Venice models."""
        if self.model_thread is not None or not self.ensure_api_key(parent):
            return
        self.model_thread = QThread(self)
        self.model_worker = ProjectModelsWorker(self.api_key)
        self.model_worker.moveToThread(self.model_thread)
        self.model_thread.started.connect(self.model_worker.run)
        self.model_worker.finished.connect(self.models_loaded)
        self.model_worker.failed.connect(self.models_failed)
        self.model_worker.image_models_ready.connect(self.image_models_loaded)
        self.model_worker.image_models_failed.connect(self.image_models_failed)
        self.model_worker.finished.connect(self.model_thread.quit)
        self.model_worker.failed.connect(self.model_thread.quit)
        self.model_thread.finished.connect(self.clear_model_worker)
        self._update_project_actions()
        if self.setup_wizard is not None:
            self.setup_wizard.set_loading(True)
        self.model_thread.start()

    def scene_renderer(self, scene):
        """Resolve a saved override or the project default, including offline clip lookup."""
        if scene.renderer:
            settings = scene.renderer
            model_id = settings["model_id"]
            kind = settings["kind"]
            option = next((model for model, mode in self.live_models
                           if model.model_id == model_id and mode == kind), None)
            resolution = settings.get("resolution")
            ratio = settings.get("aspect_ratio")
            cache = independent_scene_cache_key(model_id, resolution, ratio, settings, self.scene_plan_id)
            durations = supported_scene_durations(option) if option else ()
        else:
            model_data = self.model_combo.currentData()
            option, kind = model_data if model_data else (None, self.saved_model_kind)
            model_id = self.current_model_id()
            resolution, ratio = self.renderer_framing()
            cache = self.independent_scene_framing()
            durations = self.scene_duration_choices()
        return SceneRenderer(model_id, kind, resolution, ratio, cache, option, durations)

    def _scene_renderers(self):
        return {scene.number: self.scene_renderer(scene) for scene in self.scenes}

    def _update_scene_models(self):
        row = self.current_scene_index
        saved = self.scenes[row].renderer if 0 <= row < len(self.scenes) else None
        with QSignalBlocker(self.scene_model_combo):
            self.scene_model_combo.clear()
            self.scene_model_combo.addItem(f"Project default · {self.current_model_id()}", "")
            for option, kind in self.live_models:
                self.scene_model_combo.addItem(f"{option.label} [{MODEL_KIND_LABELS[kind]}]", option.model_id)
            if saved:
                model_id = saved["model_id"]
                if self.scene_model_combo.findData(model_id) < 0:
                    self.scene_model_combo.addItem(f"{model_id} (saved)", model_id)
                self.scene_model_combo.setCurrentIndex(self.scene_model_combo.findData(model_id))
        self._update_previous_frame()

    def _update_previous_frame(self):
        row = self.current_scene_index
        scene = self.scenes[row] if 0 <= row < len(self.scenes) else None
        renderer = self.scene_renderer(scene) if scene else None
        available = bool(row > 0 and renderer and renderer.supports_reference_frame)
        visual_guide = bool(renderer and is_wan_reference_model(renderer.model_id))
        self.use_previous_frame.setText("Use previous frame as reference" if visual_guide else "Use previous frame")
        self.use_previous_frame.setToolTip(
            "Wan uses the previous frame as @Image1. For a fixed first frame, select Wan Image-to-video."
            if visual_guide else "Send the preceding clip’s last frame together with this scene’s character references."
        )
        with QSignalBlocker(self.use_previous_frame):
            self.use_previous_frame.setVisible(available or bool(scene and scene.use_previous_frame))
            self.use_previous_frame.setChecked(bool(scene and scene.use_previous_frame))
            self.use_previous_frame.setEnabled(available or self.use_previous_frame.isChecked())

    def previous_frame_changed(self, checked):
        """Change only this scene's frame dependency and invalidate its dependent clips."""
        row = self.current_scene_index
        if not 0 <= row < len(self.scenes):
            return
        self.scenes[row].use_previous_frame = checked
        self._invalidate_scene_chain(row)
        self._update_previous_frame()
        self.refresh_scene_list_preserving_row()
        self.schedule_estimate_refresh()

    def scene_model_changed(self):
        """Save the selected model and choose a supported duration for this scene alone."""
        row = self.current_scene_index
        if not 0 <= row < len(self.scenes):
            return
        scene = self.scenes[row]
        model_id = self.scene_model_combo.currentData()
        if not model_id:
            scene.renderer = None
        else:
            option, kind = next((model, mode) for model, mode in self.live_models if model.model_id == model_id)
            resolution, ratio = self.renderer_framing()
            if resolution not in option.resolutions:
                resolution = "1080p" if "1080p" in option.resolutions else next(iter(option.resolutions), None)
            if ratio not in option.aspect_ratios:
                ratio = "auto" if "auto" in option.aspect_ratios else next(iter(option.aspect_ratios), None)
            scene.renderer = {"model_id": model_id, "kind": kind, "resolution": resolution, "aspect_ratio": ratio}
        renderer = self.scene_renderer(scene)
        if not renderer.supports_reference_frame:
            scene.use_previous_frame = False
        self._update_previous_frame()
        durations = renderer.durations
        if durations and scene.duration_seconds not in durations:
            scene.duration_seconds = durations[-1]
        self.set_scene_duration_choices(scene.duration_seconds)
        self._invalidate_scene_chain(row)
        self.project_form.setRowVisible(self.starting_image_row, self.uses_image_model())
        self.refresh_scene_list_preserving_row()
        self.schedule_estimate_refresh()

    def uses_image_model(self):
        """Return whether the opening scene takes a starting frame."""
        if self.scenes and self.scenes[0].renderer:
            return self.scenes[0].renderer["kind"] == "image"
        model_data = self.model_combo.currentData()
        return (model_data[1] if model_data else self.saved_model_kind) == "image"

    def scene_duration_choices(self):
        """Return supported lengths for new scenes and soundtrack planning."""
        model_data = self.model_combo.currentData()
        maximum = self.renderer_options.settings()["max_scene_seconds"]
        if model_data:
            durations = supported_scene_durations(model_data[0])
        else:
            durations = (maximum,) if maximum else TAIL_DURATIONS
        return tuple(value for value in durations if maximum is None or value <= maximum)

    def set_scene_duration_choices(self, selected_duration):
        """Refresh the duration menu while retaining the scene's saved duration."""
        self.duration_combo.blockSignals(True)
        self.duration_combo.clear()
        row = self.current_scene_index
        durations = (self.scene_renderer(self.scenes[row]).durations if 0 <= row < len(self.scenes)
                     else self.scene_duration_choices())
        for seconds in reversed(durations):
            self.duration_combo.addItem(f"{seconds} seconds", seconds)
        if selected_duration not in durations:
            self.duration_combo.addItem(f"{selected_duration} seconds (unsupported)", selected_duration)
        self.duration_combo.setCurrentIndex(self.duration_combo.findData(selected_duration))
        self.duration_combo.blockSignals(False)

    def model_changed(self, *_args):
        """Show the selected model's visual input requirements and update durations."""
        model_data = self.model_combo.currentData()
        self.renderer_options.set_model(model_data[0] if model_data else None, self.render_settings)
        kind = model_data[1] if model_data else self.saved_model_kind
        self._update_scene_models()
        self.project_form.setRowVisible(self.reference_note, kind == "reference")
        self.project_form.setRowVisible(self.starting_image_row, self.uses_image_model())
        if 0 <= self.current_scene_index < len(self.scenes):
            self.set_scene_duration_choices(self.scenes[self.current_scene_index].duration_seconds)
        if self.thread is None:
            self.clear_scene_file_status()
        if hasattr(self, "preview_tab") and self.tabs.currentWidget() is self.preview_tab:
            self.scan_existing_scene_clips(log_results=False)
            self.preview_scene_inputs()
        self.schedule_estimate_refresh()

    def model_selected(self):
        """Use a different model's defaults when choosing it in the editor."""
        model_data = self.model_combo.currentData()
        self.saved_model_kind = model_data[1] if model_data else ""
        for scene in self.scenes:
            if not scene.renderer and scene.use_previous_frame and not self.scene_renderer(scene).supports_reference_frame:
                scene.use_previous_frame = False
        if self.render_settings is not None:
            self.renderer_options.set_model(model_data[0] if model_data else None)
            self.render_settings = self.renderer_options.settings()
        self.model_changed()

    def renderer_options_changed(self):
        """Store explicit renderer settings and refresh available scene durations."""
        self.render_settings = self.renderer_options.settings()
        self.model_changed()

    def renderer_framing(self):
        """Return the selected resolution and aspect ratio for quotes and rendering."""
        settings = self.renderer_options.settings()
        return settings["resolution"], settings["aspect_ratio"]

    def independent_scene_framing(self):
        """Return the model and framing used to find configured independent scene clips."""
        return independent_scene_cache_key(
            self.current_model_id(), *self.renderer_framing(), self.render_settings, self.scene_plan_id,
        )

    def current_model_id(self):
        """Return the live model ID or the saved ID awaiting refresh."""
        model_data = self.model_combo.currentData()
        return model_data[0].model_id if model_data else self.model_combo.currentText()

    def select_project_model(self, model_id):
        """Restore a saved model, retaining its ID until the catalog loads it."""
        for index in range(self.model_combo.count()):
            model_data = self.model_combo.itemData(index)
            if model_data and model_data[0].model_id == model_id:
                self.model_combo.setCurrentIndex(index)
                return
        if self.model_combo.findText(model_id) < 0:
            self.model_combo.addItem(model_id, None)
        self.model_combo.setCurrentIndex(self.model_combo.findText(model_id))

    def models_loaded(self, options, message):
        """Install refreshed model options and keep the saved selection."""
        self.live_models = options
        self.title_video.set_models(options)
        if self.setup_wizard is not None:
            self.setup_wizard.set_models(options)
        wanted_model = self.current_model_id()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for option, kind in options:
            self.model_combo.addItem(f"{option.label} [{MODEL_KIND_LABELS[kind]}]", (option, kind))
        if wanted_model and (wanted_model != DEFAULT_PROJECT_MODEL or self.current_project_file):
            self.select_project_model(wanted_model)
        self.model_combo.blockSignals(False)
        self.model_changed()
        if self.current_project_file is None and wanted_model == self.saved_project_data["video_model"]:
            self.saved_project_data["video_model"] = self.current_model_id()
        self.append_log(message)
        if self.current_project_file and self.thread is None and self.music_thread is None:
            self.scan_existing_scene_clips()
        self.prepare_loaded_title()

    def image_models_loaded(self, models):
        """Refresh title-image model choices in the editor and any open project wizard."""
        self.live_image_models = models
        self.title_image_model.set_models(models)
        if self.setup_wizard is not None:
            self.setup_wizard.set_image_models(models)
        self.append_log(f"Loaded {len(models)} title image models.")
        self.schedule_estimate_refresh()

    def image_models_failed(self, message):
        """Keep existing choices and report an unsuccessful image catalog refresh."""
        self.append_log("Image model refresh failed: " + message)
        if self.pending_title_document is not None and self.title_source() == "generate_image" \
                and self.title_image_model.selection()[1] is None:
            self.pending_title_document = None
            self.append_log("Refresh the image models before preparing the saved title image.")

    def models_failed(self, message):
        """Display an unsuccessful catalog refresh where it was requested."""
        self.append_log("Model refresh failed: " + message)
        if self.pending_title_document is not None and self.title_source() == "generate" and self.title_thread is None:
            self.pending_title_document = None
            self.append_log("The title video could not be prepared without its model settings.")
        if self.setup_wizard is not None:
            self.setup_wizard.model_note.setText("Could not load models. " + message)
        elif self.isVisible():
            QMessageBox.warning(self, "Could not load models", message)

    def clear_model_worker(self):
        """Release the finished model refresh and reenable its menu action."""
        if self.model_worker:
            self.model_worker.deleteLater()
        if self.model_thread:
            self.model_thread.deleteLater()
        self.model_worker = None
        self.model_thread = None
        self._update_project_actions()
        if self.setup_wizard is not None:
            self.setup_wizard.set_loading(False)
        self.finish_status_close()

    def new_project(self):
        """Open the creation wizard after checking for unsaved edits."""
        if not self._confirm_replace_project():
            return
        fallback = video.VideoModelOption(DEFAULT_PROJECT_MODEL, DEFAULT_PROJECT_MODEL,
                                          durations=tuple(f"{value}s" for value in TAIL_DURATIONS))
        try:
            parent = project_directory(create=True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot create project", str(exc))
            return
        wizard = NewProjectWizard(self, str(parent), fallback, self.create_wizard_project)
        wizard.set_models(self.live_models)
        wizard.set_image_models(self.live_image_models)
        self.setup_wizard = wizard
        wizard.refresh_requested.connect(lambda: self.load_models(parent=wizard))
        wizard.currentIdChanged.connect(lambda _: self._load_wizard_models(wizard))
        wizard.set_loading(self.model_thread is not None)
        try:
            wizard.exec()
        finally:
            self.setup_wizard = None
            wizard.deleteLater()

    def _load_wizard_models(self, wizard):
        if wizard.currentPage() is wizard.renderer_page and self.api_key and (not self.live_models or not self.live_image_models):
            self.load_models(parent=wizard)

    def project_parent(self):
        """Return the suite project directory for the wizard and open dialog."""
        return str(project_directory())

    def create_wizard_project(self, paths, project_file, data, organize_assets):
        """Write the new project and populate the editor."""
        remaining = create_project_document(paths, project_file, data, organize_assets=organize_assets)
        self._apply_project(project_file, data, [Scene.from_dict(item) for item in data["scenes"]])
        self.tabs.setCurrentWidget(self.project_tab)
        if remaining:
            self.append_log("Some originals could not be removed after organizing: " + ", ".join(path.name for path in remaining))

    def _reset_project(self):
        """Reset project data and show the same editor used at startup."""
        self.tabs.setCurrentWidget(self.project_tab)
        self.current_project_file = None
        self.pending_title_document = None
        self.render_settings = None
        self.saved_model_kind = ""
        self.planning_brief = ""
        self.scene_plan_id = ""
        self.srt_offset_seconds = 0
        self.current_scene_index = -1
        self.scenes.clear()
        self.ready_scene_paths.clear()
        self.stop_soundtrack()

        self.project_name_edit.clear()
        self.output_dir_edit.clear()
        self.audio_edit.clear()
        self.audio_seconds = 0.0
        self.audio_info.setText("No audio selected")
        self.remove_audio_checkbox.setChecked(True)
        with QSignalBlocker(self.model_combo):
            self.model_combo.setCurrentIndex(0)
        self.starting_image_edit.clear()
        self.style_edit.clear()

        self.lyrics_edit.clear()
        self.lyrics_path = ""
        self.srt_edit.clear()
        self.vocal_edit.clear()
        self.srt_path_edit.clear()
        self.whisper_model_combo.setCurrentText("small")
        self.title_image_edit.clear()
        self.rendered_title_edit.clear()
        self.title_source_combo.setCurrentIndex(0)
        self.title_video.set_models(self.live_models, model_id="")
        self.title_image_model.set_models(self.live_image_models, model_id=PROJECT_IMAGE_MODEL)
        self.title_duration_spin.setValue(5)
        self.title_caption_edit.clear()
        self.title_alignment_combo.setCurrentIndex(self.title_alignment_combo.findData(DEFAULT_TITLE_ALIGNMENT))
        self.burn_subtitles_checkbox.setChecked(False)
        self.subtitle_font_combo.setCurrentFont(self.subtitle_font_combo.font())
        self.subtitle_size_spin.setValue(22)

        self.log.clear()
        self.progress.setRange(0, 100)
        self.progress.resetFormat()
        self.progress.reset()
        self.model_changed()
        self.add_scene(self.scene_duration_choices()[-1])
        self.project_name_edit.setFocus()
        self.saved_project_data = self.project_payload()
        self._update_project_actions()

    def _confirm_replace_project(self):
        """Give the user a chance to keep unsaved project or subtitle edits."""
        try:
            unchanged = self.project_payload() == self.saved_project_data
        except (OSError, RuntimeError, ValueError):
            unchanged = False
        if unchanged and not self.srt_edit.document().isModified():
            return True
        return QMessageBox.warning(
            self,
            "Unsaved project changes",
            "Discard the changes to the current project?",
            QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Cancel,
        ) == QMessageBox.Discard

    def project_payload(self):
        """Serialize the editable project and its project-relative asset paths."""
        self.commit_scene_editor()
        root = Path(self.output_dir_edit.text()).expanduser().resolve()
        title_source = self.title_source()
        title_model = self.title_video.selection()[0] if title_source == "generate" else ""
        title_image_model = self.title_image_model.selection()[0] if title_source == "generate_image" else ""
        image_path = self.rendered_title_edit.text() if title_source == "generate_image" else self.title_image_path()
        video_path = self.rendered_title_edit.text() if title_source == "generate" else ""
        lyrics_text = self.lyrics_edit.toPlainText()
        lyrics_path = ""
        if lyrics_text.strip():
            lyrics_path = stored_project_path(self.lyrics_path, root) or "metadata/lyrics.txt"

        data = {
            "version": 2,
            "project_name": self.project_name_edit.text().strip(),
            "output_directory": stored_project_path(root, self.current_project_file.parent) if self.current_project_file else ".",
            "audio_path": stored_project_path(self.audio_edit.text(), root),
            "audio_seconds": self.audio_seconds,
            "remove_generated_audio": self.remove_audio_checkbox.isChecked(),
            "video_model": self.current_model_id(),
            "starting_image_path": stored_project_path(self.starting_image_edit.text(), root),
            "overall_style": self.style_edit.toPlainText(),
            "planning_brief": self.planning_brief,
            "scenes": [{key: value for key, value in asdict(scene).items()
                        if value is not None and (key != "use_previous_frame" or value)}
                       for scene in self.scenes],
            "music_video": {
                "lyrics_text": lyrics_text,
                "lyrics_path": lyrics_path,
                "vocals_path": stored_project_path(self.vocal_edit.text(), root),
                "srt_path": stored_project_path(self.srt_path_edit.text(), root),
                "whisper_model": self.whisper_model_combo.currentText(),
                "subtitle_enabled": self.burn_subtitles_checkbox.isChecked(),
                "subtitle_style": {
                    "font_name": self.subtitle_font_combo.currentFont().family(),
                    "font_size": self.subtitle_size_spin.value(),
                },
                "title_source": title_source,
                "title_video_model": title_model,
                "title_image_model": title_image_model,
                "title_image_path": stored_project_path(image_path, root),
                "title_video_path": stored_project_path(video_path, root),
                "title_duration_seconds": self.title_card_seconds() or self.title_duration_spin.value(),
                "title_caption": normalize_caption_text(self.title_caption_edit.toPlainText()),
                "title_caption_alignment": self.title_alignment_combo.currentData(),
            },
        }
        if self.srt_path_edit.text():
            data["music_video"]["srt_offset_seconds"] = self.srt_offset_seconds
        if self.scene_plan_id:
            data["scene_plan_id"] = self.scene_plan_id
        if self.render_settings is not None:
            data["render_settings"] = self.render_settings.copy()
        model_data = self.model_combo.currentData()
        save_kind = self.render_settings is not None or any(scene.renderer for scene in self.scenes)
        kind = model_data[1] if model_data and save_kind else self.saved_model_kind
        if kind:
            data["video_model_kind"] = kind
        return data

    def save_project_dialog(self):
        """Save to the active project file or create one in the shared directory."""
        try:
            project_file = self.current_project_file
            if project_file is None:
                paths, project_file = new_project_paths(project_directory(create=True), self.project_name_edit.text())
                self.output_dir_edit.setText(str(paths.root))
            self.prepare_project_assets()
            payload = self.project_payload()
            save_project(project_file, payload)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot save project", str(exc))
            return
        self.current_project_file = project_file
        self.saved_project_data = payload
        self._update_project_actions()
        self.recent_projects.remember(project_file)
        self.append_log(f"Saved project: {project_file}")

    def review_project_organization(self, project_file, data, *, manual=False):
        """Offer to create missing folders and organize files with per-file choices."""
        paths = ProjectPaths(project_document_root(project_file, data))
        assets = misplaced_project_assets(paths, project_file)
        missing = [directory for directory in paths.resource_directories if not directory.is_dir()]
        # Older renders removed tmp. Its absence alone is normal on open.
        if not paths.temporary.is_dir() and (manual or missing or assets):
            missing.append(paths.temporary)
        if not assets and not missing:
            if manual:
                QMessageBox.information(self, "Organize Project Files", "The project is already organized.")
            return None
        dialog = OrganizeProjectDialog(self, paths, assets, missing)
        if dialog.exec() != QDialog.Accepted:
            return None
        self.stop_soundtrack()
        self.release_scene_preview()
        return organize_project_document(paths, project_file, data, dialog.selected_destinations())

    def report_project_organization(self, moved, remaining):
        """Report completed moves and any retained original files."""
        self.append_log(f"Project directories organized; {len(moved)} file(s) relocated.")
        if remaining:
            names = "\n".join(str(path) for path in remaining)
            QMessageBox.warning(self, "Original files retained", f"Could not remove these originals:\n{names}")

    def organize_current_project(self):
        """Organize the open project's files while retaining unsaved editor changes."""
        if self.current_project_file is None or any(t is not None for t in (self.thread, self.music_thread, self.title_thread)):
            return
        try:
            project_file = self.current_project_file
            data = json.loads(project_file.read_text(encoding="utf-8"))
            paths = ProjectPaths(project_document_root(project_file, data))
            if self.project_paths().root != paths.root:
                raise ValueError("Save the changed project directory before organizing files.")
            result = self.review_project_organization(project_file, data, manual=True)
            if result is None:
                return
            updated, moved, remaining = result
            music = updated.get("music_video", {})
            if not isinstance(music, dict):
                music = {}
            for field in (self.audio_edit, self.starting_image_edit, self.vocal_edit, self.srt_path_edit,
                          self.title_image_edit, self.rendered_title_edit):
                if field.text().strip():
                    destination = moved.get(Path(field.text()).expanduser().resolve())
                    if destination is not None:
                        field.setText(str(destination))
            if self.lyrics_path:
                self.lyrics_path = str(moved.get(Path(self.lyrics_path), self.lyrics_path))
            elif self.lyrics_edit.toPlainText().strip():
                lyrics = music.get("lyrics_path", "")
                if lyrics:
                    self.lyrics_path = resolve_project_path(lyrics, paths.root, project_file, updated.get("version", 1))
            self.saved_project_data = remap_project_assets(self.saved_project_data, paths, project_file, moved)
            if not self.srt_path_edit.text() and not self.srt_edit.toPlainText().strip():
                srt = music.get("srt_path", "")
                if srt:
                    filename = resolve_project_path(srt, paths.root, project_file, updated.get("version", 1))
                    self.srt_path_edit.setText(filename)
                    self.srt_edit.setPlainText(Path(filename).read_text(encoding="utf-8-sig"))
            self.scan_existing_scene_clips()
            self.schedule_estimate_refresh()
            self.report_project_organization(moved, remaining)
        except Exception as exc:
            QMessageBox.warning(self, "Could not organize project", str(exc))

    def load_project_dialog(self):
        """Select a project file using the file dialog."""
        initial = self.project_parent()
        path, _ = QFileDialog.getOpenFileName(self, "Open Video Project", initial, "Video project (*.json)")
        if path:
            self.load_project(path)

    def load_project(self, path):
        """Restore the project at the specified path, its assets, and model selection."""
        try:
            project_file = Path(path).expanduser().resolve()
            data = json.loads(project_file.read_text(encoding="utf-8"))
            scenes = [Scene.from_dict(item) for item in data.get("scenes", [])]
            if not scenes:
                raise ValueError("The project contains no scenes.")
            if self._confirm_replace_project():
                result = None
                try:
                    result = self.review_project_organization(project_file, data)
                except Exception as exc:
                    QMessageBox.warning(self, "Could not organize project", str(exc))
                if result is not None:
                    data, moved, remaining = result
                self._apply_project(project_file, data, scenes)
                if result is not None:
                    self.report_project_organization(moved, remaining)
                self.pending_title_document = data
                if self.api_key and not self.live_models:
                    self.load_models()
                self.prepare_loaded_title()
        except Exception as exc:
            QMessageBox.critical(self, "Could not load project", str(exc))

    def prepare_loaded_title(self):
        """Resolve the active title asset when opening an existing project."""
        if self.pending_title_document is None or self.title_thread is not None:
            return
        source = self.title_source()
        saved_path = self.title_preview_path()
        if source == "none" or (saved_path and TitleAsset(
            saved_path, self.title_card_seconds(), video=source == "generate",
        ).is_ready()):
            self.pending_title_document = None
            return
        waiting_for_model = (source == "generate" and not self.title_video.selection()[1] and not self.live_models
                             or source == "generate_image" and self.title_image_model.selection()[1] is None
                             and not self.live_image_models)
        if waiting_for_model:
            if self.model_thread is not None:
                return
            if self.ensure_api_key():
                self.load_models()
            else:
                self.pending_title_document = None
            return

        try:
            paths = self.project_paths()
            slug = project_slug(self.project_name_edit.text())
            still_request = None if source == "generate" else self._generated_title_still_request(paths, slug)
            asset = project_title_asset(
                paths, slug, "", self.title_card_seconds(), still_request, self.title_video_request(),
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self.title_preparation_failed(str(exc))
            return
        self.prepare_title_asset(asset)

    def prepare_title_asset(self, asset):
        """Reuse a cached title or start the background worker for a missing one."""
        if asset.is_ready():
            self.title_preparation_finished(str(asset.path))
            return
        if not self.ensure_api_key():
            self.pending_title_document = None
            return

        self.title_thread = QThread(self)
        self.title_worker = ProjectTitleWorker(
            self.api_key, asset, budget=ProjectBudget(self.project_paths().root, "Video Project Builder"))
        self.title_worker.moveToThread(self.title_thread)
        self.title_thread.started.connect(self.title_worker.run)
        self.title_worker.progress.connect(self.update_progress)
        self.title_worker.billing_state.connect(self.set_billing_state)
        self.title_worker.seedance_consent_required.connect(self.handle_consent)
        self.title_worker.finished.connect(self.title_preparation_finished)
        self.title_worker.failed.connect(self.title_preparation_failed)
        self.title_worker.cancelled.connect(self.generation_cancelled)
        self.title_worker.finished.connect(self.title_thread.quit)
        self.title_worker.failed.connect(self.title_thread.quit)
        self.title_worker.cancelled.connect(self.title_thread.quit)
        self.title_thread.finished.connect(self.clear_title_worker)
        self.set_generating(True)
        self.title_thread.start()

    @Slot(str)
    def show_rendered_title(self, path):
        """Display the generated title file under its source type."""
        if self.title_source() != "generate":
            self.title_source_combo.setCurrentIndex(self.title_source_combo.findData("generate_image"))
        self.rendered_title_edit.setText(path)
        self.schedule_estimate_refresh()

    @Slot(str)
    def title_preparation_finished(self, path):
        """Show the prepared title and persist it when it was generated on open."""
        original = self.pending_title_document
        self.pending_title_document = None
        self.show_rendered_title(path)
        self.append_log(f"Title ready: {path}")
        if original is None:
            return
        try:
            data = json.loads(self.current_project_file.read_text(encoding="utf-8"))
            if data != original:
                self.append_log("The project file changed on disk. Use Save Project to record the title file.")
                return
            source = self.title_source()
            stored = stored_project_path(path, self.project_paths().root)
            fields = {"title_source": source, "title_image_path": stored if source == "generate_image" else "",
                      "title_video_path": stored if source == "generate" else "",
                      "title_image_model": self.title_image_model.selection()[0] if source == "generate_image" else ""}
            data.setdefault("music_video", {}).update(fields)
            save_project(self.current_project_file, data)
            self.saved_project_data = self.project_payload()
        except (OSError, ValueError) as exc:
            self.append_log(f"Could not save the title path in the project: {exc}")

    @Slot(str)
    def title_preparation_failed(self, message):
        """Keep the loaded project available when the title cannot be prepared."""
        self.pending_title_document = None
        self.append_log(f"Could not prepare the title card: {message}")
        QMessageBox.warning(self, "Could not prepare title card", message)

    def clear_title_worker(self):
        """Release the title worker and return control to the project editor."""
        self.title_worker.deleteLater()
        self.title_thread.deleteLater()
        self.title_worker = None
        self.title_thread = None
        self.pending_title_document = None
        self.billed_generation_active = False
        self.set_generating(False)
        self.refresh_balance()
        if self.rendered_title_edit.text() and self.tabs.currentWidget() is self.status_tab:
            self.tabs.setCurrentWidget(self.render_tab)

    def _apply_project(self, project_file, data, scenes):
        """Populate the editor from either a newly created or an existing document."""
        self.pending_title_document = None
        version = int(data.get("version", 1))
        root = project_document_root(project_file, data)

        def loaded_path(value):
            return resolve_project_path(value, root, project_file, version)

        self.stop_soundtrack()
        if self.tabs.currentWidget() in (self.player_tab, self.preview_tab):
            self.tabs.setCurrentWidget(self.scenes_tab)
        self.log.clear()
        self.progress.setRange(0, 100)
        self.progress.resetFormat()
        self.progress.reset()
        self.ready_scene_paths.clear()
        self.current_scene_index = -1
        self.current_project_file = project_file
        renderer = data.get("render_settings")
        self.render_settings = renderer.copy() if isinstance(renderer, dict) else None
        self.saved_model_kind = str(data.get("video_model_kind", ""))
        self.project_name_edit.setText(str(data.get("project_name", "")))
        self.output_dir_edit.setText(str(root))
        self.audio_edit.setText(loaded_path(data.get("audio_path", "")))
        self.starting_image_edit.setText(loaded_path(data.get("starting_image_path", "")))
        self.audio_seconds = float(data.get("audio_seconds", 0))
        self.audio_info.setText(f"{self.audio_seconds:.2f} seconds" if self.audio_seconds else "No audio selected")
        self.remove_audio_checkbox.setChecked(bool(data.get("remove_generated_audio", True)))
        self.style_edit.setPlainText(str(data.get("overall_style", "")))
        self.planning_brief = str(data.get("planning_brief", ""))
        self.scene_plan_id = str(data.get("scene_plan_id") or "")
        music = data.get("music_video", {}) if isinstance(data.get("music_video", {}), dict) else {}
        self.lyrics_edit.setPlainText(str(music.get("lyrics_text", "")))
        self.lyrics_path = loaded_path(music.get("lyrics_path", ""))
        if "lyrics_text" not in music and self.lyrics_path and Path(self.lyrics_path).is_file():
            try:
                self.lyrics_edit.setPlainText(read_lyrics_file(self.lyrics_path))
            except OSError as exc:
                self.append_log(f"Could not read saved lyrics: {exc}")
        if not self.lyrics_path and self.lyrics_edit.toPlainText().strip():
            legacy_lyrics = ProjectPaths(root).audio / "lyrics.txt"
            if legacy_lyrics.is_file():
                self.lyrics_path = str(legacy_lyrics)
        self.vocal_edit.setText(loaded_path(music.get("vocals_path", "")))
        srt_path = loaded_path(music.get("srt_path", ""))
        if not srt_path:
            try:
                filename = f"{project_slug(self.project_name_edit.text())}.srt"
            except ValueError:
                pass
            else:
                paths = ProjectPaths(root)
                for generated in (paths.output / filename, paths.metadata / filename):
                    if generated.is_file():
                        srt_path = str(generated)
                        break
        self.srt_path_edit.setText(srt_path)
        self.srt_edit.clear()
        if srt_path and Path(srt_path).is_file():
            try:
                self.srt_edit.setPlainText(Path(srt_path).read_text(encoding="utf-8-sig"))
            except OSError as exc:
                self.append_log(f"Could not read saved SRT: {exc}")
        title_image = loaded_path(music.get("title_image_path", ""))
        title_source = music.get("title_source", "image")
        title_duration = int(music.get("title_duration_seconds", 5))
        self.title_image_edit.setText(title_image if title_source == "image" else "")
        source_option = "none" if title_source == "image" and not title_image else title_source
        self.title_source_combo.setCurrentIndex(max(0, self.title_source_combo.findData(source_option)))
        self.title_duration_spin.setValue(5 if title_source == "generate" else title_duration)
        self.title_video.set_models(
            self.live_models, model_id=str(music.get("title_video_model", "")),
            duration=title_duration if title_source == "generate" else None,
        )
        self.srt_offset_seconds = float(music.get("srt_offset_seconds", self.title_card_seconds() if srt_path else 0))
        self.title_image_model.set_models(self.live_image_models, model_id=str(music.get("title_image_model") or PROJECT_IMAGE_MODEL))
        if title_source == "generate_image":
            self.rendered_title_edit.setText(title_image)
        elif title_source == "generate":
            self.rendered_title_edit.setText(loaded_path(music.get("title_video_path", "")))
        else:
            self.rendered_title_edit.clear()
        self.title_caption_edit.setPlainText(normalize_caption_text(music.get("title_caption", "")))
        self.title_alignment_combo.setCurrentIndex(self.title_alignment_combo.findData(
            title_caption_alignment(music.get("title_caption_alignment", DEFAULT_TITLE_ALIGNMENT))))
        whisper = str(music.get("whisper_model", "small"))
        if self.whisper_model_combo.findText(whisper) >= 0:
            self.whisper_model_combo.setCurrentText(whisper)
        self.burn_subtitles_checkbox.setChecked(bool(music.get("subtitle_enabled", False)))
        subtitle_style = music.get("subtitle_style", {}) if isinstance(music.get("subtitle_style", {}), dict) else {}
        font_name = str(subtitle_style.get("font_name", "DejaVu Sans"))
        self.subtitle_font_combo.setCurrentFont(self.subtitle_font_combo.currentFont())
        for index in range(self.subtitle_font_combo.count()):
            if self.subtitle_font_combo.itemText(index) == font_name:
                self.subtitle_font_combo.setCurrentIndex(index)
                break
        self.subtitle_size_spin.setValue(int(subtitle_style.get("font_size", 22)))
        self.scenes = scenes
        self.reload_characters()
        for index, scene in enumerate(self.scenes, 1):
            scene.number = index
        with QSignalBlocker(self.model_combo):
            self.select_project_model(str(data.get("video_model") or DEFAULT_PROJECT_MODEL))
        self.model_changed()
        self.refresh_scene_list()
        self.scene_list.setCurrentRow(0)
        self.saved_project_data = self.project_payload()
        self._update_project_actions()
        self.append_log(f"Opened project: {project_file}")
        self.recent_projects.remember(project_file)
        self.scan_existing_scene_clips()

    def validate_generation(self):
        """Validate the editor settings before starting the background renderer."""
        self.commit_scene_editor()
        slug = project_slug(self.project_name_edit.text())
        output_text = self.output_dir_edit.text().strip()
        if not output_text:
            raise ValueError("Choose an output directory.")
        audio_path = self.audio_edit.text().strip()
        if audio_path and not Path(audio_path).is_file():
            raise FileNotFoundError(f"The soundtrack does not exist:\n{audio_path}")
        title_path = self.title_image_path()
        if title_path and not Path(title_path).is_file():
            raise FileNotFoundError(f"The title image does not exist:\n{title_path}")
        if self.burn_subtitles_checkbox.isChecked():
            srt_text = self.srt_edit.toPlainText().strip()
            if not srt_text:
                raise ValueError("Create or import subtitles before enabling subtitle burn-in.")
            cues = parse_srt(srt_text)
            media_duration = (self.audio_seconds or sum(scene.duration_seconds for scene in self.scenes)) + self.title_card_seconds()
            validate_cues(cues, media_duration or None)
        if not self.scenes:
            raise ValueError("Add at least one scene to the queue.")
        pending = self.scan_existing_scene_clips(log_results=False)
        known = {character.selection_key for character in self.characters}
        missing = {name for scene in pending for name in scene.character_names if name not in known}
        if missing:
            raise ValueError("Missing characters: " + ", ".join(sorted(missing)))
        renderers = self._scene_renderers()
        prompts = scene_prompts(pending, self.characters, self.style_edit.toPlainText().strip(), renderers)
        validate_scene_inputs(pending, self.characters, renderers, prompts)
        # A cached opening can outlive its model in the live catalog.
        model_data = self.model_combo.currentData() or next(
            ((renderer.option, renderer.kind) for renderer in renderers.values() if renderer.option), None
        )
        if not model_data:
            raise ValueError("Refresh and select a current video model.")
        return slug, audio_path, *model_data

    def validate_renderer_framing(self, option):
        """Report saved framing values that the live model no longer advertises."""
        validate_video_framing(option, *self.renderer_framing())

    def quote_configuration(self, scenes=None):
        """Return the live model settings needed for a preflight quote."""
        self.commit_scene_editor()
        target_scenes = list(self.scenes if scenes is None else scenes)
        if not target_scenes:
            raise ValueError("Add at least one scene before estimating cost.")
        model_data = self.model_combo.currentData()
        if not model_data:
            raise ValueError("Refresh and select a current video model.")
        option, _kind = model_data
        self.validate_renderer_framing(option)
        for scene in target_scenes:
            renderer = self.scene_renderer(scene)
            if scene.duration_seconds not in renderer.durations:
                raise ValueError(f"Adjust the model or segment limit for {scene.duration_seconds}-second scenes.")
        resolution, aspect_ratio = self.renderer_framing()
        return option, resolution, aspect_ratio

    def schedule_estimate_refresh(self, *_args):
        """Mark the displayed quote stale and recheck after editing settles."""
        self.estimate_revision += 1
        if self.status_closing or not self.current_project_file:
            return
        if not has_venice_credentials(self.api_key):
            self.estimate_label.setText("Render estimate: API key required")
            return
        self.estimate_label.setText("Render estimate: updating…")
        self.estimate_label.setToolTip("")
        self.estimate_timer.start()

    def render_estimate_plan(self):
        """Capture the current editor state for pricing on a background thread."""
        self.commit_scene_editor()
        if not self.scenes:
            raise ValueError("Add at least one scene to estimate the render.")
        paths = self.project_paths()
        slug = project_slug(self.project_name_edit.text())
        title = project_title_asset(
            paths, slug, self.title_image_path(), self.title_card_seconds(),
            self.title_still_request(paths, slug), self.title_video_request(),
        )
        return partial(render_quote_requests, paths, slug, deepcopy(self.scenes), deepcopy(self.characters),
                       self.style_edit.toPlainText().strip(), self._scene_renderers(),
                       self.starting_image_edit.text().strip(), title)

    def estimate_cost(self):
        """Refresh the render estimate and show its details on request."""
        if self.ensure_api_key():
            self.refresh_estimate(manual=True)

    def refresh_estimate(self, manual=False):
        """Start one background estimate for the current editor revision."""
        if self.status_closing or not has_venice_credentials(self.api_key) or (not manual and not self.current_project_file):
            return
        if any(thread is not None for thread in (self.cost_thread, self.thread, self.title_thread, self.music_thread)):
            return
        self.cost_is_manual = manual
        self.cost_revision = self.estimate_revision
        self.estimate_timer.stop()
        try:
            plan = self.render_estimate_plan()
        except (OSError, ValueError, RuntimeError) as exc:
            self.cost_estimate_failed(str(exc))
            self.cost_is_manual = False
            return
        self.estimate_label.setText("Render estimate: updating…")
        self.cost_thread = QThread(self)
        self.cost_worker = ProjectCostWorker(self.api_key, plan, unlock=manual)
        self.cost_worker.moveToThread(self.cost_thread)
        self.cost_thread.started.connect(self.cost_worker.run)
        self.cost_worker.finished.connect(self.cost_estimate_finished)
        self.cost_worker.failed.connect(self.cost_estimate_failed)
        self.cost_worker.finished.connect(self.cost_thread.quit)
        self.cost_worker.failed.connect(self.cost_thread.quit)
        self.cost_thread.finished.connect(self.clear_cost_worker)
        self._update_project_actions()
        self.cost_thread.start()

    @Slot(float, int, object, object)
    def cost_estimate_finished(self, total, count, unpriced, reusable):
        """Publish the quote only if it still matches the current editor settings."""
        if self.status_closing or self.cost_revision != self.estimate_revision:
            return
        self.ready_scene_paths = reusable
        self.refresh_scene_list_preserving_row()
        message = f"Render estimate: ${total:.4f} USD"
        detail = f"{count} media items need generation." if count else "All requested media files are reusable."
        if unpriced:
            message += " + image charges"
            detail += "\nPrice unavailable for: " + ", ".join(unpriced) + "."
        self.estimate_label.setText(message)
        self.estimate_label.setToolTip(detail)
        if self.cost_is_manual:
            self.append_log(message)
            QMessageBox.information(self, "Render estimate", f"{message}\n\n{detail}")

    @Slot(str)
    def cost_estimate_failed(self, message):
        """Show failures in the status bar and reserve dialogs for explicit requests."""
        if self.status_closing or self.cost_revision != self.estimate_revision:
            return
        self.estimate_label.setText("Render estimate: unavailable")
        self.estimate_label.setToolTip(message)
        if self.cost_is_manual:
            self.append_log("Cost estimate unavailable: " + message)
            QMessageBox.warning(self, "Cost estimate unavailable", message)

    def clear_cost_worker(self):
        """Release the finished quote and update the available commands."""
        if self.cost_worker:
            self.cost_worker.deleteLater()
        if self.cost_thread:
            self.cost_thread.deleteLater()
        self.cost_worker = None
        self.cost_thread = None
        self.cost_is_manual = False
        self._update_project_actions()
        if not self.status_closing and self.cost_revision != self.estimate_revision:
            self.estimate_timer.start()
        self.finish_status_close()

    def generate(self):
        """Start the project renderer using the validated scene plan."""
        if self.thread is not None or self.title_thread is not None or self.cost_is_manual:
            return
        if not self.ensure_api_key():
            return
        try:
            paths = self.prepare_project_assets()
            slug, audio_path, option, kind = self.validate_generation()
            title_request = self.title_video_request()
            title_still_request = self.title_still_request(paths, slug)
            srt_path = ""
            if self.srt_edit.toPlainText().strip():
                cues = parse_srt(self.srt_edit.toPlainText())
                srt_file = self.project_subtitle_path(paths, slug)
                srt_file.write_text(format_srt(cues), encoding="utf-8")
                self.srt_path_edit.setText(str(srt_file))
                self.srt_edit.document().setModified(False)
                srt_path = str(srt_file)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot start generation", str(exc))
            return
        paths.create()
        final_output = paths.output / f"{slug}.mp4"
        if final_output.exists():
            accepted = QMessageBox.question(
                self,
                "Replace existing final video?",
                "Generation will replace the final project video:\n\n"
                + final_output.name
                + "\n\nExisting valid scene clips will be reused.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            ) == QMessageBox.Yes
            if not accepted:
                return
        project_file = self.current_project_file or paths.root / f"{slug}.venice-video-project.json"
        project_data = self.project_payload()
        resolution, aspect_ratio = self.renderer_framing()
        self.log.clear()
        self.progress.setRange(0, len(self.scenes))
        self.progress.setValue(0)
        self.progress.setFormat("%v of %m scenes")
        self.ready_scene_paths.clear()
        self.refresh_scene_list_preserving_row()
        self.thread = QThread(self)
        self.set_generating(True)
        self.append_log("Scene models: " + ", ".join(
            f"{scene.number} · {self.scene_renderer(scene).model_id}" for scene in self.scenes
        ))
        self.append_log(f"Plan: {len(self.scenes)} scenes, " + ", ".join(f"{scene.duration_seconds}s" for scene in self.scenes))
        if audio_path:
            audio_message = ("Stereo soundtrack" if self.remove_audio_checkbox.isChecked()
                             else "Stereo soundtrack mixed with clip audio")
        else:
            audio_message = "Silent" if self.remove_audio_checkbox.isChecked() else "Retaining clip audio"
        self.append_log(f"Final audio: {audio_message}")
        self.worker = ProjectGenerationWorker(
            self.api_key,
            list(self.scenes),
            list(self.characters),
            self.style_edit.toPlainText().strip(),
            paths,
            slug,
            audio_path,
            self.remove_audio_checkbox.isChecked(),
            option,
            kind,
            resolution,
            aspect_ratio,
            self.title_image_path(),
            self.title_card_seconds(),
            srt_path,
            self.burn_subtitles_checkbox.isChecked(),
            self.subtitle_font_combo.currentFont().family(),
            self.subtitle_size_spin.value(),
            starting_image=self.starting_image_edit.text().strip(),
            project_file=project_file,
            project_data=project_data,
            title_caption=self.title_caption_edit.toPlainText(),
            title_video_request=title_request,
            title_still_request=title_still_request,
            title_alignment=self.title_alignment_combo.currentData(),
            scene_renderers=self._scene_renderers(),
        )
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.update_progress)
        self.worker.scene_ready.connect(self.scene_clip_ready)
        self.worker.title_ready.connect(self.show_rendered_title)
        self.worker.project_saved.connect(self.generation_project_saved)
        self.worker.billing_state.connect(self.set_billing_state)
        self.worker.seedance_consent_required.connect(self.handle_consent)
        self.worker.finished.connect(self.generation_finished)
        self.worker.failed.connect(self.generation_failed)
        self.worker.cancelled.connect(self.generation_cancelled)
        self.worker.finished.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.worker.cancelled.connect(self.thread.quit)
        self.thread.finished.connect(self.clear_worker)
        self.thread.start()

    def handle_consent(self, scene_number, message, terms_url, privacy_url):
        detail = message
        if terms_url:
            detail += f"\n\nTerms: {terms_url}"
        if privacy_url:
            detail += f"\nPrivacy: {privacy_url}"
        accepted = QMessageBox.question(
            self,
            f"Consent required for scene {scene_number}" if scene_number else "Consent required for title video",
            detail + "\n\nDo you consent and want to continue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) == QMessageBox.Yes
        worker = self.worker or self.title_worker
        if worker:
            worker.set_seedance_consent_response(accepted)

    @Slot(int, str)
    def update_progress(self, value, message):
        """Display the latest render message and keep scene progress monotonic."""
        self.progress.setValue(max(self.progress.value(), value))
        self.append_log(message)

    @Slot(int, str, bool, float)
    def scene_clip_ready(self, scene_number, path, reused, duration):
        """Record a validated scene clip on the main GUI thread."""
        self.ready_scene_paths[scene_number] = Path(path)
        self.progress.setValue(max(self.progress.value(), len(self.ready_scene_paths)))
        item = self.scene_list.item(scene_number - 1)
        if item is not None:
            seconds = self.scenes[scene_number - 1].duration_seconds
            item.setText(f"✓ Scene {scene_number} — {seconds}s")
        action = "Reused" if reused else "Generated"
        self.append_log(f"{action}: {path} ({duration:.2f}s)")

    @Slot(str)
    def generation_project_saved(self, path):
        """Keep the render's autosave file as the active project document."""
        if self.current_project_file != Path(path):
            self.recent_projects.remember(path)
        self.current_project_file = Path(path)
        self.saved_project_data = self.worker.project_data
        self.append_log(f"Saved project: {path}")

    def generation_finished(self, path):
        self.progress.setValue(len(self.scenes))
        self.append_log(f"Complete: {path}")
        QMessageBox.information(self, "Video complete", f"Saved final video:\n{path}")

    def generation_failed(self, message):
        self.append_log("FAILED: " + message)
        QMessageBox.critical(self, "Generation failed", message)

    def generation_cancelled(self, message):
        self.append_log(message or "Generation cancelled.")

    def set_billing_state(self, active):
        self.billed_generation_active = bool(active)

    def cancel_generation(self):
        """Request cancellation, confirming if a billable request is active."""
        worker = self.worker or self.music_worker or self.title_worker
        if worker is None:
            return
        if self.billed_generation_active:
            accepted = QMessageBox.warning(
                self,
                "Cancel billed generation?",
                "A Venice request is already in progress and may still be billed. "
                "Cancelling stops the project before it starts another request.\n\nCancel anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            ) == QMessageBox.Yes
            if not accepted:
                return
        self.cancel_button.setEnabled(False)
        self.append_log("Cancellation requested; stopping active work and cleaning temporary files...")
        worker.cancel()

    def clear_worker(self):
        planning = isinstance(self.worker, ScenePlanningWorker)
        if self.worker:
            self.worker.deleteLater()
        if self.thread:
            self.thread.deleteLater()
        self.worker = None
        self.thread = None
        self.billed_generation_active = False
        self.set_generating(False)
        if planning:
            self.progress.setRange(0, 100)
            self.progress.reset()
            self.tabs.setCurrentWidget(self.scenes_tab)
        self.refresh_balance()

    def set_generating(self, generating):
        """Allow tab navigation while protecting project edits during a background job."""
        if generating:
            self.estimate_revision += 1
            self.estimate_timer.stop()
            self.stop_soundtrack()
            self.tabs.setCurrentWidget(self.status_tab)
        else:
            self.schedule_estimate_refresh()
        for index in range(self.tabs.count()):
            page = self.tabs.widget(index)
            if page is not self.status_tab:
                page.setDisabled(generating)
        if not generating and self.tabs.currentWidget() in (self.player_tab, self.preview_tab):
            self.tab_changed(self.tabs.currentIndex())
        self._update_project_actions()

    def _update_project_actions(self):
        """Keep the button and menu states aligned with background work."""
        generating = any(thread is not None for thread in (self.thread, self.music_thread, self.title_thread))
        busy = generating or self.cost_is_manual
        self.new_button.setDisabled(busy)
        self.new_action.setDisabled(busy)
        self.open_action.setDisabled(busy)
        self.save_action.setDisabled(generating)
        self.organize_action.setEnabled(not busy and self.current_project_file is not None)
        self.refresh_models_action.setDisabled(generating or self.model_thread is not None)
        self.refresh_models_button.setEnabled(self.refresh_models_action.isEnabled())
        self.generate_button.setDisabled(busy)
        self.plan_scene_button.setEnabled(not busy and not self.model_thread and bool(self.scenes))
        self.estimate_button.setDisabled(busy or self.cost_thread is not None)
        self.cancel_button.setEnabled(generating)

    def append_log(self, message):
        self.log.append(str(message).replace("\n", "<br>"))

    def stop_status_refreshes(self):
        """Stop new timer-driven requests while the window closes."""
        self.status_closing = True
        self.balance_timer.stop()
        self.estimate_timer.stop()

    def finish_status_close(self):
        """Finish closing after any in-flight account or estimate request returns."""
        if self.status_closing and all(thread is None for thread in (self.balance_thread, self.cost_thread, self.model_thread)):
            if self.isVisible():
                QTimer.singleShot(0, self.close)
            else:
                QApplication.instance().quit()

    def closeEvent(self, event):
        if any(thread is not None and thread.isRunning() for thread in (self.thread, self.title_thread, self.music_thread)):
            QMessageBox.information(self, "Generation active", "Wait for the active generation to finish before closing.")
            event.ignore()
            return
        if self.model_thread is not None and self.model_thread.isRunning():
            QMessageBox.information(self, "Models loading", "Wait for model loading to finish before closing.")
            event.ignore()
            return
        if self.cost_thread is not None and self.cost_thread.isRunning() and self.cost_is_manual:
            QMessageBox.information(self, "Estimate active", "Wait for the cost estimate to finish before closing.")
            event.ignore()
            return
        self.stop_soundtrack()
        self.release_scene_preview()
        self.stop_status_refreshes()
        if self.balance_thread is not None or self.cost_thread is not None:
            self.setEnabled(False)
            event.ignore()
            return
        self.still_title_preview.stop()
        event.accept()


def main():
    """Launch the editor and require a project before editing."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", type=Path, help="Optional video project JSON file to open")
    if sys.argv[1:] in (["-h"], ["--help"]):
        parser.print_help()
        return
    app = QApplication(sys.argv)
    args = parser.parse_args(app.arguments()[1:])
    window = ProjectWindow()
    window.show()
    QTimer.singleShot(0, partial(window.startup_project, args.project))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
