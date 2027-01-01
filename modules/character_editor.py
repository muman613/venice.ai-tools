"""Single-image and turnaround generation and project-library discovery for Character Editor."""

import json
import math
from pathlib import Path

from modules.image_edit import EditImage, edit_image
from modules.music_video import ProjectPaths
from modules.slideshow_project import generate_text_image, text_image_payload
from modules.venice_credentials import has_venice_credentials
from modules.venice_pricing import image_unit_price
from modules.video_project import project_document_root


VIEWS = {
    "Front": "image_path",
    "Side": "side_image_path",
    "Back": "back_image_path",
}
VIEW_DIRECTIONS = {
    "Front": "straight-on front view, face and torso facing the camera",
    "Side": "strict 90-degree side profile, the entire body facing left",
    "Back": "straight-on rear view, the entire body facing away from the camera",
}


def character_project_paths(project_file):
    """Resolve a supported project document to its character-library root."""
    file = Path(project_file).expanduser().resolve(strict=True)
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Choose an existing Venice or Suno project JSON file.")
    if isinstance(data.get("scenes"), list) and ("project_name" in data or "video_model" in data):
        return ProjectPaths(project_document_root(file, data))
    # Generator projects keep their cast beside the JSON even when exports move.
    if (data.get("version") == 1 and isinstance(data.get("model"), dict)
            and isinstance(data.get("renders"), list) and "name" in data and "output_directory" in data):
        return ProjectPaths(file.parent)
    if data.get("project_type") in ("venice-slideshow", "suno-music", "venice-reference-to-image"):
        return ProjectPaths(file.parent)
    raise ValueError("Choose a video, slideshow, Suno music or Reference to Image project JSON file.")


def view_prompt(character, view, *, use_reference=None):
    """Compose a single subject or turnaround prompt with optional reference guidance."""
    if view not in VIEWS:
        raise ValueError(f"Choose one of the character views: {', '.join(VIEWS)}.")
    identity = "\n".join(part for part in (character.name, character.description, character.generation_prompt) if part)
    if character.single_image:
        if view != "Front":
            raise ValueError("Single image mode uses only the primary image.")
        reference = ("Preserve the subject's shape, proportions, materials and distinguishing features "
                     "from the supplied image. " if use_reference else "")
        return (f"{identity}\n\nCreate one reference image showing the entire subject. "
                f"{reference}Use a clear composition and a plain background. "
                "Show one view without text, labels or watermarks.").strip()
    if use_reference is None:
        use_reference = view != "Front"
    reference = ("Match the supplied reference image exactly in identity, clothing, colors, proportions, "
                 "art style and lighting. Change the camera-facing direction as requested. " if use_reference else "")
    identity_prompt = f"Character design:\n{identity}\n\n" if identity else ""
    return (f"{identity_prompt}"
            f"Create one full-body character reference image: {VIEW_DIRECTIONS[view]}. "
            f"{reference}Show the entire character from head to feet, in a neutral standing pose, "
            "centered at the same scale on a plain neutral background. "
            "Show exactly one character and one view, without text, labels or watermarks.")


def generation_settings(model, aspect_ratio, *, resolution=None, safe_mode=False):
    """Choose model-aware text-image sizing and validate the requested framing."""
    constraints = model.constraints
    ratios = constraints.get("aspectRatios") or constraints.get("aspect_ratios") or ()
    if ratios and aspect_ratio not in ratios:
        raise ValueError(f"{model.model_id} does not support {aspect_ratio}. Choose a supported aspect ratio.")
    resolutions = constraints.get("resolutions") or model.pricing.get("resolutions") or model.pricing.get("quality") or ()
    if resolution and resolutions and resolution not in resolutions:
        raise ValueError(f"{model.model_id} does not support {resolution}. Choose a supported resolution.")
    sizing = "resolution" if resolution else "auto"
    resolution = resolution or constraints.get("defaultResolution") or next(iter(resolutions), "1K")
    return {"image_sizing": sizing, "image_resolution": resolution, "aspect_ratio": aspect_ratio,
            "safe_mode": safe_mode, "quality": constraints.get("defaultQuality") or "high"}


def estimate_character_costs(text_model, edit_model, aspect_ratio, missing, *, resolution=None):
    """Return base USD estimates for the front, all three views and the missing views.

    Each estimate is None if a required model price is unavailable. A missing
    side or back costs one edit when a usable front is already present.
    """
    try:
        settings = generation_settings(text_model, aspect_ratio, resolution=resolution) if text_model else None
    except ValueError:
        settings = None
    front = None
    if settings is not None:
        payload = text_image_payload(settings, "", text_model)
        front, _ = image_unit_price(text_model.pricing, payload)
    edit = edit_model.base_price() if edit_model else None
    if front is not None and (not math.isfinite(front) or front < 0):
        front = None
    if edit is not None and (not math.isfinite(edit) or edit < 0):
        edit = None
    total = front + 2 * edit if front is not None and edit is not None else None
    remaining = 0.0
    for view in missing:
        price = front if view == "Front" else edit
        if price is None:
            remaining = None
            break
        remaining += price
    return front, total, remaining


