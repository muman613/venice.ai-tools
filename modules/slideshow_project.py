"""Portable soundtrack-driven slideshow projects, image generation, and local rendering."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import shutil
import tempfile
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import requests

from modules.document_queue import project_creation, write_new_file
from modules.image_edit import EditImage, EditModel, edit_image, fetch_edit_models
from modules.music_video import (
    OperationCancelled, ProjectPaths, SubtitleCue, align_lyrics_to_words, burn_subtitles,
    copy_project_asset, cues_from_words, extract_vocals, format_srt, normalize_caption_text,
    offset_cues, parse_srt, run_cancellable, stored_project_path, subtitle_filter,
    title_caption_alignment, title_frame_filter, transcribe_words, validate_cues,
)
from modules.tts import API_BASE_URL, get_venice_api_key
from modules.venice_budget import ProjectBudget
from modules.venice_credentials import require_venice_api_key
from modules.video_project import (
    Character, load_project_characters, mux_project_audio, probe_audio_duration, probe_video_duration,
    project_slug, save_project,
)
from modules.venice_pricing import model_pricing

PROJECT_SUFFIX = ".venice-slideshow-project.json"
FPS = 30
DEFAULT_TEXT_MODEL = "venice-sd35"
DEFAULT_REFERENCE_MODEL = "firered-image-edit"
ASPECT_RATIOS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1)}
TRANSITIONS = {
    "fade_in_out": "Fade in / fade out",
    "cut": "Cut (no transition)",
    "fade": "Crossfade",
    "dissolve": "Dissolve",
    "fadeblack": "Fade through black",
    "fadewhite": "Fade through white",
    "wipeleft": "Wipe left",
    "wiperight": "Wipe right",
    "wipeup": "Wipe up",
    "wipedown": "Wipe down",
    "slideleft": "Slide left",
    "slideright": "Slide right",
    "slideup": "Slide up",
    "slidedown": "Slide down",
    "circleopen": "Circle open",
    "circleclose": "Circle close",
    "horzopen": "Horizontal open",
    "vertopen": "Vertical open",
    "radial": "Radial wipe",
    "pixelize": "Pixelize",
    "hblur": "Horizontal blur",
}
DEFAULTS = {
    "audio_path": "", "audio_seconds": 0.0, "overall_style": "", "planning_brief": "", "seconds_per_slide": 10.0,
    "text_model": DEFAULT_TEXT_MODEL, "reference_model": DEFAULT_REFERENCE_MODEL,
    "safe_mode": None,
    "image_sizing": "auto", "image_resolution": "1K", "aspect_ratio": "16:9",
    "video_resolution": "1080p", "transition": "fade_in_out", "fade_seconds": 0.5,
    "title_enabled": False, "title_image_path": "", "title_prompt": "", "title_seconds": 5.0,
    "title_caption": "", "title_alignment": 2, "title_revision": 0,
    "lyrics_text": "", "srt_text": "", "vocal_path": "", "whisper_model": "small",
    "burn_subtitles": False, "font_name": "DejaVu Sans", "font_size": 22,
}


@dataclass
class Slide:
    """One still or MP4 clip with its planned duration and character references."""

    duration_seconds: float = 10.0
    prompt: str = ""
    character_names: list[str] = field(default_factory=list)
    mode: str = "auto"
    image_path: str = ""
    revision: int = 0
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    generated_path: str = ""

    @classmethod
    def from_dict(cls, data):
        """Restore a saved slide while accepting missing optional fields."""
        return cls(**{key: value for key, value in data.items() if key in cls.__dataclass_fields__})


@dataclass(frozen=True)
class TextImageModel:
    """A text-to-image model and its advertised generation settings."""

    model_id: str
    name: str
    constraints: dict = field(default_factory=dict)
    pricing: dict = field(default_factory=dict)
    uncensored: bool = False


@dataclass
class SlideshowProject:
    """A JSON project with portable resources and a soundtrack-relative timeline."""

    file: Path
    settings: dict
    slides: list[Slide]

    @property
    def paths(self):
        """Return the standard project directories."""
        return ProjectPaths(self.file.parent)

    @property
    def slug(self):
        """Return a safe project filename prefix."""
        return project_slug(self.settings["project_name"])

    @property
    def output_path(self):
        """Keep new slideshow renders distinct from Video Project Builder outputs."""
        suffix = "-slideshow" if self.settings.get("separate_output") else ""
        return self.paths.output / f"{self.slug}{suffix}.mp4"

    @classmethod
    def create(cls, parent, name):
        """Create a project document without replacing an existing project."""
        folders = ("video/scenes", "video/output", "metadata", "characters", "characters/images", "tmp")
        slug = project_slug(name)
        with project_creation(parent, name, suffix=PROJECT_SUFFIX, folders=folders,
                              matches=lambda data: data.get("project_type") == "venice-slideshow") as root:
            file = root / f"{slug}{PROJECT_SUFFIX}"
            project = cls(file, {**DEFAULTS, "project_name": name.strip(), "separate_output": True}, [Slide()])
            write_new_file(file, json.dumps(project.payload(), indent=2).encode("utf-8"))
            return project

    @classmethod
    def read(cls, file):
        """Read a saved slideshow without creating folders or changing the project."""
        file = Path(file).expanduser().resolve(strict=True)
        data = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("project_type") != "venice-slideshow" or data.get("version") != 1:
            raise ValueError("Choose a Venice slideshow project JSON file.")
        settings = {**DEFAULTS, **data["settings"]}
        project_slug(settings["project_name"])
        slides = [Slide.from_dict(item) for item in data.get("slides", [])]
        if not slides:
            slides = [Slide()]
        return cls(file, settings, slides)

    @classmethod
    def load(cls, file):
        """Open a saved slideshow project and restore the media directories."""
        project = cls.read(file)
        project.paths.create()
        project.recover_scenes()
        return project

    def payload(self):
        """Serialize the project, keeping resource paths relative to its directory."""
        return {"version": 1, "project_type": "venice-slideshow",
                "settings": self.settings, "slides": [asdict(slide) for slide in self.slides]}

    def save(self):
        """Persist the project and its editable lyrics and song-relative SRT."""
        self._save_scene_order()
        for key, name in (("lyrics_text", "slideshow-lyrics.txt"), ("srt_text", "slideshow-song.srt")):
            text = self.settings.get(key, "").strip()
            if text:
                _atomic_text(self.paths.metadata / name, text + "\n")
            else:
                (self.paths.metadata / name).unlink(missing_ok=True)

    def scene_path(self, number):
        """Return the project's numbered output path for a one-based slide position."""
        return self.paths.images / f"{self.slug}-slide-{number}.png"

    def recover_scenes(self):
        """Import matching legacy stills without charging for new generations."""
        images = self.paths.images
        if not any(images.glob(f"{self.slug}-slide-*.png")):
            return
        characters = None
        recovered = False
        for number, slide in enumerate(self.slides, 1):
            if slide.image_path or slide.generated_path or not slide.prompt.strip():
                continue
            try:
                if slide.character_names and characters is None:
                    characters = load_project_characters(self.paths)
                prompt, references = slide_inputs(self, slide, characters or [])
                legacy = _legacy_scene(self, slide, prompt, references)
            except (OSError, ValueError):
                continue
            if not legacy:
                continue
            target = self.scene_path(number)
            if target.exists():
                if target.is_symlink() or not target.is_file() or target.read_bytes() != legacy.read_bytes():
                    continue
            else:
                write_new_file(target, legacy.read_bytes())
            slide.generated_path = stored_project_path(target, self.paths.root)
            recovered = True
        if recovered:
            save_project(self.file, self.payload())

    def archive_scene(self, slide):
        """Preserve a generated scene before clearing or removing its slide."""
        if slide.generated_path:
            source = self._scene_source(slide)
            if source.is_file():
                _archive_scene(self, source)
                source.unlink()
            slide.generated_path = ""
            slide.revision += 1

    def _scene_source(self, slide):
        path = self.paths.root / slide.generated_path
        number = path.stem.removeprefix(f"{self.slug}-slide-")
        if (path.parent != self.paths.images or not number.isdecimal() or path.suffix != ".png"
                or path.is_symlink()):
            raise ValueError(f"Invalid generated slide path: {slide.generated_path}")
        return path

    def _save_scene_order(self):
        # Stage all affected names before swapping slides so no image is overwritten.
        moves = {}
        for number, slide in enumerate(self.slides, 1):
            if not slide.generated_path:
                continue
            source = self._scene_source(slide)
            target = self.scene_path(number)
            if source != target and source.is_file():
                if source in moves:
                    raise ValueError("Invalid generated slide path.")
                moves[source] = (target, slide)
        if not moves:
            save_project(self.file, self.payload())
            return
        for target, _ in moves.values():
            if target not in moves and (target.exists() or target.is_symlink()):
                raise FileExistsError(f"Cannot renumber a slide over an existing file: {target}")
        directory = Path(tempfile.mkdtemp(dir=self.paths.images, prefix=".scene-order-"))
        staged = {}
        try:
            for source in moves:
                staged[source] = source.rename(directory / source.name)
            for source, (target, slide) in moves.items():
                staged[source] = staged[source].rename(target)
                slide.generated_path = stored_project_path(target, self.paths.root)
            save_project(self.file, self.payload())
        except Exception:
            for source, current in staged.items():
                current.rename(directory / source.name)
            for source in staged:
                (directory / source.name).rename(source)
                moves[source][1].generated_path = stored_project_path(source, self.paths.root)
            raise
        finally:
            if not any(directory.iterdir()):
                directory.rmdir()

    def resolve(self, path):
        """Resolve a stored media path against the project root."""
        return (self.paths.root / path).resolve() if path else None

    def import_asset(self, source, directory):
        """Copy media into the project, preserving any unrelated existing file."""
        source = Path(source).expanduser().resolve(strict=True)
        if not source.is_file():
            raise ValueError(f"Choose a file: {source}")
        if source.is_relative_to(directory.resolve()):
            return stored_project_path(source, self.paths.root)
        return stored_project_path(copy_project_asset(source, directory), self.paths.root)


