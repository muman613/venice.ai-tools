"""Suno music project documents and resumable generation/download operations."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
from mutagen.id3 import APIC, PictureType
from mutagen.mp3 import MP3

from modules.document_queue import project_creation, write_new_file
from modules.image_edit import EditImage
from modules.music_video import OperationCancelled, ProjectPaths, run_cancellable, stored_project_path
from modules.slideshow_project import DEFAULT_TEXT_MODEL, TextImageModel, generate_text_image
from modules.venice_budget import ProjectBudget
from modules.suno_library import download_state, metadata, row_of, track_duration
from modules.suno_mcp import connect_suno, describe_error
from modules.video_project import project_slug, save_project

PROJECT_SUFFIX = ".suno-music-project.json"
LYRICS_LIMIT = 5000
STYLE_LIMIT = 1000
DEFAULT_DRAFT = {
    "mode": "simple", "description": "", "title": "", "lyrics": "", "style": "",
    "instrumental": False, "model": "", "duration": 0, "format": "mp3",
    "venice_model": "", "songwriting": None,
}


def utc_now():
    """Return the current UTC timestamp for a saved generation."""
    return datetime.now(timezone.utc).isoformat()


def generation_arguments(draft):
    """Validate a song form and build the corresponding Suno audio-create arguments."""
    title = draft.get("title", "").strip()
    description = draft.get("description", "").strip()
    lyrics = draft.get("lyrics", "").strip()
    style = draft.get("style", "").strip()
    instrumental = bool(draft.get("instrumental"))
    duration = int(draft.get("duration") or 0)
    if duration and not 15 <= duration <= 360:
        raise ValueError("Choose a target duration between 15 and 360 seconds, or Auto.")
    args = {"instrumental": instrumental}
    if draft.get("mode") == "simple":
        if not description and not instrumental:
            raise ValueError("Enter a description for the song.")
        if description:
            args["description"] = description
    elif draft.get("mode") == "custom":
        if not lyrics and not instrumental:
            raise ValueError("Enter custom lyrics or select Instrumental.")
        if lyrics and not instrumental:
            args["lyrics"] = lyrics
        if style:
            args["style"] = style
    else:
        raise ValueError("Choose Simple or Custom mode.")
    if title:
        args["title"] = title
    if duration:
        args["duration"] = duration
    if draft.get("model"):
        args["model"] = draft["model"]
    for key, maximum in (("title", 256), ("description", 3000), ("lyrics", LYRICS_LIMIT), ("style", STYLE_LIMIT)):
        if len(args.get(key, "")) > maximum:
            raise ValueError(f"{key.title()} must contain at most {maximum:,} characters.")
    return args


def subtitle_lyrics(lyrics):
    """Prepare sung lyric lines for video subtitle alignment, omitting Suno directions."""
    lines = []
    for line in lyrics.splitlines():
        sung = re.sub(r"\[(?:[^\[\]]|\[[^\[\]]*\])*\]", "", line).strip()
        if sung or not line.strip():
            lines.append(sung)
    text = "\n".join(lines).strip()
    return text + "\n" if text else ""


def _write_lyrics_export(directory, filename, text, saved_path=None, previous_digest=None):
    """Atomically publish lyrics while preserving other or externally edited files."""
    directory.mkdir(parents=True, exist_ok=True)
    default = directory / filename
    destination = saved_path if saved_path and saved_path.parent == directory else default
    contents = text.encode("utf-8")
    number = 2
    while destination.exists() or destination.is_symlink():
        if destination.is_file() and not destination.is_symlink():
            existing = destination.read_bytes()
            if existing == contents:
                return destination
            if destination == saved_path and hashlib.sha256(existing).hexdigest() == previous_digest:
                break
        destination = directory / f"{default.stem}-{number}.txt"
        number += 1
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(contents)
            output.close()
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    return destination


@dataclass
class MusicProject:
    """A portable JSON document with generation history and project-relative files."""

    file: Path
    data: dict

    @property
    def paths(self):
        """Return the established media directories beneath the project file."""
        return ProjectPaths(self.file.parent)

    @property
    def slug(self):
        """Return the filesystem-safe project prefix."""
        return project_slug(self.data["project_name"])

    @classmethod
    def create(cls, parent, name):
        """Create a new music project and its audio, metadata and character directories."""
        parent = Path(parent).expanduser().resolve(strict=True)
        if not parent.is_dir():
            raise NotADirectoryError(parent)
        slug = project_slug(name)
        folders = ("metadata", "characters", "characters/images")
        with project_creation(parent, name, suffix=PROJECT_SUFFIX, folders=folders,
                              matches=lambda data: data.get("project_type") == "suno-music") as root:
            file = root / f"{slug}{PROJECT_SUFFIX}"
            project = cls(file, {"version": 2, "project_type": "suno-music", "project_name": name.strip(),
                                 "output_directory": ".", "draft": deepcopy(DEFAULT_DRAFT), "generations": []})
            write_new_file(file, (json.dumps(project.data, indent=2) + "\n").encode("utf-8"))
            return project

    @classmethod
    def read(cls, file):
        """Read a saved music project without creating directories or exporting lyrics."""
        file = Path(file).expanduser().resolve(strict=True)
        data = json.loads(file.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("project_type") != "suno-music"
                or data.get("version") != 2 or not isinstance(data.get("generations"), list)
                or not isinstance(data.get("draft"), dict) or not str(data.get("project_name", "")).strip()):
            raise ValueError("This is not a supported Suno music project.")
        data["draft"] = {**DEFAULT_DRAFT, **data["draft"]}
        return cls(file, data)

    @classmethod
    def load(cls, file):
        """Read a saved music project and restore its resource directories."""
        project = cls.read(file)
        project.paths.audio.mkdir(parents=True, exist_ok=True)
        project.paths.metadata.mkdir(parents=True, exist_ok=True)
        project.paths.character_images.mkdir(parents=True, exist_ok=True)
        if project._export_lyrics():
            save_project(project.file, project.data)
        return project

    def save(self):
        """Export the lyrics and atomically update the project document."""
        self._export_lyrics()
        save_project(self.file, self.data)

    def _export_lyrics(self):
        changed = False
        metadata = self.paths.metadata
        draft = self.data["draft"]
        lyrics = ""
        if draft.get("mode") == "custom" and not draft.get("instrumental"):
            lyrics = subtitle_lyrics(draft.get("lyrics", ""))
        # Library lyrics retain Suno's section labels and belong to a single track.
        # They must never replace the current draft's lyrics.
        for record in self.data["generations"]:
            request = record["request"]
            if record.get("source") == "library":
                if request.get("lyrics") and record.get("clips"):
                    changed |= self._export_library_lyrics(record, 1, record["clips"][0], request["lyrics"])
                continue
            for index, clip in enumerate(record.get("clips", []), 1):
                if clip.get("library_lyrics"):
                    changed |= self._export_library_lyrics(record, index, clip, clip["library_lyrics"])
            text = subtitle_lyrics(request.get("lyrics", "")) if not request.get("instrumental") else ""
            if not text:
                continue
            saved = record.get("lyrics_path")
            destination = _write_lyrics_export(metadata, f"{self.slug}-{record['number']:03d}-lyrics.txt", text,
                                               self.paths.root / saved if saved else None)
            relative = stored_project_path(destination, self.paths.root)
            if saved != relative:
                record["lyrics_path"] = relative
                changed = True

        # The unnumbered file follows the latest saved vocal draft. If there are no
        # draft lyrics, retain the most recent vocal request for older projects.
        previous = self.data.get("lyrics_export") or {}
        if not lyrics and not previous:
            for record in reversed(self.data["generations"]):
                if record.get("source") == "library":
                    continue
                request = record["request"]
                if not request.get("instrumental"):
                    lyrics = subtitle_lyrics(request.get("lyrics", ""))
                    if lyrics:
                        break
        if lyrics:
            saved = previous.get("path")
            destination = _write_lyrics_export(metadata, "lyrics.txt", lyrics,
                                               self.paths.root / saved if saved else None, previous.get("digest"))
            export = {"path": stored_project_path(destination, self.paths.root),
                      "digest": hashlib.sha256(lyrics.encode("utf-8")).hexdigest()}
            if export != previous:
                self.data["lyrics_export"] = export
                changed = True
        return changed

    def _export_library_lyrics(self, record, index, clip, lyrics):
        directory = self.paths.root / "text"
        entry = record if record.get("source") == "library" else clip
        stem = self.destination(record, index, clip, "mp3").stem
        saved = entry.get("lyrics_path")
        destination = _write_lyrics_export(directory, f"{stem}-lyrics.txt", lyrics.rstrip("\n") + "\n",
                                           self.paths.root / saved if saved else None)
        entry["lyrics_path"] = stored_project_path(destination, self.paths.root)
        return entry["lyrics_path"] != saved

    def find_take(self, track_id):
        """Return the record, one-based take number and clip for a Suno ID, or None."""
        for record in self.data["generations"]:
            for index, clip in enumerate(record["clips"], 1):
                if clip.get("id") == track_id:
                    return record, index, clip
        return None

    def new_generation(self, draft):
        """Record a new request and billing-safe idempotency key before submission."""
        request = generation_arguments(draft)
        request["idempotency_key"] = str(uuid.uuid4())
        output_format = draft.get("format", "mp3")
        if output_format not in ("mp3", "wav", "both"):
            raise ValueError("Choose MP3, WAV, or both.")
        generations = self.data["generations"]
        record = {
            "number": max((item["number"] for item in generations), default=0) + 1,
            "created_at": utc_now(), "status": "queued", "request": request,
            "formats": ["mp3", "wav"] if output_format == "both" else [output_format],
            "clips": [], "last_error": "",
        }
        if draft.get("mode") == "custom" and draft.get("songwriting"):
            record["songwriting"] = deepcopy(draft["songwriting"])
        self.data["draft"] = deepcopy(draft)
        generations.append(record)
        try:
            self.save()
        except Exception:
            generations.pop()
            raise
        return record

    def destination(self, record, index, clip, format):
        """Build a stable path for a specific generated version and audio format."""
        safe_id = project_slug(str(clip["id"]))[:12]
        filename = f"{self.slug}-{record['number']:03d}-take-{index:02d}-{safe_id}.{format}"
        return self.paths.audio / filename

    def resolve_output(self, relative_path):
        """Resolve a saved output only if it belongs to the project's audio directory."""
        path = (self.paths.root / relative_path).resolve()
        if not path.is_relative_to(self.paths.audio.resolve()):
            raise ValueError("The audio output is outside the project directory.")
        return path

    def resolve_cover(self, relative_path):
        """Resolve a saved cover within the project's images directory."""
        path = (self.paths.root / relative_path).resolve()
        if not path.is_relative_to(self.paths.images.resolve()):
            raise ValueError("The cover is outside the project's images directory.")
        return path


