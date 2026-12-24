"""Text-to-speech helpers for Venice AI audio generation."""

import os
import logging
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import requests


def env_int(name, default):
    """Return a positive integer from the environment or a safe default."""
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        parsed = int(value)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


API_BASE_URL = "https://api.venice.ai/api/v1"
DEFAULT_MODEL = "tts-kokoro"
ELEVENLABS_TURBO_MODEL = "tts-elevenlabs-turbo-v2-5"
TTS_MODELS = (DEFAULT_MODEL, ELEVENLABS_TURBO_MODEL)
TTS_MODEL_LABELS = {
    DEFAULT_MODEL: "Kokoro",
    ELEVENLABS_TURBO_MODEL: "ElevenLabs Turbo v2.5",
}
DEFAULT_CHUNK_SIZE = env_int("VENICE_TTS_CHUNK_SIZE", 1800)
DEFAULT_DELAY_SECONDS = 1.0
DEFAULT_TIMEOUT_SECONDS = env_int("VENICE_TTS_TIMEOUT", 180)
VALID_VOICES = ("default", "alloy", "echo", "fable", "onyx", "nova", "shimmer")
ELEVENLABS_TURBO_VOICES = (
    "Alice",
    "Aria",
    "Bill",
    "Brian",
    "Callum",
    "Charlie",
    "Charlotte",
    "Chris",
    "Daniel",
    "Eric",
    "George",
    "Jessica",
    "Laura",
    "Liam",
    "Lily",
    "Matilda",
    "Rachel",
    "River",
    "Roger",
    "Sarah",
    "Will",
)
DEFAULT_VOICE_BY_MODEL = {
    DEFAULT_MODEL: "default",
    ELEVENLABS_TURBO_MODEL: "Rachel",
}
VOICES_BY_MODEL = {
    DEFAULT_MODEL: VALID_VOICES,
    ELEVENLABS_TURBO_MODEL: ELEVENLABS_TURBO_VOICES,
}
VENICE_VOICE_ALIASES = {
    "default": "af_sky",
    "alloy": "af_alloy",
    "echo": "am_echo",
    "fable": "bm_fable",
    "onyx": "am_onyx",
    "nova": "af_nova",
    "shimmer": "af_sky",
}
LOGGER = logging.getLogger(__name__)


class TextToSpeechError(RuntimeError):
    """Raised when text-to-speech conversion fails."""


@dataclass(frozen=True)
class SpeechModel:
    """A Venice speech model with its case-sensitive voices and request format."""

    label: str
    voices: tuple
    response_format: str = "mp3"
    uncensored: bool | None = None
    supports_custom_voice_id: bool = False
    voice_cloning: bool = False

    def accepts_voice(self, voice):
        """Check the catalog or a supported provider-specific voice ID."""
        if not voice or not voice.strip():
            return False
        return (voice in self.voices or self.supports_custom_voice_id
                or (self.voice_cloning and voice.startswith("vv_") and len(voice) > 3))


def parse_speech_models(payload):
    """Return online TTS models keyed by ID, using only explicit moderation metadata."""
    entries = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise TextToSpeechError("Invalid Venice speech catalog.")
    models = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "tts":
            continue
        model = entry.get("id")
        spec = entry.get("model_spec")
        if not isinstance(model, str) or not model or not isinstance(spec, dict) or spec.get("offline"):
            continue
        voices = spec.get("voices")
        formats = spec.get("supported_formats")
        if not isinstance(voices, list) or not isinstance(formats, list):
            continue
        voices = tuple(voice for voice in voices if isinstance(voice, str) and voice)
        # Prefer native MP3 and use WAV for models that require local conversion.
        response_format = next((fmt for fmt in ("mp3", "wav") if fmt in formats), None)
        if not voices or not response_format:
            continue
        uncensored = spec.get("uncensored")
        if not isinstance(uncensored, bool):
            traits = spec.get("traits")
            uncensored = True if isinstance(traits, list) and "uncensored" in traits else None
        label = spec.get("name")
        if not isinstance(label, str) or not label:
            label = model
        models[model] = SpeechModel(
            label, voices, response_format, uncensored,
            supports_custom_voice_id=spec.get("supports_custom_voice_id") is True,
            voice_cloning=bool(spec.get("voice_cloning")),
        )
    if not models:
        raise TextToSpeechError("No compatible speech models returned by Venice.")
    return models


def get_venice_api_key(api_key=None):
    """Return the Venice API key from an argument, environment, or local env file."""
    if api_key:
        return api_key

    api_key = os.environ.get("VENICE_API_KEY")
    if api_key:
        return api_key

    for env_file in env_file_candidates():
        loaded_key = read_env_file_value(env_file, "VENICE_API_KEY")
        if loaded_key:
            return loaded_key

    return None