def _atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)


def plan_slides(seconds, interval):
    """Create a sequence of stills covering the soundtrack, with a shorter final still."""
    seconds, interval = float(seconds), float(interval)
    if not math.isfinite(seconds) or not math.isfinite(interval) or min(seconds, interval) <= 0:
        raise ValueError("Choose a positive soundtrack duration and slide interval.")
    count = max(1, math.ceil(seconds / interval - 1e-9))
    return [Slide(round(min(interval, seconds - index * interval), 6)) for index in range(count)]


def timeline_frames(slides, seconds):
    """Assign exact frame counts, holding or shortening the last still to span the song."""
    if not slides or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Choose a soundtrack and at least one slide.")
    total = max(1, math.ceil(seconds * FPS))
    frames, previous, cumulative = [], 0, 0.0
    for index, slide in enumerate(slides):
        duration = float(slide.duration_seconds)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError(f"Slide {index + 1} must have a positive duration.")
        cumulative += duration
        end = total if index == len(slides) - 1 else round(cumulative * FPS)
        if end <= previous or end > total - (len(slides) - index - 1):
            raise ValueError("Shorten the earlier slides so every slide fits within the soundtrack.")
        frames.append(end - previous)
        previous = end
    return frames


def frame_size(settings, image=False):
    """Return the normalized video canvas or a pixel-based image-generation canvas."""
    ratio = settings["aspect_ratio"]
    x, y = tuple(map(int, ratio.split(":"))) if image else ASPECT_RATIOS[ratio]
    if x <= 0 or y <= 0:
        raise ValueError("Aspect ratio dimensions must be positive.")
    long_edge = 1024 if image else (1920 if settings["video_resolution"] == "1080p" else 1280)
    if not image and x == y:
        long_edge = 1080 if settings["video_resolution"] == "1080p" else 720
    divisor = max(x, y)
    return tuple(round(long_edge * value / divisor / (64 if image else 2)) * (64 if image else 2)
                 for value in (x, y))


