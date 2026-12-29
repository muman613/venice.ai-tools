"""Shared Suno library discovery, metadata and credit-aware download offers."""

from __future__ import annotations

import asyncio
import json
import math
import sys
from contextlib import redirect_stdout
from urllib.parse import urlsplit

from modules.music_video import OperationCancelled

DOWNLOAD_PREPARATION_TIMEOUT = 480
FIELDS = ("id", "title", "created_at", "duration", "style", "status", "visibility",
          "song_url", "cover_image_url", "lyrics")


class UserError(Exception):
    """Report an expected user-facing error without sensitive details."""


def response_json(result, *, download=False):
    """Parse MCP JSON, retaining credit and processing responses for downloads."""
    data = result.structured_content
    if not isinstance(data, dict) or not data:
        for block in result.content:
            if getattr(block, "type", None) == "text":
                try:
                    possible = json.loads(block.text)
                except (ValueError, TypeError):
                    continue
                if isinstance(possible, dict):
                    data = possible
                    break
    if download and isinstance(data, dict) and download_state(data) in ("requires_credit", "processing"):
        return data
    if download and isinstance(data, dict) and (result.is_error or data.get("error")):
        code = data.get("code") or "unknown"
        reason = data.get("reason")
        details = f"{code}, {reason}" if isinstance(reason, str) else code
        raise UserError(f"Suno rejected the download ({details}).")
    if result.is_error:
        code = data.get("code") if isinstance(data, dict) else None
        raise UserError("Suno rejected the request" + (f" ({code})" if code else "") +
                        ". Check permissions and try login again if needed.")
    if not isinstance(data, dict):
        raise UserError("Unexpected Suno response: expected a JSON object.")
    if data.get("error"):
        raise UserError(f"Suno returned an error ({data.get('code', 'unknown')}).")
    return data


def download_state(response):
    """Identify a download offer, credit requirement, preparation or unexpected response."""
    if response.get("status") == "requires_credit" or response.get("requires_credit") is True:
        return "requires_credit"
    if response.get("status") == "processing" or response.get("processing") is True:
        return "processing"
    url = response.get("url")
    if isinstance(url, str):
        try:
            parsed = urlsplit(url)
        except ValueError:
            return "unavailable"
        if parsed.scheme == "https" and parsed.hostname:
            return "available"
    return "unavailable"