def env_file_candidates():
    """Return likely local env files without requiring python-dotenv."""
    project_root = Path(__file__).resolve().parent.parent
    return (
        Path.cwd() / ".env",
        Path.cwd() / "venice.env",
        project_root / ".env",
        project_root / "venice.env",
    )


def read_env_file_value(env_file, key):
    """Read one KEY=value setting from a shell-style env file."""
    if not env_file.is_file():
        return None

    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        name, separator, value = line.partition("=")
        if separator and name.strip() == key:
            return value.strip().strip("\"'")
    return None


def chunk_text(text, chunk_size=DEFAULT_CHUNK_SIZE):
    """Split text into chunks, preferring paragraph and whitespace boundaries."""
    text = text.strip()
    if not text:
        return []

    chunks = []
    remaining = text
    while len(remaining) > chunk_size:
        split_at = max(
            remaining.rfind("\n\n", 0, chunk_size),
            remaining.rfind(". ", 0, chunk_size),
            remaining.rfind("? ", 0, chunk_size),
            remaining.rfind("! ", 0, chunk_size),
            remaining.rfind(" ", 0, chunk_size),
        )
        if split_at <= 0:
            split_at = chunk_size
        else:
            split_at += 1

        chunk = remaining[:split_at].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[split_at:].strip()

    if remaining:
        chunks.append(remaining)
    return chunks


def synthesize_text_to_mp3(
    text,
    output_path,
    voice_id="default",
    *,
    api_key=None,
    model=DEFAULT_MODEL,
    response_format="mp3",
    api_base_url=API_BASE_URL,
    timeout=DEFAULT_TIMEOUT_SECONDS,
):
    """Request MP3 or WAV speech and save an MP3 file."""
    if response_format not in ("mp3", "wav"):
        raise TextToSpeechError("Expected an MP3 or WAV speech response.")
    voice_id = normalize_voice(voice_id, model)
    api_key = get_venice_api_key(api_key)
    if not api_key:
        raise TextToSpeechError("VENICE_API_KEY is not set in the process environment or a local .env/venice.env file.")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    url = f"{api_base_url.rstrip('/')}/audio/speech"
    start_time = time.monotonic()
    LOGGER.info(
        "Starting Venice TTS request: model=%s voice=%s chars=%s timeout=%ss output=%s",
        model,
        voice_id,
        len(text),
        timeout,
        output_path,
    )

    try:
        response = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "input": text,
                "voice": voice_id,
                "response_format": response_format,
                "speed": 1,
                "streaming": False,
            },
            timeout=timeout,
        )
    except requests.Timeout as exc:
        elapsed = time.monotonic() - start_time
        LOGGER.exception(
            "Venice TTS request timed out after %.1fs: model=%s voice=%s chars=%s timeout=%ss",
            elapsed,
            model,
            voice_id,
            len(text),
            timeout,
        )
        raise TextToSpeechError(
            f"Venice TTS request timed out after {timeout} seconds "
            f"for a {len(text)} character chunk."
        ) from exc
    except requests.RequestException as exc:
        elapsed = time.monotonic() - start_time
        LOGGER.exception(
            "Venice TTS request failed after %.1fs before receiving a response: model=%s voice=%s chars=%s",
            elapsed,
            model,
            voice_id,
            len(text),
        )
        raise TextToSpeechError(f"Venice TTS request failed: {exc}") from exc

    elapsed = time.monotonic() - start_time
    LOGGER.info(
        "Finished Venice TTS request: status=%s elapsed=%.1fs bytes=%s",
        response.status_code,
        elapsed,
        len(response.content),
    )
    if response.status_code != 200:
        LOGGER.error(
            "Venice TTS HTTP failure: status=%s elapsed=%.1fs body=%s",
            response.status_code,
            elapsed,
            response.text[:1000],
        )
        raise TextToSpeechError(
            f"Venice TTS request failed with HTTP {response.status_code}: {response.text}"
        )

    audio = response.content
    if response_format == "wav":
        try:
            # Keep each chunk free of file headers so MP3 frames can be joined.
            result = subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "wav", "-i", "pipe:0",
                 "-c:a", "libmp3lame", "-id3v2_version", "0", "-write_xing", "0",
                 "-f", "mp3", "pipe:1"],
                input=audio, capture_output=True, check=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            raise TextToSpeechError(f"FFmpeg could not convert WAV speech to MP3: {exc}") from exc
        audio = result.stdout
    output_path.write_bytes(audio)
    return output_path