def fetch_text_image_models(api_key, *, timeout=30):
    """Discover live text-to-image models with their generation constraints and prices."""
    response = requests.get(f"{API_BASE_URL}/models", headers={"Authorization": f"Bearer {require_venice_api_key(api_key)}"},
                            params={"type": "image"}, timeout=timeout)
    response.raise_for_status()
    models = response.json()["data"]
    if isinstance(models, dict):
        models = models.values()
    text = []
    for item in models:
        if not isinstance(item, dict):
            continue
        spec = item.get("model_spec") or {}
        if item.get("id") and item.get("type", "image") in ("image", "") and not spec.get("offline"):
            text.append(TextImageModel(item["id"], spec.get("name") or item["id"],
                                       spec.get("constraints") or {}, model_pricing(item) or {},
                                       uncensored=spec.get("uncensored") is True))
    if not text:
        raise RuntimeError("Venice returned no text-to-image models.")
    return sorted(text, key=lambda item: item.name.casefold())


def fetch_image_models(api_key):
    """Discover live text-to-image and reference image models."""
    return fetch_text_image_models(api_key), fetch_edit_models(api_key=api_key)


def slide_inputs(project, slide, characters):
    """Compose a scene prompt and ordered local paths or deferred MediaMan characters."""
    if slide.mode not in ("auto", "text", "reference"):
        raise ValueError("Choose a valid slide generation mode.")
    character_map = {character.selection_key: character for character in characters}
    selected = []
    for name in slide.character_names:
        if name not in character_map:
            raise ValueError(f"Character {name!r} is missing from the shared library.")
        selected.append(character_map[name])
    references, notes = [], []
    for character in selected:
        note = character.name
        if slide.mode != "text" and character.reference_views:
            path = character.reference_source()
            if path not in references:
                references.append(path)
            note += f" (reference image {references.index(path) + 1})"
        if character.description:
            note += f": {character.description}"
        if slide.mode != "text":
            note += character.reference_sheet_instruction
        notes.append(note)
    if slide.mode == "reference" and not references:
        raise ValueError("Reference-to-image requires a selected character with a reference image.")
    if not slide.prompt.strip():
        raise ValueError("Enter a slide prompt or choose a local still.")
    prompt = "\n\n".join(part for part in (
        project.settings["overall_style"].strip(),
        "Characters:\n" + "\n".join(notes) if notes else "",
        slide.prompt.strip(),
        "Create a single cinematic still image. No captions, logos or watermarks.",
        "Preserve the named characters' appearance." if selected else "",
    ) if part)
    return prompt, references