def result_data(result):
    """Decode the JSON data returned by Suno's MCP tools."""
    data = result.structured_content
    if not isinstance(data, dict) or not data:
        for block in result.content:
            if block.type == "text":
                try:
                    data = json.loads(block.text)
                except (ValueError, TypeError):
                    continue
                if isinstance(data, dict):
                    break
    if not isinstance(data, dict):
        text = next((block.text for block in result.content if block.type == "text"), "")
        raise RuntimeError(text or "Suno returned no JSON result.")
    if result.is_error and data.get("status") not in ("requires_credit", "processing") \
            and not data.get("requires_credit"):
        raise RuntimeError(str(data.get("message") or data.get("error") or data))
    return data


async def call_suno(session, name, arguments=None):
    """Invoke a Suno MCP tool and decode its result."""
    return result_data(await session.call_tool(name, arguments or {}, read_timeout_seconds=120))


async def account_models(cancel=None):
    """Return the model labels permitted on the authorized account."""
    async with connect_suno(cancel=cancel) as session:
        result = await call_suno(session, "account-usage")
        return result.get("allowed_models", [])


def _record_clips(result):
    ids = result.get("clip_ids")
    if not isinstance(ids, list) or not ids:
        ids = [clip.get("id") for clip in result.get("clips", []) if isinstance(clip, dict)]
    if not ids and result.get("id"):
        ids = [result["id"]]
    if not ids or any(not isinstance(item, str) or not item for item in ids):
        raise RuntimeError("Suno returned no generated clip IDs. Resume to recover the original request.")
    return [{"id": clip_id, "status": "queued", "title": "", "outputs": {}}
            for clip_id in dict.fromkeys(ids)]