def text_file_to_mp3(
    text_file_path,
    output_path=None,
    voice_id="default",
    *,
    api_key=None,
    model=DEFAULT_MODEL,
    response_format="mp3",
    chunk_size=DEFAULT_CHUNK_SIZE,
    delay_seconds=DEFAULT_DELAY_SECONDS,
    timeout=DEFAULT_TIMEOUT_SECONDS,
    progress_callback=None,
):
    """
    Convert a UTF-8 text file to one MP3 file using Venice TTS.

    Long files are split into request-sized chunks. Returned MP3 chunks are
    appended into the output file in order.
    """
    text_file_path = Path(text_file_path)
    if not text_file_path.is_file():
        raise TextToSpeechError(f"Text file does not exist: {text_file_path}")

    text = text_file_path.read_text(encoding="utf-8")
    if not text.strip():
        raise TextToSpeechError(f"Text file is empty: {text_file_path}")
    output_path = Path(output_path) if output_path else text_file_path.with_suffix(".mp3")
    return text_to_mp3(
        text,
        output_path,
        voice_id,
        api_key=api_key,
        model=model,
        response_format=response_format,
        chunk_size=chunk_size,
        delay_seconds=delay_seconds,
        timeout=timeout,
        progress_callback=progress_callback,
        source_description=str(text_file_path),
    )


def text_to_mp3(
    text,
    output_path,
    voice_id="default",
    *,
    api_key=None,
    model=DEFAULT_MODEL,
    response_format="mp3",
    chunk_size=DEFAULT_CHUNK_SIZE,
    delay_seconds=DEFAULT_DELAY_SECONDS,
    timeout=DEFAULT_TIMEOUT_SECONDS,
    progress_callback=None,
    source_description="text",
):
    """Convert in-memory text to one MP3 file using Venice TTS."""
    voice_id = normalize_voice(voice_id, model)
    chunks = chunk_text(text, chunk_size)
    if not chunks:
        raise TextToSpeechError("Text to convert is empty.")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    LOGGER.info(
        "Starting TTS conversion: source=%s output=%s model=%s voice=%s chars=%s chunks=%s chunk_size=%s delay=%ss",
        source_description,
        output_path,
        model,
        voice_id,
        len(text),
        len(chunks),
        chunk_size,
        delay_seconds,
    )

    api_key = get_venice_api_key(api_key)
    if not api_key:
        raise TextToSpeechError("VENICE_API_KEY is not set in the process environment or a local .env/venice.env file.")

    with output_path.open("wb") as output_file:
        for index, chunk in enumerate(chunks, start=1):
            if progress_callback:
                progress_callback(index, len(chunks), f"Converting chunk {index} of {len(chunks)}")
            LOGGER.info(
                "Converting TTS chunk: source=%s chunk=%s/%s chars=%s",
                source_description,
                index,
                len(chunks),
                len(chunk),
            )

            chunk_path = output_path.with_suffix(f".part{index:03d}.mp3")
            try:
                synthesize_text_to_mp3(
                    chunk,
                    chunk_path,
                    voice_id,
                    api_key=api_key,
                    model=model,
                    response_format=response_format,
                    timeout=timeout,
                )
                output_file.write(chunk_path.read_bytes())
            finally:
                chunk_path.unlink(missing_ok=True)

            if index < len(chunks) and delay_seconds:
                time.sleep(delay_seconds)

    if progress_callback:
        progress_callback(len(chunks), len(chunks), "Conversion complete")
    LOGGER.info("Completed TTS conversion: output=%s chunks=%s", output_path, len(chunks))
    return output_path


def model_label(model):
    """Return a human-readable TTS model label."""
    return TTS_MODEL_LABELS.get(model, model)


def voices_for_model(model):
    """Return known voice choices for a TTS model."""
    return VOICES_BY_MODEL.get(model, VALID_VOICES)


def default_voice_for_model(model):
    """Return the default voice choice for a TTS model."""
    return DEFAULT_VOICE_BY_MODEL.get(model, "default")


def normalize_voice(voice_id, model=DEFAULT_MODEL):
    """Return a supported Venice voice name."""
    voice_id = (voice_id or "").strip() or default_voice_for_model(model)
    if model != DEFAULT_MODEL:
        return voice_id

    voice_id = voice_id.lower()
    if voice_id in VENICE_VOICE_ALIASES:
        return VENICE_VOICE_ALIASES[voice_id]
    # Kokoro uses a language letter and a gender letter before the voice name.
    if voice_id.startswith("vv") or re.fullmatch(r"[abefhijpz][fm]_[a-z0-9_]+", voice_id):
        return voice_id
    if voice_id not in VALID_VOICES:
        raise TextToSpeechError(
            f"Unsupported voice '{voice_id}'. Choose one of: {', '.join(VALID_VOICES)}"
        )
    return voice_id