def _image_signature(project, prompt, references, identity, revision):
    settings = project.settings
    inputs = {"prompt": prompt, "model": settings["reference_model"] if references else settings["text_model"],
              "aspect_ratio": settings["aspect_ratio"], "sizing": settings["image_sizing"],
              "resolution": settings["image_resolution"], "identity": identity, "revision": revision,
              "references": [path.reference_identity() if isinstance(path, Character)
                             else hashlib.sha256(path.read_bytes()).hexdigest() for path in references]}
    # Keep the existing cache keys for projects that inherit the API key setting.
    if settings.get("safe_mode") is not None:
        inputs["safe_mode"] = settings["safe_mode"]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode("utf-8")).hexdigest()[:24]


def _legacy_scene(project, slide, prompt, references):
    # Older filenames included the generation settings, including safe mode.
    for mode in dict.fromkeys((project.settings.get("safe_mode"), None, False, True)):
        old = replace(project, settings={**project.settings, "safe_mode": mode})
        digest = _image_signature(old, prompt, references, slide.id, slide.revision)
        path = project.paths.images / f"{project.slug}-slide-{digest}.png"
        if path.is_file() and not path.is_symlink():
            try:
                EditImage.from_file(path).validate_generated_pixels()
                return path
            except ValueError:
                continue
    return None


def _archive_scene(project, path):
    """Reserve a unique archive name while leaving the active file available."""
    if path.parent != project.paths.images.resolve() or path.is_symlink():
        raise ValueError("Generated slides must be in the project images directory.")
    archive = path.parent / "archive"
    archive.mkdir(exist_ok=True)
    number = 1
    while True:
        destination = archive / f"{path.stem}-{number}.png"
        try:
            os.link(path, destination)
            return destination
        except FileExistsError:
            number += 1


def image_plan(project, slide, characters, *, regenerate=False):
    """Return the slide media path, prompt and references, including local MP4 clips."""
    if slide.image_path:
        path = project.resolve(slide.image_path)
        if not path.is_file():
            raise FileNotFoundError(f"Local slide media is missing: {path}")
        return path, "", []
    if slide.generated_path and not regenerate:
        path = project._scene_source(slide)
        if usable_image(path):
            return path, "", []
    prompt, references = slide_inputs(project, slide, characters)
    for number, item in enumerate(project.slides, 1):
        if item is slide:
            path = project.scene_path(number)
            if path.is_symlink() or (path.exists() and path != project.resolve(slide.generated_path)):
                raise FileExistsError(f"An unrelated file already uses this slide name: {path}")
            return path, prompt, references
    # Standalone previews have no position in the saved timeline.
    digest = _image_signature(project, prompt, references, slide.id, slide.revision)
    return project.paths.images / f"{project.slug}-slide-{digest}.png", prompt, references