class SunoClient:
    """Discover and call the permitted Suno library and download tools."""
    ALLOWED = ("library-list", "library-search", "audio-retrieve", "audio-download")

    def __init__(self, session, tools, *, cancel=None):
        self.session, self.tools = session, tools
        self.cancel = cancel

    @classmethod
    async def discover(cls, session, *, cancel=None):
        """Enumerate the live server tool schemas, rejecting repeated cursors."""
        tools, cursor, seen = {}, None, set()
        while True:
            from mcp.types import PaginatedRequestParams
            page = await session.list_tools(params=PaginatedRequestParams(cursor=cursor))
            for tool in page.tools:
                tools[tool.name] = tool
            cursor = page.next_cursor
            if not cursor:
                break
            if cursor in seen:
                raise UserError("Suno repeated its tool-list cursor.")
            seen.add(cursor)
        return cls(session, tools, cancel=cancel)

    def resolve(self, name):
        """Find a permitted library or audio-download tool by its server name."""
        if name not in self.ALLOWED:
            raise UserError("Only library and audio-download tools are supported.")
        for candidate in (name, "suno_" + name, "mcp__suno__" + name):
            if candidate in self.tools:
                return candidate
        raise UserError(f"Suno did not expose {name}; check account access and server version.")

    async def call(self, name, arguments):
        """Check the live schema and return a validated tool result."""
        if self.cancel is not None and self.cancel.is_set():
            raise OperationCancelled("Suno library operation cancelled.")
        actual = self.resolve(name)
        schema = self.tools[actual].input_schema
        props = schema.get("properties", {})
        missing = set(schema.get("required", [])) - arguments.keys()
        unknown = arguments.keys() - props.keys()
        if missing or (unknown and schema.get("additionalProperties") is False):
            raise UserError(f"Live tool schema differs for {actual}; missing={sorted(missing)}, unsupported={sorted(unknown)}.")
        with redirect_stdout(sys.stderr):
            result = await self.session.call_tool(actual, arguments, read_timeout_seconds=120)
        return response_json(result, download=name == "audio-download")

    async def songs(self, query=None, page_size=50, filters=None):
        """Fetch all library pages, deduplicating by track ID."""
        name = "library-search" if query is not None else "library-list"
        args = {"limit": page_size, **(filters or {})}
        if query is not None:
            args["query"] = query
        cursor, cursors, tracks = None, set(), {}
        while True:
            params = dict(args)
            if cursor is not None:
                params["cursor"] = cursor
            page = await self.call(name, params)
            items = page.get("items")
            if not isinstance(items, list):
                raise UserError("Unexpected library response: missing items array.")
            for item in items:
                track_id = item.get("id") if isinstance(item, dict) else None
                if not isinstance(track_id, str) or not track_id:
                    raise UserError("Library response contains a track without an ID.")
                tracks[track_id] = item
            cursor = page.get("next_cursor")
            if cursor is None or cursor == "":
                break
            if not isinstance(cursor, str) or cursor in cursors:
                raise UserError("Invalid or repeated library cursor; refusing partial export.")
            cursors.add(cursor)
        return list(tracks.values())

    async def detail(self, track_id):
        """Retrieve one track and verify its identity."""
        item = await self.call("audio-retrieve", {"id": track_id})
        if item.get("id") != track_id:
            raise UserError("Track detail response did not match requested ID.")
        return item

    async def download_offer(self, track_id, audio_format, *, approve=None, wait=False):
        """Request an audio URL, confirming a credit only if the approval callback allows it.

        When wait is true, poll processing responses for up to eight minutes.
        Return the last response, including a declined credit requirement.
        """
        arguments = {"id": track_id, "format": audio_format}
        confirmed = False
        loop = asyncio.get_running_loop()
        deadline = None
        while True:
            if deadline is None:
                response = await self.call("audio-download", arguments)
            else:
                try:
                    response = await asyncio.wait_for(
                        self.call("audio-download", arguments), deadline - loop.time(),
                    )
                except asyncio.TimeoutError:
                    raise UserError("Suno is still preparing the download. Check again later.") from None
            state = download_state(response)
            if state == "available":
                return response
            if state == "requires_credit":
                if confirmed:
                    raise UserError("Suno still requires a credit after confirmation. Check the account before retrying.")
                if approve is None or not approve():
                    return response
                arguments["confirm"] = True
                confirmed = True
            elif state == "processing":
                if not wait:
                    return response
                arguments.pop("confirm", None)
                if deadline is None:
                    deadline = loop.time() + DOWNLOAD_PREPARATION_TIMEOUT
                await asyncio.sleep(min(2, max(0, deadline - loop.time())))
            else:
                raise UserError("Suno did not return an available download or credit requirement.")


def metadata(track):
    """Return the nested metadata object if it is present."""
    value = track.get("metadata")
    return value if isinstance(value, dict) else {}


def lyrics_of(track):
    """Read the lyrics from a track response."""
    return metadata(track).get("lyrics", track.get("lyrics"))


def row_of(track):
    """Flatten supported metadata fields for CSV and text display."""
    meta = metadata(track)
    row = {key: track.get(key, meta.get(key)) for key in FIELDS}
    row["style"] = track.get("style") or meta.get("style") or meta.get("tags")
    row["lyrics"] = lyrics_of(track)
    return row


def track_duration(track):
    """Return the duration in seconds, including fractions, or None if unavailable."""
    meta = metadata(track)
    for value in (track.get("duration"), track.get("duration_seconds"),
                  meta.get("duration"), meta.get("duration_seconds")):
        if isinstance(value, bool):
            continue
        try:
            seconds = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(seconds) and seconds >= 0:
            return seconds
    return None


def format_track_duration(track):
    """Display the track's duration in whole minutes and seconds, if available."""
    seconds = track_duration(track)
    if seconds is None:
        return "--:--"
    minutes, remainder = divmod(int(seconds), 60)
    return f"{minutes:02d}:{remainder:02d}"