def _merge_clip(clip, result):
    for key in ("status", "title", "duration", "duration_seconds", "moderation_warning", "error"):
        if key in result:
            clip[key] = result[key]
    if isinstance(result.get("metadata"), dict):
        metadata = result["metadata"]
        if "duration" in metadata and "duration" not in clip:
            clip["duration"] = metadata["duration"]


def _check_cancel(cancel):
    if cancel.is_set():
        raise OperationCancelled("Paused. Use Resume to continue this generation.")


async def _wait(cancel, seconds):
    if await asyncio.to_thread(cancel.wait, seconds):
        _check_cancel(cancel)


def valid_audio_file(path, format):
    """Check a downloaded MP3 or WAV signature before publishing it in a project."""
    try:
        with Path(path).open("rb") as audio:
            header = audio.read(12)
    except OSError:
        return False
    if len(header) < 12:
        return False
    if format == "wav":
        return header[:4] in (b"RIFF", b"RF64") and header[8:12] == b"WAVE"
    return header.startswith(b"ID3") or (header[0] == 0xFF and header[1] & 0xE0 == 0xE0)


def cover_prompt(record, clip):
    """Suggest an editable square cover prompt using the selected take's original request."""
    request = record["request"]
    title = clip.get("title") or request.get("title")
    lines = ["Create square album cover artwork with a striking focal point. No lettering or logos."]
    if title:
        lines.append(f"Song title: {title}")
    idea = request.get("description") or (record.get("songwriting") or {}).get("prompt")
    if idea:
        lines.append(idea)
    if request.get("style"):
        lines.append(request["style"])
    if lyrics := subtitle_lyrics(request.get("lyrics", "")):
        lines.append(f"Lyric excerpt: {lyrics[:600]}")
    return "\n".join(lines)