def character_image_has_detail(image):
    """Check a decoded view for visible detail beyond a flat color or smooth gradient."""
    return image.has_visible_detail()


def _check_generated_view(view, image, *, single_image=False):
    if not character_image_has_detail(image):
        label = "image" if single_image else f"{view.lower()} view"
        if image.blurred:
            raise ValueError(f"Venice reported that the {label} was blurred. "
                             "The result has no visible detail.")
        raise ValueError(f"Venice returned a {label} with no visible detail. "
                         "Choose another model or import a reference image.")
    return image


def _edit_character_view(reference, prompt, edit_model, api_key, aspect_ratio, safe_mode, budget):
    ratio = aspect_ratio if aspect_ratio in edit_model.aspect_ratios else None
    return edit_image(reference, prompt, model=edit_model, api_key=api_key, aspect_ratio=ratio,
                      safe_mode=safe_mode, budget=budget)


def generate_character_view(character, view, reference, edit_model, api_key, *, aspect_ratio="9:16",
                            safe_mode=False, budget=None):
    """Generate a single image or one turnaround view from a decoded reference or image path.

    Character identity text is optional. Turnarounds include the viewing direction.
    Both layouts include instructions to preserve the supplied reference's appearance.
    Return the generated EditImage without modifying the character definition.
    """
    if not has_venice_credentials(api_key):
        raise ValueError("Enter VENICE_API_KEY to generate character views.")
    if not isinstance(reference, EditImage):
        reference = EditImage.from_file(reference)
    if not character_image_has_detail(reference):
        raise ValueError("The reference image has no visible detail. Choose a different image.")
    prompt = view_prompt(character, view, use_reference=True)
    image = _edit_character_view(reference, prompt, edit_model, api_key, aspect_ratio, safe_mode, budget)
    return _check_generated_view(view, image, single_image=character.single_image)


def generate_character_views(character, text_model, edit_model, api_key, *, aspect_ratio="9:16",
                             existing=None, on_view=None, front_only=False, resolution=None,
                             safe_mode=False, front_prompt=None, budget=None):
    """Generate one image or a turnaround, using the same front reference for both edits.

    With single_image or front_only=True, return only the primary image under "Front".
    A supplied front_prompt replaces the composed text for the front request.
    Existing decoded images can be supplied to complete an incomplete turnaround.
    A supplied front reference allows completion without identity text or a text model.
    The optional on_view(view, image) callback receives each newly completed view,
    allowing the caller to retain successful results even if a later request fails.
    Return a dictionary of the requested view names and their decoded EditImage values.
    """
    targets = ("Front",) if character.single_image or front_only else tuple(VIEWS)
    images = {view: image for view, image in (existing or {}).items() if view in targets}
    if "Front" not in images and front_prompt is not None and not front_prompt.strip():
        raise ValueError("Enter a generation prompt for the image.")
    if "Front" not in images and front_prompt is None and (not character.name.strip() or not (
            character.description.strip() or character.generation_prompt.strip())):
        raise ValueError("Enter a character name and a description or generation prompt.")
    if not has_venice_credentials(api_key):
        raise ValueError("Enter VENICE_API_KEY to generate character views.")
    settings = None
    if "Front" not in images:
        settings = generation_settings(text_model, aspect_ratio, resolution=resolution, safe_mode=safe_mode)
    if "Front" in images and len(images) < len(targets) and not character_image_has_detail(images["Front"]):
        raise ValueError("The front view has no visible detail. Import or regenerate the front view first.")
    prompts = {view: view_prompt(character, view) for view in targets}
    if front_prompt is not None:
        prompts["Front"] = front_prompt.strip()
    for view in targets[1:]:
        if view not in images and (not edit_model.model_id or len(prompts[view]) > edit_model.prompt_limit):
            raise ValueError(f"Choose a view editing model and keep the {view.lower()} prompt within its limit.")
    for view in targets:
        if view in images:
            continue
        if view == "Front":
            image = generate_text_image(settings, prompts[view], text_model, api_key, budget=budget)
        else:
            image = _edit_character_view(images["Front"], prompts[view], edit_model, api_key, aspect_ratio,
                                         safe_mode, budget)
        images[view] = _check_generated_view(view, image, single_image=character.single_image)
        if on_view:
            on_view(view, image)
    return images