def title_plan(project):
    """Return the local title image or MP4, or a plan to generate a still."""
    settings = project.settings
    if not settings["title_enabled"]:
        return None
    if settings["title_image_path"]:
        path = project.resolve(settings["title_image_path"])
        if not path.is_file():
            raise FileNotFoundError(f"Title media is missing: {path}")
        return path, "", []
    prompt = settings["title_prompt"].strip() or settings["overall_style"].strip()
    if not prompt:
        raise ValueError("Enter a title image prompt, overall style, or choose a local title image.")
    prompt += "\n\nCreate a cinematic opening title-card background without lettering, captions or logos."
    digest = _image_signature(project, prompt, [], "title", settings["title_revision"])
    return project.paths.images / f"{project.slug}-title-{digest}.png", prompt, []


def usable_image(path):
    """Return whether the cached still is readable."""
    try:
        EditImage.from_file(path)
        return True
    except (OSError, ValueError):
        return False


def text_image_payload(settings, prompt, model):
    """Build the Venice text-to-image request using the selected model's sizing settings."""
    constraints = model.constraints
    pricing = model.pricing if isinstance(model.pricing, dict) else {}
    sizing = settings["image_sizing"]
    if sizing == "auto":
        if constraints.get("resolutions") or pricing.get("resolutions") or pricing.get("quality"):
            sizing = "resolution"
        elif constraints.get("aspectRatios") or constraints.get("aspect_ratios") or model.model_id.startswith("qwen-image"):
            sizing = "aspect"
        else:
            sizing = "pixels" if model.model_id.startswith(("venice-", "hidream-")) else "aspect"
    payload = {"model": model.model_id, "prompt": prompt, "format": "png", "variants": 1,
               "return_binary": False, "hide_watermark": True}
    if settings.get("safe_mode") is not None:
        payload["safe_mode"] = settings["safe_mode"]
    if settings.get("quality"):
        payload["quality"] = settings["quality"]
    if sizing == "pixels":
        payload["width"], payload["height"] = frame_size(settings, image=True)
    else:
        payload["aspect_ratio"] = settings["aspect_ratio"]
        if sizing == "resolution":
            payload["resolution"] = settings["image_resolution"]
    return payload