def cover_audio(project, clip):
    """Return the take's usable audio path and format, preferring MP3 over WAV."""
    for format in ("mp3", "wav"):
        relative = clip.get("outputs", {}).get(format, {}).get("path")
        if relative:
            path = project.resolve_output(relative)
            if valid_audio_file(path, format):
                return path, format
    raise FileNotFoundError("Download an MP3 or WAV for this take before adding cover art.")


def _tag_mp3(source, format, destination, image):
    # Stage the entire edit next to the destination so a failed conversion or tag write
    # cannot damage the original audio. Mutagen leaves the compressed audio frames intact.
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        staged = Path(directory) / "cover.mp3"
        if format == "mp3":
            shutil.copy2(source, staged)
        else:
            run_cancellable(["ffmpeg", "-loglevel", "error", "-i", source, "-map", "0:a:0",
                             "-c:a", "libmp3lame", "-q:a", "2", staged])
        audio = MP3(staged)
        if audio.tags is None:
            audio.add_tags()
        for picture in audio.tags.getall("APIC"):
            if picture.type == PictureType.COVER_FRONT:
                del audio.tags[picture.HashKey]
        # ID3 identifies pictures by description, so avoid replacing a back cover
        # that happens to use the same description as the front cover.
        description = "Front cover"
        while f"APIC:{description}" in audio.tags:
            description += " "
        audio.tags.add(APIC(encoding=3, mime="image/jpeg", type=PictureType.COVER_FRONT,
                            desc=description, data=image.data))
        audio.save()
        os.replace(staged, destination)


def embed_cover(project, clip):
    """Embed the saved cover in the take's MP3, creating it from WAV if needed. Return its path."""
    cover = clip["cover"]
    cover["embedded"] = False
    try:
        source, format = cover_audio(project, clip)
        image = EditImage.from_file(project.resolve_cover(cover["path"]))
        if image.format != "JPEG":
            raise ValueError("The saved cover must be a JPEG image.")
        destination = source
        if format == "wav":
            destination = source.with_suffix(".mp3")
            # A WAV-only project may already contain a separate, untracked MP3.
            if destination.exists():
                destination = source.with_name(f"{source.stem}-{uuid.uuid4().hex[:8]}.mp3")
        _tag_mp3(source, format, destination, image)
        if format == "wav":
            clip["outputs"]["mp3"] = {
                "status": "complete", "path": stored_project_path(destination, project.paths.root),
                "source": "wav",
            }
        cover["embedded"] = True
        cover.pop("error", None)
    except Exception as exc:
        cover["error"] = str(exc)
        raise
    finally:
        project.save()
    return destination


def generate_cover(project, clip, prompt, api_key):
    """Generate a square Venice cover, save it for local retries and return the tagged MP3 path."""
    source, _ = cover_audio(project, clip)
    model = TextImageModel(DEFAULT_TEXT_MODEL, DEFAULT_TEXT_MODEL)
    image = generate_text_image({"image_sizing": "auto", "aspect_ratio": "1:1"}, prompt, model, api_key,
                                budget=ProjectBudget(project.paths.root, "Suno Music Project"))
    path = project.paths.images / f"{source.stem}-cover-{uuid.uuid4().hex[:8]}.jpg"
    image.save(path)
    clip["cover"] = {"path": stored_project_path(path, project.paths.root), "model": model.model_id,
                     "prompt": prompt, "embedded": False}
    project.save()
    return embed_cover(project, clip)


