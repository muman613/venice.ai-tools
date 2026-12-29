#!/usr/bin/env python3
"""Browse, download and play Suno library tracks using the shared OAuth grant.

Python 3.10+; use the repository's shared requirements.txt.
Run --help for commands. The CLI asks for approval before spending a download credit.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import uuid
from contextlib import AsyncExitStack, asynccontextmanager, closing, contextmanager, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from modules.suno_library import (
    FIELDS, SunoClient, UserError, download_state, format_track_duration, lyrics_of, metadata, row_of,
)

DEFAULT_STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "suno-library"


@contextmanager
def atomic_output(path, newline=None):
    """Write a UTF-8 file atomically, replacing the target only on success."""
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as out:
            yield out
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

@asynccontextmanager
async def connect(args):
    """Use the music project's existing browser preference and stored OAuth grant."""
    from modules.suno_mcp import connect_suno

    # The shared auth helper prints browser instructions; keep stdout machine-readable.
    async with AsyncExitStack() as stack:
        with redirect_stdout(sys.stderr):
            session = await stack.enter_async_context(connect_suno(manual=args.no_browser))
            client = await SunoClient.discover(session)
        yield client


def csv_safe(value):
    """Escape spreadsheet formula-like cells and serialize nested values."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value

@contextmanager
def output_to(path, newline=None):
    """Yield stdout or an atomic output file."""
    if path == "-" or path is None:
        yield sys.stdout
    else:
        with atomic_output(path, newline=newline) as out:
            yield out

def export_tracks(tracks, fmt, path, *, numbered=False):
    """Write track metadata in table, CSV or JSON form, optionally numbering table rows."""
    with output_to(path, newline="" if fmt == "csv" else None) as out:
        if fmt == "json":
            json.dump(tracks, out, indent=2, ensure_ascii=False)
            out.write("\n")
        elif fmt == "csv":
            writer = csv.DictWriter(out, fieldnames=FIELDS)
            writer.writeheader()
            for song in tracks:
                writer.writerow({k: csv_safe(v) for k, v in row_of(song).items()})
        else:
            for index, track in enumerate(tracks, 1):
                row = row_of(track)
                title = str(row["title"] or "(Untitled)").replace("\n", " ").replace("\r", " ")
                duration = format_track_duration(track)
                prefix = f"{index:02d}  " if numbered else ""
                print(f"{prefix}{row['id']}  {str(row['created_at'] or '')[:10]:10}  {duration:>5}  {title}", file=out)

def open_db(path):
    """Open or initialize the private SQLite music catalog."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("""CREATE TABLE IF NOT EXISTS tracks (
        id TEXT PRIMARY KEY, title TEXT, created_at TEXT, json TEXT NOT NULL,
        lyrics TEXT, last_seen TEXT NOT NULL, project_path TEXT)""")
    return db

def sync_tracks(path, tracks):
    """Upsert tracks without deleting older records or local project links."""
    now = datetime.now(timezone.utc).isoformat()
    with closing(open_db(path)) as db, db:
        for track in tracks:
            row = row_of(track)
            # Preserve old lyrics when list responses intentionally omit them.
            db.execute("""INSERT INTO tracks(id,title,created_at,json,lyrics,last_seen)
                VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                title=excluded.title, created_at=excluded.created_at, json=excluded.json,
                lyrics=COALESCE(excluded.lyrics,tracks.lyrics), last_seen=excluded.last_seen""",
                (row["id"], row["title"], row["created_at"], json.dumps(track, ensure_ascii=False),
                 row["lyrics"], now))
    return len(tracks)

def cached_tracks(path, query=None):
    """Read cached tracks and optionally filter by title or style."""
    if not Path(path).exists():
        raise UserError("No local catalog; run sync first.")
    with closing(open_db(path)) as db:
        result = []
        for raw, lyrics, project in db.execute("SELECT json,lyrics,project_path FROM tracks ORDER BY created_at DESC,id"):
            item = json.loads(raw)
            if lyrics is not None:
                item["metadata"] = {**metadata(item), "lyrics": lyrics}
            if project is not None:
                item["local_project_path"] = project
            if query is None or query.casefold() in (str(item.get("title") or "") + " " + str(row_of(item)["style"] or "")).casefold():
                result.append(item)
        return result

def filters_of(args):
    """Return explicitly requested server filters."""
    return {key: getattr(args, key) for key in ("workspace_id", "liked", "visibility", "downloaded", "origin")
            if getattr(args, key, None) is not None}

async def enrich(client, tracks):
    """Fetch track details separately to retrieve lyrics."""
    result = []
    for i, track in enumerate(tracks, 1):
        detail = await client.detail(track["id"])
        result.append({**track, **detail, "metadata": {**metadata(track), **metadata(detail)}})
        if i % 25 == 0:
            print(f"Retrieved details for {i}/{len(tracks)} tracks", file=sys.stderr)
    return result


def matching_tracks(tracks, title):
    """Prefer exact title matches and order them deterministically for version selection."""
    exact = [track for track in tracks if str(track.get("title") or "").casefold() == title.casefold()]
    return sorted(exact or tracks, key=lambda track: (str(track.get("created_at") or ""), track["id"]))


def select_track(tracks, title, *, version=None):
    """Select an exact-title match or a numbered result ordered by creation time and UUID."""
    found = matching_tracks(tracks, title)
    if not found:
        raise UserError("No matching track.")
    if version is not None and 1 <= version <= len(found):
        return found[version - 1]
    if version is None and len(found) == 1:
        return found[0]
    export_tracks(found, "table", None, numbered=True)
    if version is not None:
        raise UserError("Version is out of range. Choose one of the numbered results.")
    raise UserError("Multiple versions found; specify the desired track ID.")


async def resolve_track(client, track, page_size, *, version=None):
    """Retrieve a track by UUID, unique title or numbered title search result."""
    try:
        track_id = str(uuid.UUID(track))
    except ValueError:
        found = await client.songs(query=track, page_size=page_size)
        track_id = select_track(found, track, version=version)["id"]
    else:
        if version is not None:
            raise UserError("Use --version with a track title. A UUID already identifies the version.")
    return await client.detail(track_id)


def audio_path(directory, track_id, audio_format, *, title=None, version=None):
    """Build a safe title-based audio filename with a full UUID and optional version number."""
    try:
        track_id = str(uuid.UUID(track_id))
    except ValueError:
        raise UserError("Suno returned an invalid track UUID.") from None
    if title is None:
        return directory / f"{track_id}.{audio_format}"
    # Preserve readable Unicode titles and spaces while excluding path separators and
    # characters that would prevent the file from being used on other platforms.
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", str(title)).strip(" .")
    name = name.encode("utf-8", errors="ignore")[:160].decode("utf-8", errors="ignore").rstrip(" .") or "Untitled"
    version_label = f" - version {version:02d}" if version is not None else ""
    return directory / f"{name}{version_label} - {track_id}.{audio_format}"


def existing_audio_path(directory, track_id, audio_format):
    """Find valid audio saved under a legacy UUID filename or any title with that UUID."""
    from modules.suno_music_project import valid_audio_file

    legacy = audio_path(directory, track_id, audio_format)
    if valid_audio_file(legacy, audio_format):
        return legacy
    for candidate in sorted(directory.glob(f"* - {legacy.name}")):
        if valid_audio_file(candidate, audio_format):
            return candidate
    return None


def approve_download(title, audio_format, free_only):
    """Spend a download credit only after an explicit interactive yes."""
    if free_only or not sys.stdin.isatty():
        return False
    print(f'Download "{title}" as {audio_format.upper()} using one Suno download credit? [y/N] ',
          end="", file=sys.stderr, flush=True)
    try:
        return input().strip().casefold() in ("y", "yes")
    except EOFError:
        return False


async def audio_command(client, args):
    """Check a track's download eligibility or save its requested audio formats."""
    song = await resolve_track(client, args.track, args.page_size, version=args.version)
    title = str(song.get("title") or "(Untitled)")
    print(f"{title} ({song['id']})", flush=True)
    formats = ("mp3", "wav") if args.format == "both" else (args.format,)
    failed = []
    if args.command == "check-download":
        labels = {"available": "available without a download credit", "requires_credit": "requires one download credit",
                  "processing": "Suno is preparing the file; check again later"}
        for audio_format in formats:
            try:
                offer = await client.download_offer(song["id"], audio_format)
                print(f"{audio_format.upper()}: {labels[download_state(offer)]}")
            except UserError as exc:
                print(f"{audio_format.upper()}: {exc}", file=sys.stderr)
                failed.append(audio_format.upper())
        if failed:
            raise UserError(f"Could not check {', '.join(failed)} download eligibility.")
        return

    from modules.suno_music_project import fetch_audio

    directory = args.directory or args.state_dir / "audio"
    directory = directory.expanduser().resolve()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Preserve track metadata for title-based local playback, even after a partial download.
    sync_tracks(args.db, [song])
    for audio_format in formats:
        existing = existing_audio_path(directory, song["id"], audio_format)
        if existing:
            print(f"{audio_format.upper()}: already saved at {existing}")
            continue
        destination = audio_path(directory, song["id"], audio_format, title=title, version=args.version)
        try:
            print(f"Requesting {audio_format.upper()} audio…", file=sys.stderr, flush=True)
            offer = await client.download_offer(
                song["id"], audio_format,
                approve=lambda: approve_download(title, audio_format, args.free_only), wait=True)
            if download_state(offer) == "requires_credit":
                print(f"{audio_format.upper()}: skipped (requires one download credit)", file=sys.stderr)
                failed.append(audio_format.upper())
                continue
            await fetch_audio(offer["url"], destination, audio_format, threading.Event())
            print(f"{audio_format.upper()}: saved to {destination}")
        except UserError as exc:
            print(f"{audio_format.upper()}: {exc}", file=sys.stderr)
            failed.append(audio_format.upper())
        except Exception as exc:
            # Download exceptions can contain private signed URLs.
            print(f"{audio_format.upper()}: download failed ({type(exc).__name__})", file=sys.stderr)
            failed.append(audio_format.upper())
    if failed:
        raise UserError(f"Download incomplete for {', '.join(failed)}. Retry the desired format when ready.")