def generate_text_image(settings, prompt, model, api_key, *, budget=None):
    """Generate a single validated image using the shared text-image request settings."""
    key = get_venice_api_key(api_key)
    if not key:
        raise ValueError("Enter VENICE_API_KEY to generate an image.")
    limit = model.constraints.get("promptCharacterLimit") or model.constraints.get("prompt_character_limit")
    if not prompt.strip() or not model.model_id:
        raise ValueError("Choose an image model and enter a prompt.")
    if limit and len(prompt) > limit:
        raise ValueError(f"Image prompt exceeds {limit:,} characters.")
    try:
        payload = text_image_payload(settings, prompt, model)
        response = requests.post(f"{API_BASE_URL}/image/generate", json=payload,
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json"}, timeout=(30, 240))
        if not response.ok:
            raise RuntimeError(f"Venice returned HTTP {response.status_code}: {response.text[:1500]}")
        if response.headers.get("content-type", "").startswith("image/"):
            if budget:
                budget.image(response, "image/generate", payload, model.pricing)
            return EditImage.from_bytes(response.content)
        result = response.json()
        if budget:
            budget.image(response, "image/generate", payload, model.pricing, data=result)
        images = result.get("images") or []
        if not images:
            if result.get("content_policy_violation_count"):
                raise RuntimeError("Venice reported a content policy violation and returned no image.")
            raise RuntimeError("Venice returned no generated image.")
        return EditImage.from_bytes(base64.b64decode(images[0].split(",", 1)[-1], validate=True))
    except (requests.RequestException, ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError(f"Venice image generation failed: {exc}") from exc


def validate_still_request(project, plan, text_models, edit_models, *, workspace=None):
    """Check a missing still's inputs and return its selected model and references."""
    path, prompt, references = plan
    if not prompt:
        raise ValueError(f"Could not read the selected image: {path}")
    settings = project.settings
    if references:
        model = next((item for item in edit_models if item.model_id == settings["reference_model"]),
                     EditModel(settings["reference_model"], settings["reference_model"]))
        options = model.constraints
        maximum = options.get("maxInputImages") or (1 if options.get("combineImages") is False else 3)
        if len(references) > maximum:
            raise ValueError(f"{model.model_id} accepts at most {maximum} reference images.")
        if len(prompt) > model.prompt_limit:
            raise ValueError(f"Reference prompt exceeds {model.prompt_limit:,} characters.")
        def load_images(directory):
            return [EditImage.from_file(reference.reference_image(directory)
                                        if isinstance(reference, Character) else reference)
                    for reference in references]

        if workspace is None and any(isinstance(reference, Character) for reference in references):
            with tempfile.TemporaryDirectory(prefix="venice-slide-refs-") as directory:
                images = load_images(Path(directory))
        else:
            images = load_images(workspace)
        for image in images:
            image.validate_input()
        if len(images) > 1:
            encoded_size = sum(4 * math.ceil(len(image.data) / 3) for image in images)
            if encoded_size + len(prompt.encode("utf-8")) > 31 * 1024 * 1024:
                raise ValueError("The combined reference images exceed Venice's request size limit.")
    else:
        model = next((item for item in text_models if item.model_id == settings["text_model"]),
                     TextImageModel(settings["text_model"], settings["text_model"]))
        limit = model.constraints.get("promptCharacterLimit") or model.constraints.get("prompt_character_limit")
        if limit and len(prompt) > limit:
            raise ValueError(f"Image prompt exceeds {limit:,} characters.")
        images = []
    if not model.model_id:
        raise ValueError("Choose a Venice image model.")
    return model, images


def generate_still(project, plan, api_key, text_models, edit_models, cancel, *, workspace=None, regenerate=False):
    """Generate a missing image using Venice and publish only validated image data."""
    path, prompt, references = plan
    if not regenerate and usable_image(path):
        return path
    if cancel.is_set():
        raise OperationCancelled("Image generation cancelled.")
    settings = project.settings
    model, images = validate_still_request(project, plan, text_models, edit_models, workspace=workspace)
    budget = ProjectBudget(project.paths.root, "Music Slideshow")
    if references:
        ratios = model.aspect_ratios if len(images) == 1 else model.constraints.get("aspectRatios") or ()
        ratio = settings["aspect_ratio"] if settings["aspect_ratio"] in ratios else None
        resolution = settings["image_resolution"] if settings["image_resolution"] in model.resolutions else None
        if len(images) == 1:
            result = edit_image(images[0], prompt, model=model, api_key=api_key, aspect_ratio=ratio,
                                resolution=resolution, safe_mode=settings.get("safe_mode"), budget=budget)
        else:
            encoded = [base64.b64encode(image.data).decode("ascii") for image in images]
            payload = {"modelId": model.model_id, "prompt": prompt, "images": encoded, "output_format": "png"}
            if settings.get("safe_mode") is not None:
                payload["safe_mode"] = settings["safe_mode"]
            if ratio:
                payload["aspect_ratio"] = ratio
            if resolution:
                payload["resolution"] = resolution
            key = require_venice_api_key(api_key)
            response = requests.post(f"{API_BASE_URL}/image/multi-edit", json=payload,
                headers={"Authorization": f"Bearer {key}", "Accept": "image/png"}, timeout=(30, 240))
            if not response.ok:
                raise RuntimeError(f"Venice returned HTTP {response.status_code}: {response.text[:1500]}")
            budget.image(response, "image/multi-edit", payload, model.pricing)
            result = EditImage.from_bytes(response.content)
    else:
        result = generate_text_image(settings, prompt, model, api_key, budget=budget)
    result.validate_generated_pixels()
    if regenerate and cancel.is_set():
        raise OperationCancelled("Image regeneration cancelled. The previous scene was kept.")
    # Save each completed scene immediately, including the last one before a cancellation.
    slide = next((item for number, item in enumerate(project.slides, 1)
                  if project.scene_path(number) == path), None)
    if slide is None:
        result.save(path)
    else:
        _publish_scene(project, slide, path, result)
    if cancel.is_set():
        raise OperationCancelled("Image generation cancelled after saving the completed still.")
    return path


def _publish_scene(project, slide, path, image):
    """Publish a validated scene and its project record, rolling back a failed save."""
    previous = slide.generated_path
    revision = slide.revision
    archive = None
    if path.exists() or path.is_symlink():
        if project.resolve(previous) != path or slide.image_path:
            raise FileExistsError(f"Cannot replace unrelated slide media: {path}")
        archive = _archive_scene(project, path)
    try:
        image.save(path)
        slide.generated_path = stored_project_path(path, project.paths.root)
        if archive:
            slide.revision += 1
        save_project(project.file, project.payload())
    except Exception:
        slide.generated_path = previous
        slide.revision = revision
        if archive:
            if path.exists() and archive.samefile(path):
                archive.unlink()
            else:
                archive.replace(path)
        else:
            path.unlink(missing_ok=True)
        raise


def prepare_music(project, mode, cancel, progress):
    """Extract vocals and optionally align the supplied lyrics to local transcription."""
    audio = project.resolve(project.settings["audio_path"])
    if not audio or not audio.is_file():
        raise ValueError("Choose a soundtrack first.")
    vocals = project.resolve(project.settings["vocal_path"])
    if not vocals or not vocals.is_file():
        progress("Separating vocals with Demucs…")
        with tempfile.TemporaryDirectory(dir=project.paths.temporary) as directory:
            result = extract_vocals(audio, directory, cancel)
            project.settings["vocal_path"] = project.import_asset(result, project.paths.audio)
        vocals = project.resolve(project.settings["vocal_path"])
        project.save()
    if mode == "subtitles":
        progress("Transcribing vocals and aligning lyrics…")
        words = transcribe_words(vocals, project.settings["whisper_model"], cancel)
        lyrics = project.settings["lyrics_text"].strip()
        cues = align_lyrics_to_words(lyrics, words) if lyrics else cues_from_words(words)
        if not lyrics:
            project.settings["lyrics_text"] = "\n".join(cue.text for cue in cues)
        project.settings["srt_text"] = format_srt(cues)
        project.save()


def _slide_input(path):
    """Read a video once or loop a still at the project frame rate."""
    if Path(path).suffix.lower() == ".mp4":
        return ["-i", path]
    return ["-loop", "1", "-framerate", str(FPS), "-i", path]


def _render_slide(ffmpeg, image, output, frames, size, fade, cancel, caption_filter="", *,
                  transition="fade_in_out", next_image=None, next_frames=0):
    """Encode a slide, holding the last frame of a short clip until the scheduled cut."""
    duration = frames / FPS
    # Limit the overlap to half of either slide and FFmpeg's 60-second xfade limit.
    overlap = 0
    if next_image and transition not in ("fade_in_out", "cut"):
        overlap = min(round(min(max(0.0, fade), 60) * FPS), frames // 2, next_frames // 2)
    blending = overlap > 1
    pixel_format = "yuv444p" if blending else "yuv420p"
    frame_filter = f"{title_frame_filter(size)},fps={FPS},format={pixel_format}"
    filters = [frame_filter]
    if Path(image).suffix.lower() == ".mp4":
        filters.insert(0, "setpts=PTS-STARTPTS")
        filters.append("tpad=stop_mode=clone:stop=-1")
    if caption_filter:
        filters.append(caption_filter)

    command = [ffmpeg, "-nostdin", "-y", *_slide_input(image)]
    if blending:
        # Hold the incoming clip's first frame during the transition so its motion
        # starts at the scheduled boundary, just as it does for a cut.
        incoming = frame_filter
        if Path(next_image).suffix.lower() == ".mp4":
            incoming += ",trim=end_frame=1,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop=-1"
        graph = (f"[0:v]{','.join(filters)}[outgoing];[1:v]{incoming}[incoming];"
                 f"[outgoing][incoming]xfade=transition={transition}:duration={overlap / FPS:.6f}:"
                 f"offset={(frames - overlap) / FPS:.6f},format=yuv420p[video]")
        command.extend([*_slide_input(next_image), "-filter_complex", graph, "-map", "[video]"])
    else:
        if transition == "fade_in_out":
            fade = min(max(0.0, fade), duration / 2)
            if fade >= 1 / FPS:
                filters.extend((f"fade=t=in:st=0:d={fade:.6f}",
                                f"fade=t=out:st={duration-fade:.6f}:d={fade:.6f}"))
        command.extend(["-map", "0:v:0", "-vf", ",".join(filters)])
    run_cancellable([*command, "-frames:v", str(frames), "-an",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", output], cancel)


def render_slideshow(project, images, title, cancel, progress):
    """Render stills and clips with transitions, soundtrack and subtitles to an MP4."""
    settings = project.settings
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Install FFmpeg before rendering.")
    audio = project.resolve(settings["audio_path"])
    if not audio or not audio.is_file():
        raise ValueError("Choose an MP3 or WAV soundtrack.")
    seconds = probe_audio_duration(audio)
    frames = timeline_frames(project.slides, seconds)
    if len(images) != len(frames):
        raise ValueError("Choose an image or video for every slide before rendering.")
    transition = settings.get("transition", DEFAULTS["transition"])
    if transition not in TRANSITIONS:
        raise ValueError(f"Unsupported slideshow transition: {transition}")
    fade = float(settings["fade_seconds"])
    if not math.isfinite(fade):
        raise ValueError("Choose a finite transition duration.")
    if title and Path(title).suffix.lower() == ".mp4":
        # Finish the entire video before the song starts, even for a fractional frame.
        title_frames = math.ceil(probe_video_duration(title) * FPS - 1e-9)
    else:
        title_frames = round(float(settings["title_seconds"]) * FPS) if title else 0
    if title and title_frames < 1:
        raise ValueError("Choose a positive title duration.")
    offset = title_frames / FPS
    cues = parse_srt(settings["srt_text"]) if settings["srt_text"].strip() else []
    if cues:
        validate_cues(cues, media_duration=seconds)
    if settings["burn_subtitles"] and not cues:
        raise ValueError("Generate or import the song subtitles before enabling subtitle burn-in.")
    size = frame_size(settings)
    sources = [*images, title] if title else images
    if any(Path(path).resolve() == project.output_path.resolve() for path in sources):
        raise ValueError("Choose a different clip. The slideshow cannot replace its own source video.")
    project.paths.create()
    with tempfile.TemporaryDirectory(prefix=".slideshow-", dir=project.paths.root) as directory:
        temp = Path(directory)
        files = []
        if title:
            caption = normalize_caption_text(settings["title_caption"])
            caption_style = ""
            if caption:
                title_srt = temp / "title.srt"
                title_srt.write_text(format_srt([SubtitleCue(0, offset, caption)]), encoding="utf-8")
                caption_style = subtitle_filter(title_srt, settings["font_name"], settings["font_size"],
                                                title_caption_alignment(settings["title_alignment"]))
            clip = temp / "title.mp4"
            _render_slide(ffmpeg, title, clip, title_frames, size, fade, cancel, caption_style,
                          transition=transition, next_image=images[0], next_frames=frames[0])
            files.append((clip, title_frames))
        for index, (image, count) in enumerate(zip(images, frames), 1):
            if cancel.is_set():
                raise OperationCancelled("Slideshow rendering cancelled.")
            progress(f"Rendering slide {index} of {len(images)}…")
            clip = temp / f"slide-{index:04d}.mp4"
            _render_slide(ffmpeg, image, clip, count, size, fade, cancel, transition=transition,
                          next_image=images[index] if index < len(images) else None,
                          next_frames=frames[index] if index < len(frames) else 0)
            files.append((clip, count))
        playlist = temp / "concat.txt"
        playlist.write_text("".join(f"file '{clip.name}'\nduration {count / FPS:.6f}\n"
                                    for clip, count in files), encoding="utf-8")
        stitched = temp / "slideshow.mp4"
        run_cancellable([ffmpeg, "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", playlist,
                         "-c", "copy", stitched], cancel)
        progress("Installing the original soundtrack…")
        mixed = temp / "mixed.mp4"
        mux_project_audio(stitched, mixed, str(audio), True, audio_delay_seconds=offset,
                          cancel_event=cancel, match_video_duration=True)
        final = mixed
        if cues:
            final_srt = temp / "video.srt"
            final_srt.write_text(format_srt(offset_cues(cues, offset)), encoding="utf-8")
            if settings["burn_subtitles"]:
                progress("Burning synchronized song subtitles…")
                final = temp / "captioned.mp4"
                burn_subtitles(mixed, final_srt, final, settings["font_name"], settings["font_size"], cancel)
        if cancel.is_set():
            raise OperationCancelled("Slideshow rendering cancelled.")
        destination = project.output_path
        if not final.is_file() or final.stat().st_size == 0:
            raise RuntimeError("FFmpeg did not create the slideshow video.")
        os.replace(final, destination)
        rendered_srt = project.paths.metadata / f"{project.slug}-rendered.srt"
        if cues:
            _atomic_text(rendered_srt, final_srt.read_text(encoding="utf-8"))
        else:
            rendered_srt.unlink(missing_ok=True)
    return destination