async def fetch_audio(url, destination, format, cancel):
    """Download a signed Suno file atomically, rejecting HTML or incomplete responses."""
    if urlsplit(url).scheme != "https":
        raise ValueError("Suno returned an invalid audio download URL.")
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".part", delete=False) as output:
        temporary = Path(output.name)
        try:
            async with httpx2.AsyncClient(follow_redirects=True, timeout=httpx2.Timeout(30, read=120)) as http:
                async with http.stream("GET", url) as response:
                    if not 200 <= response.status_code < 300:
                        raise RuntimeError(f"Suno audio download returned HTTP {response.status_code}.")
                    if response.url.scheme != "https":
                        raise RuntimeError("Suno redirected the audio download to an insecure URL.")
                    async for chunk in response.aiter_bytes():
                        _check_cancel(cancel)
                        output.write(chunk)
            output.flush()
            if not valid_audio_file(temporary, format):
                raise RuntimeError(f"The downloaded file is not a valid {format.upper()} audio file.")
            os.fsync(output.fileno())
            output.close()
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)


async def import_library_track(project, client, track, audio_format, cancel, approve):
    """Import one library track and its lyrics. Return the saved record or None on declined credit."""
    if audio_format not in ("mp3", "wav"):
        raise ValueError("Choose MP3 or WAV.")
    _check_cancel(cancel)
    track_id = track["id"]
    detail = await client.detail(track_id)
    song = {**track, **detail, "metadata": {**metadata(track), **metadata(detail)}}
    info = row_of(song)
    title = str(info["title"] or "Untitled song")
    lyrics = info["lyrics"]
    lyrics = lyrics if isinstance(lyrics, str) and lyrics.strip() else ""
    existing = project.find_take(track_id)
    if existing:
        record, index, clip = existing
    else:
        generations = project.data["generations"]
        number = max((item["number"] for item in generations), default=0) + 1
        index = 1
        clip = {"id": track_id, "title": title, "status": "complete", "outputs": {},
                "duration": track_duration(song), "visibility": info["visibility"]}
        record = {
            "source": "library", "number": number, "created_at": info["created_at"] or utc_now(),
            "status": "complete", "request": {"title": title, "style": info["style"] or ""},
            "formats": [], "clips": [clip], "last_error": "",
        }
    output = clip["outputs"].get(audio_format, {})
    path = project.resolve_output(output["path"]) if output.get("path") else None
    if not path or not valid_audio_file(path, audio_format):
        offer = await client.download_offer(track_id, audio_format, wait=True,
                                            approve=lambda: approve(title, audio_format))
        if download_state(offer) == "requires_credit":
            return None
        path = project.destination(record, index, clip, audio_format)
        if path.exists() or path.is_symlink():
            path = path.with_name(f"{path.stem}-{uuid.uuid4().hex[:8]}{path.suffix}")
        try:
            await fetch_audio(offer["url"], path, audio_format, cancel)
        except OperationCancelled:
            raise
        except Exception as exc:
            # Transport exceptions can contain the private signed URL.
            raise RuntimeError(f"Audio download failed ({type(exc).__name__}).") from None
        clip["outputs"][audio_format] = {"status": "complete", "path": stored_project_path(path, project.paths.root)}
        if audio_format == "mp3" and clip.get("cover"):
            clip["cover"]["embedded"] = False
    if not existing:
        project.data["generations"].append(record)
    if record.get("source") == "library":
        if audio_format not in record["formats"]:
            record["formats"].append(audio_format)
        if lyrics:
            record["request"]["lyrics"] = lyrics
    elif lyrics:
        # A previously generated take can have different lyrics from its original request.
        clip["library_lyrics"] = lyrics
    project.save()
    if audio_format == "mp3" and clip.get("cover") and not clip["cover"].get("embedded"):
        embed_cover(project, clip)
    return record


async def request_audio_download(session, clip_id, format, title, cancel, approve):
    """Request Suno's signed download URL, or return None if a credit is declined."""
    arguments = {"id": clip_id, "format": format}
    confirmed = False
    while True:
        _check_cancel(cancel)
        response = await call_suno(session, "audio-download", arguments)
        if response.get("url"):
            return response["url"]
        status = response.get("status")
        if status == "requires_credit" or response.get("requires_credit") is True:
            if confirmed:
                raise RuntimeError("Suno still requires a download credit after confirmation. Resume to retry.")
            if not approve(title, format):
                return None
            arguments["confirm"] = True
            confirmed = True
        elif status == "processing" or response.get("processing") is True:
            arguments.pop("confirm", None)
            await _wait(cancel, 2)
        else:
            raise RuntimeError(str(response.get("message") or response.get("error") or f"Unexpected download status: {status}"))


