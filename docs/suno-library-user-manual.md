# List and download tracks with Suno Library CLI

Use `suno-library` to find completed tracks in your Suno account and save
individual recordings as MP3 or WAV files. You can check whether a track
requires a download credit before you save it.

For a desktop grid with download filters and sorting, choose **Suno Library…**
on the main window of Suno Music Project or use **File → Suno Library…**.
Open or create a project to download tracks. The [project import workflow](suno-ai-music-project-user-manual.md#import-tracks-from-your-suno-library)
saves the selected audio and lyrics inside that project.

[Sign in](#1-sign-in) · [List tracks](#2-list-your-tracks) ·
[Choose a recording](#3-choose-the-right-recording) ·
[Check credits](#4-check-download-credits) · [Download](#5-download-the-track) ·
[Play a file](#play-saved-audio) · [Work offline](#offline-catalog)

## 1. Sign in

You need a Suno account, an internet connection and the
[installed suite](../README.md#installation). Open a terminal and run

```bash
suno-library --help
suno-library login
```

If a browser opens, sign in to the Suno account that contains your tracks
and approve access. The CLI reuses a valid sign-in from Suno Music Project.
You can continue when the terminal prints

```text
Suno authorization and library access verified.
```

If you cannot open a browser on this computer, run `suno-library --no-browser login`.
Open the printed link in a browser, authorize access and paste the final
redirect URL into the terminal when prompted. See the
[Suno OAuth setup guide](suno-oauth-setup.md#3-authorize-from-a-terminal).

## 2. List your tracks

```bash
suno-library list
```

Each row shows the **track ID**, creation date, duration in minutes and
seconds, and title. Here is an example with two recordings of the same song.

```text
86d7dea1-ff1d-48e6-b29d-27d55f36e0af  2026-12-20  03:09  Harbor Light
b6d7dea1-ff1d-48e6-b29d-27d55f36e0af  2026-12-21  03:42  Harbor Light
```

The long ID at the start of each row is the track’s UUID. Copy the entire
ID, including hyphens. A duration of `--:--` means Suno supplied no usable
duration. The CLI fetches all pages, up to 50 tracks per request, and
counts each ID once. Deleted or unfinished tracks fall outside this list.

To narrow the results, use one of these commands. Replace the example
title with yours and keep the quotation marks around titles with spaces.

| What you want to see | Command |
| --- | --- |
| Matches by title or style | `suno-library search "Harbor Light"` |
| Tracks you liked | `suno-library list --liked` |
| Private tracks | `suno-library list --visibility private` |
| Public tracks | `suno-library list --visibility public` |
| Tracks Suno marks as downloaded | `suno-library list --downloaded` |
| Remasters | `suno-library list --origin remaster` |

`--downloaded` reflects your Suno account history. A file may be on a
different computer. You can also filter online lists and searches by
`--workspace-id` or use `--origin upload`, `--origin cover` or
`--origin extension`. Run `suno-library list --help` for all options.

## 3. Choose the right recording

For the 3-minute, 42-second recording in the example, copy the second
row’s UUID. In Bash, run the following command, paste **your own track ID**
at the prompt and press **Enter**. Keep this terminal open for the next steps.

```bash
read -r -p "Track ID: " TRACK_UUID
```

The commands below use `"$TRACK_UUID"` to refer to that ID. To choose another
track, repeat the command and paste its ID.

If you prefer to use the title, ask for numbered matches first.

```bash
suno-library versions "Harbor Light"
```

```text
01  86d7dea1-ff1d-48e6-b29d-27d55f36e0af  2026-12-20  03:09  Harbor Light
02  b6d7dea1-ff1d-48e6-b29d-27d55f36e0af  2026-12-21  03:42  Harbor Light
```

The CLI prefers exact title matches and numbers them oldest first, using
the UUID to break ties. These numbers describe the current search results.
Use the UUID for a recording you want to find again later.

## 4. Check download credits

```bash
suno-library check-download "$TRACK_UUID" --format both
```

This checks MP3 and WAV separately without saving audio or spending a
credit. The first line identifies the track. Check the title and ID before
continuing. An example result looks like this.

```text
Harbor Light (b6d7dea1-ff1d-48e6-b29d-27d55f36e0af)
MP3: available without a download credit
WAV: available without a download credit
```

- **Available without a download credit** means you can save that format
  with `--free-only`.
- **Requires one download credit** means you can skip that format or
  approve the credit when you download.
- **Suno is preparing the file** means you can check again later.

Suno counts multiple formats of the same song as one download. Use the
live check to see what applies to your account.
[Suno download allowances](https://help.suno.com/en/articles/13926209)

## 5. Download the track

For the example above, save the MP3 without spending a credit.

```bash
suno-library download "$TRACK_UUID" --format mp3 --free-only
```

The CLI prints the full path after `MP3: saved to`. If it finds a valid
local copy for that ID and format, it prints `already saved at` and reuses
the file. Repeat steps 3–5 for each recording you want.

### Choose the format and folder

MP3 is the default. Use `--format wav` for WAV or `--format both` for both
formats. To save both in a folder of your choice, run

```bash
suno-library download "$TRACK_UUID" --format both --free-only --directory ~/Music/Suno
```

The CLI creates the folder if needed. Without `--directory`, it saves audio
in `~/.local/state/suno-library/audio/` on Linux. If you set `XDG_STATE_HOME`,
the folder is `$XDG_STATE_HOME/suno-library/audio/`. With `--state-dir`, it
uses the `audio/` subfolder of that directory.

The filename includes the title and UUID, for example
`Harbor Light - b6d7dea1-ff1d-48e6-b29d-27d55f36e0af.mp3`. This keeps
same-title recordings separate. The CLI replaces unsafe filename characters
and shortens long titles. It also recognizes older files by UUID.

### Approve a credit only when you want to spend it

If a different track requires a credit, select its UUID as in step 3.
To allow a credit prompt, leave out `--free-only`. For example, to request
its WAV file, run

```bash
suno-library download "$TRACK_UUID" --format wav
```

If Suno requires a credit, the terminal asks

```text
Download "River Road" as WAV using one Suno download credit? [y/N]
```

Type `y` or `yes` and press **Enter** to approve. Press **Enter** alone or
type `n` to decline. With `--free-only` or without an interactive terminal,
the CLI skips formats that need a credit.

### Download by title instead of ID

If a title has one match, use the title alone.

```bash
suno-library download "River Road" --free-only
```

For several matches, use the number from `versions`. These commands select
the second recording in the example.

```bash
suno-library check-download "Harbor Light" --version 2 --format mp3
suno-library download "Harbor Light" --version 2 --format mp3 --free-only
```

The filename includes `version 02` when you use `--version`. A UUID already
identifies a recording, so use `--version` only with a title.

## Play saved audio

Install FFmpeg with `ffplay` on your PATH. On Ubuntu or Debian, run
`sudo apt install ffmpeg`. Playback uses local files and works offline.

```bash
suno-library play "$TRACK_UUID"
suno-library play "$TRACK_UUID" --format wav
suno-library play "$TRACK_UUID" --directory ~/Music/Suno
```

Use the same folder you used for the download. The player prefers MP3 and
falls back to WAV. Press **Ctrl+C** to stop. You can also use a unique
cached title. Each download saves the track’s metadata in the local catalog.

## Troubleshooting

| What happened | What to do |
| --- | --- |
| The command is missing | Check the [installation guide](../README.md#installation) and open a new terminal. |
| The list shows the wrong account | Follow [Switch accounts](#switch-accounts). |
| Several tracks have the same title | Copy the desired UUID or run `versions` and choose a number with `--version`. |
| The download is incomplete | Check which format succeeded. With `--format both`, a skipped or failed format gives a nonzero exit status even if the other file saved. Retry just the missing format in the same folder. |
| Suno is still preparing the file | The CLI waits up to eight minutes for each file. Run `check-download` again later, then retry when ready. |
| Playback cannot find the file | Check the saved path and pass the same `--directory` or `--state-dir` used for the download. |

## Offline catalog

While connected, run `sync` to save metadata locally. Use `sync --with-lyrics`
instead to fetch individual track details as well. This takes longer.
Sync adds or updates records and preserves existing lyrics, project links
and records that have disappeared from the online library.

```bash
suno-library sync
suno-library list --offline
suno-library search "Harbor Light" --offline
suno-library export --offline --format json -o catalog.json
```

Offline mode reads cached metadata. Downloading audio still requires a
connection. Offline search covers title and style. Use online mode for
filters such as `--liked` and `--downloaded`.

The default catalog is `~/.local/state/suno-library/library.sqlite3` or
`$XDG_STATE_HOME/suno-library/library.sqlite3`. Put global options before
the command. Use `--db` to change just the database, or `--state-dir`
to keep both the catalog and audio in a different location.

```bash
suno-library --db ~/Music/suno-personal.sqlite3 sync
suno-library --db ~/Music/suno-personal.sqlite3 list --offline
suno-library --state-dir ~/.local/state/suno-work sync
```

## Export metadata and lyrics

```bash
suno-library export --format csv -o songs.csv
suno-library export --format json -o songs.json
suno-library lyrics "$TRACK_UUID" -o lyrics.txt
```

JSON preserves the returned metadata. CSV uses selected fields and escapes
formula-like strings. Lyrics retain section markers. Instrumental tracks
may lack lyrics. Omit `-o` to print to the terminal. Output files replace
the specified path atomically.

Use `suno-library link "$TRACK_UUID" ~/Videos/Harbor-Light/project.json`
to associate a synced track with a local video project. Use
`suno-library tools` to list the tools Suno exposes to your account.

## Switch accounts

The CLI and Suno Music Project share a single authorization. Close the
desktop app and run `suno-library logout` to remove the saved local
authorization for both. This keeps the catalog and downloaded files.

In Suno Music Project, choose **Settings → Suno Authorization Browser…**
and select the desired Chrome profile or system browser. A profile change
applies at the next sign-in. Run `suno-library login` and authorize the
new account. Use a separate `--state-dir` for each account to keep their
catalogs and downloads apart. See the
[account switching guide](suno-oauth-setup.md#authorize-a-different-account).

## Scope and security

The CLI uses Suno’s library and audio tools over the shared MCP connection.
It requires a Suno account and no Venice API key. The CLI uses signed audio
URLs for the immediate download and keeps them out of the catalog and
terminal output. Keep credentials, catalogs, exports and audio out of Git.