def play_local(args):
    """Play an existing library download with the local FFmpeg player without using Suno."""
    try:
        track_id = str(uuid.UUID(args.track))
    except ValueError:
        track_id = select_track(cached_tracks(args.db, args.track), args.track)["id"]
    directory = (args.directory or args.state_dir / "audio").expanduser().resolve()
    formats = (args.format,) if args.format else ("mp3", "wav")
    for audio_format in formats:
        path = existing_audio_path(directory, track_id, audio_format)
        if path:
            player = shutil.which("ffplay")
            if not player:
                raise UserError("Install FFmpeg with ffplay to play downloaded tracks.")
            print(f"Playing {path} (Ctrl+C to stop)", flush=True)
            result = subprocess.run([player, "-nodisp", "-autoexit", "-loglevel", "error", str(path)])
            if result.returncode:
                raise UserError("Audio playback failed. Check your audio output and file.")
            return
    raise UserError("No saved audio found for this track. Run download first or specify its directory.")


async def online(args):
    """Dispatch a command against the shared authenticated session."""
    async with connect(args) as client:
        if args.command == "login":
            client.resolve("library-list")
            # A real read checks access instead of only proving that MCP connected.
            await client.call("library-list", {"limit": 1})
            print("Suno authorization and library access verified.")
            return
        if args.command == "tools":
            for name in sorted(client.tools):
                print(name)
            return
        if args.command == "versions":
            found = matching_tracks(await client.songs(query=args.title, page_size=args.page_size), args.title)
            if not found:
                raise UserError("No matching track.")
            print("Library version numbers are ordered by creation time, then UUID.", file=sys.stderr)
            export_tracks(found, "table", None, numbered=True)
            return
        if args.command == "lyrics":
            song = await resolve_track(client, args.track, args.page_size)
            lyrics = lyrics_of(song)
            if lyrics is None:
                raise UserError("No lyrics returned (instrumental or unavailable).")
            if not isinstance(lyrics, str):
                raise UserError("Unexpected lyrics format.")
            with output_to(args.output) as out:
                out.write(lyrics.rstrip("\n") + "\n")
            return
        if args.command in ("check-download", "download"):
            await audio_command(client, args)
            return
        tracks = await client.songs(query=getattr(args, "query", None),
                                    page_size=args.page_size, filters=filters_of(args))
        if args.with_lyrics:
            tracks = await enrich(client, tracks)
        if args.command == "sync":
            count = sync_tracks(args.db, tracks)
            print(f"Synchronized {count} unique tracks into {args.db}. Existing records retained.")
        else:
            export_tracks(tracks, args.format, args.output)
            print(f"{len(tracks)} unique tracks", file=sys.stderr)

