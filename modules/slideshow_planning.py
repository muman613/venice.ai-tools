"""Write one Venice image prompt for each eligible slide on an existing timeline."""

from __future__ import annotations

from modules.music_video import parse_srt, validate_cues
from modules.scene_planning import plan_prompts, timed_windows
from modules.slideshow_project import FPS, timeline_frames
from modules.venice_budget import ProjectBudget


def slide_windows(project, characters):
    """Map song-relative lyric excerpts to the exact slide intervals used by the renderer."""
    settings = project.settings
    seconds = settings["audio_seconds"]
    frames = timeline_frames(project.slides, seconds)
    cues = parse_srt(settings["srt_text"])
    if settings["lyrics_text"].strip() and not cues:
        raise ValueError("Generate or import a song-relative SRT in Lyrics & Subtitles first.")
    validate_cues(cues, seconds)
    intervals = []
    start = 0
    for count in frames:
        intervals.append((start / FPS, (start + count) / FPS))
        start += count
    locked = {number for number, slide in enumerate(project.slides, 1) if slide.image_path}
    return timed_windows(project.slides, intervals, cues, characters, unit="slide", locked=locked)


def plan_image_prompts(project, characters, api_key, cancel, progress, *, replace_existing=False):
    """Return a validated mapping of one-based slide numbers to prompts without editing the project."""
    windows = slide_windows(project, characters)
    settings = project.settings
    has_direction = any(settings[key].strip() for key in ("overall_style", "planning_brief", "title_prompt"))
    if not has_direction and not any(window["lyrics"] or window.get("direction") for window in windows):
        raise ValueError("Enter a planning brief or overall style, or supply timed lyrics.")
    instructions = (
        "Plan a coherent music slideshow. Write one concrete, self-contained still-image prompt "
        "for each requested slide. Each slide holds one scene for its entire display window. "
        "Never divide a slide into shots or change its timing. Use the creative brief, overall style "
        "and scene directions for continuity. Describe a subject, setting, composition and lighting. "
        "Avoid timing instructions. Keep each prompt under 65 words."
    )
    context = {"brief": settings.get("planning_brief", ""), "overall_style": settings["overall_style"],
               "title_visual": settings["title_prompt"], "aspect_ratio": settings["aspect_ratio"],
               "song_seconds": settings["audio_seconds"]}
    return plan_prompts(windows, context, instructions, "slide", api_key, cancel, progress,
                        budget=ProjectBudget(project.paths.root, "Music Slideshow"), replace_existing=replace_existing)