async def _download(session, project, record, index, clip, format, cancel, approve, progress):
    previous = clip["outputs"].get(format, {})
    if previous.get("path") and valid_audio_file(project.resolve_output(previous["path"]), format):
        return
    destination = project.destination(record, index, clip, format)
    if not valid_audio_file(destination, format):
        url = await request_audio_download(session, clip["id"], format, clip.get("title") or f"Take {index}",
                                           cancel, approve)
        if not url:
            clip["outputs"][format] = {"status": "requires_credit"}
            project.save()
            return
        progress(f"Downloading take {index} ({format.upper()})…")
        await fetch_audio(url, destination, format, cancel)
    if format == "mp3" and clip.get("cover"):
        clip["cover"]["embedded"] = False
    clip["outputs"][format] = {"status": "complete", "path": stored_project_path(destination, project.paths.root)}
    project.save()


async def run_generation(project, record, cancel, approve, progress):
    """Submit or resume one saved request, wait for its clips and download each requested format."""
    try:
        record["last_error"] = ""
        record["status"] = "working"
        project.save()
        async with connect_suno(cancel=cancel) as session:
            _check_cancel(cancel)
            if not record["clips"]:
                if record.get("source") == "library":
                    raise ValueError("The library record is missing its Suno track ID.")
                submitted = record.get("submission_started_at")
                if submitted and datetime.now(timezone.utc) - datetime.fromisoformat(submitted) >= timedelta(hours=24):
                    raise RuntimeError("The original Suno request is more than 24 hours old. Check your Suno library before creating again.")
                if not submitted:
                    record["submission_started_at"] = utc_now()
                    project.save()
                progress("Submitting song request to Suno (two takes)…")
                record["clips"] = _record_clips(await call_suno(session, "audio-create", record["request"]))
                project.save()
            clips = record["clips"]
            while waiting := [clip for clip in clips if clip.get("status") not in ("complete", "error")]:
                _check_cancel(cancel)
                progress("Waiting for Suno to finish generating your songs…")
                response = await call_suno(session, "audio-wait", {"ids": [clip["id"] for clip in waiting], "until": "complete"})
                results = response.get("clips") or [response]
                by_id = {item.get("id"): item for item in results if isinstance(item, dict)}
                for clip in waiting:
                    result = by_id.get(clip["id"])
                    if result is None:
                        result = await call_suno(session, "audio-retrieve", {"id": clip["id"]})
                    if result.get("error") and not result.get("status"):
                        raise RuntimeError(str(result["error"]))
                    _merge_clip(clip, result)
                project.save()
                if any(clip.get("status") not in ("complete", "error") for clip in clips):
                    await _wait(cancel, 2)
            for index, clip in enumerate(clips, 1):
                if clip.get("status") != "complete":
                    continue
                for format in record["formats"]:
                    try:
                        await _download(session, project, record, index, clip, format, cancel, approve, progress)
                    except OperationCancelled:
                        raise
                    except Exception as exc:
                        clip["outputs"][format] = {"status": "error", "error": describe_error(exc)}
                        project.save()
                cover = clip.get("cover")
                mp3 = clip["outputs"].get("mp3", {}).get("path")
                if cover and (not cover.get("embedded") or not mp3
                              or not valid_audio_file(project.resolve_output(mp3), "mp3")):
                    progress(f"Embedding cover for take {index}…")
                    try:
                        embed_cover(project, clip)
                    except Exception as exc:
                        # Embedding records its own error. The downloads are still usable.
                        progress(f"Take {index} cover: {exc}")
        complete = all(clip.get("status") == "complete" and all(
            clip["outputs"].get(format, {}).get("status") == "complete" for format in record["formats"]
        ) for clip in record["clips"])
        record["status"] = "complete" if complete else "partial"
    except OperationCancelled:
        record["status"] = "paused"
    except Exception as exc:
        record["status"] = "paused" if cancel.is_set() else "interrupted"
        if not cancel.is_set():
            record["last_error"] = describe_error(exc)
    finally:
        record["updated_at"] = utc_now()
        project.save()