def parser():
    """Build the CLI argument parser."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--state-dir", type=Path, default=DEFAULT_STATE, help="local catalog and audio directory (not OAuth credentials)")
    p.add_argument("--no-browser", action="store_true", help="authorize manually and paste the final redirect URL")
    p.add_argument("--db", type=Path, help="override catalog database path")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("login", help="authorize and check read access")
    sub.add_parser("logout", help="remove shared OAuth credentials (also signs out Music Project locally)")
    sub.add_parser("tools", help="show live MCP tool names (does not call them)")
    for name in ("list", "search", "export", "sync"):
        s = sub.add_parser(name)
        if name == "search":
            s.add_argument("query", help="search titles/styles")
        s.add_argument("--page-size", type=int, choices=range(1, 51), default=50, metavar="1-50")
        s.add_argument("--workspace-id")
        s.add_argument("--liked", action="store_true", default=None)
        s.add_argument("--downloaded", action="store_true", default=None)
        s.add_argument("--visibility", choices=("public", "private"))
        s.add_argument("--origin", choices=("upload", "cover", "extension", "remaster"))
        s.add_argument("--with-lyrics", action="store_true", help="retrieve details individually for every track (slower)")
        if name != "sync":
            s.add_argument("--format", choices=("table", "json", "csv"), default="json" if name == "export" else "table")
            s.add_argument("-o", "--output", default="-", help="file path or - for stdout")
            s.add_argument("--offline", action="store_true", help="read cached catalog without contacting Suno")
    s = sub.add_parser("lyrics", help="get lyrics by track UUID or title")
    s.add_argument("track")
    s.add_argument("--page-size", type=int, choices=range(1, 51), default=50, metavar="1-50")
    s.add_argument("-o", "--output", default="-")
    s = sub.add_parser("versions", help="list numbered library matches for a title")
    s.add_argument("title", help="song title")
    s.add_argument("--page-size", type=int, choices=range(1, 51), default=50, metavar="1-50")
    for name, help_text in (("check-download", "check whether audio needs a download credit"),
                            ("download", "save MP3 or WAV audio, asking before spending a credit")):
        s = sub.add_parser(name, help=help_text)
        s.add_argument("track", help="track UUID or title")
        s.add_argument("--format", choices=("mp3", "wav", "both"), default="mp3")
        s.add_argument("--version", type=int, help="numbered title search result (oldest first, then UUID)")
        s.add_argument("--page-size", type=int, choices=range(1, 51), default=50, metavar="1-50")
        if name == "download":
            s.add_argument("--directory", type=Path, help="destination directory (default: state-dir/audio)")
            s.add_argument("--free-only", action="store_true", help="skip downloads that need a credit")
    s = sub.add_parser("play", help="play an existing local library download (ffplay)")
    s.add_argument("track", help="track UUID or cached title")
    s.add_argument("--format", choices=("mp3", "wav"), help="default: MP3 if available, otherwise WAV")
    s.add_argument("--directory", type=Path, help="audio directory (default: state-dir/audio)")
    s = sub.add_parser("link", help="associate a locally synced track with a video project path")
    s.add_argument("id")
    s.add_argument("project")
    return p

def main(argv=None):
    """Execute a CLI command and return a process exit code."""
    args = parser().parse_args(argv)
    args.state_dir = args.state_dir.expanduser().resolve()
    args.db = args.db.expanduser() if args.db else args.state_dir / "library.sqlite3"
    try:
        if args.command == "logout":
            from modules.suno_mcp import credentials_path
            credentials_path().unlink(missing_ok=True)
            print("Shared local Suno credentials removed for CLI and Music Project; catalog retained. Revoke access in Suno separately if desired.")
        elif args.command == "link":
            if not args.db.exists():
                raise UserError("Run sync before linking a project.")
            with closing(open_db(args.db)) as db, db:
                changed = db.execute("UPDATE tracks SET project_path=? WHERE id=?", (args.project, args.id)).rowcount
                if not changed:
                    raise UserError("Track ID not in local catalog.")
            print("Local project association saved.")
        elif args.command == "play":
            play_local(args)
        elif getattr(args, "offline", False):
            if args.with_lyrics or filters_of(args):
                raise UserError("Offline mode supports title/style search only; sync --with-lyrics first.")
            tracks = cached_tracks(args.db, getattr(args, "query", None))
            export_tracks(tracks, args.format, args.output)
            print(f"{len(tracks)} cached tracks", file=sys.stderr)
        else:
            asyncio.run(online(args))
        return 0
    except KeyboardInterrupt:
        print("Canceled.", file=sys.stderr)
        return 130
    except UserError as exc:
        print(f"Error: {exc}", file=sys.stderr)
    except Exception as exc:
        # Avoid printing raw OAuth HTTP bodies, which could contain credentials.
        def concise(e):
            if isinstance(e, UserError):
                return str(e)
            if hasattr(e, "exceptions"):
                return "; ".join(concise(x) for x in e.exceptions)
            return type(e).__name__
        print(f"Error: {concise(exc)}. Check connectivity, permissions or run logout/login if authorization failed.", file=sys.stderr)
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
