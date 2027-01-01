# Programming User Manual

Venice.ai Tools and Suno Music Project

Programmer reference for the shared Python modules

For a first integration, run the [offline example](#24-build-a-local-catalog-and-video)
from the repository root. It produces a searchable image catalog, a styled
HTML report and a video project you can reopen in NLVE. For a specific task,
start with the [module finder](#where-to-begin). The [Creator User Manual](Creator%20User%20Manual.md)
shows how the desktop applications use the resulting files.

## Contents

- [1. Development environment](#1-development-environment)
- [2. Application architecture](#2-application-architecture)
- [3. Image editing](#3-image-editing)
- [4. Image editor GUI](#4-image-editor-gui)
- [5. Venice image pricing](#5-venice-image-pricing)
- [6. Text-to-speech](#6-text-to-speech)
- [7. HTML text extraction](#7-html-text-extraction)
- [8. Music-video and subtitle processing](#8-music-video-and-subtitle-processing)
- [9. Video project management](#9-video-project-management)
- [10. Video project wizard](#10-video-project-wizard)
- [11. Still-title preview](#11-still-title-preview)
- [12. Slideshow projects](#12-slideshow-projects)
- [13. Suno authorization and MCP](#13-suno-authorization-and-mcp)
- [14. Suno music projects](#14-suno-music-projects)
- [15. Venice songwriting](#15-venice-songwriting)
- [16. Qt themes](#16-qt-themes)
- [17. Integration, testing and maintenance](#17-integration-testing-and-maintenance)
- [18. Audio post-processing](#18-audio-post-processing)
- [19. Non-linear video editing](#19-non-linear-video-editing)
- [20. Production projects](#20-production-projects)
- [21. Image to Text](#21-image-to-text)
- [22. Venice credential storage](#22-venice-credential-storage)
- [23. Text Colorizer](#23-text-colorizer)
- [24. Build a local catalog and video](#24-build-a-local-catalog-and-video)
- [25. Story Writer projects](#25-story-writer-projects)
- [26. Illustrated Story](#26-illustrated-story)
- [27. Reference to Image projects](#27-reference-to-image-projects)

## 1. Development environment

Import the shared `modules` package from a checkout. For a separate application,
add the checkout root to your environment's Python search path and install its
root requirements in the same environment. Keep the package directory intact
so imports between modules and bundled resources resolve. For example, from
the checkout root on Linux, run `PYTHONPATH="$PWD" python /path/to/my_tool.py`.
Use a pinned checkout when you depend on specific signatures or project formats.

The repository requires Python 3.10 or later. The examples in this manual run
from a source checkout. For desktop shortcuts and commands on `PATH`, see the
[Linux installer](../README.md#install-for-the-current-linux-user).
Run these development setup commands from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Install FFmpeg and FFprobe for video, subtitles, and audio duration probing. FFmpeg must include the libass subtitles filter for caption rendering. Demucs and faster-whisper support local stem separation and transcription, and their first use may download model weights. PySide6 provides the desktop interfaces. Requests, Pillow, Beautiful Soup and Markdown handle Venice API calls, image data and text extraction. Suno connectivity uses the MCP client, httpx2 and Pydantic.

### Linux installation and packaging

`install.py` provides the per-user installation and upgrade workflow.
`default_destination()` returns a `Path` under the absolute `XDG_DATA_HOME`
directory, or under `~/.local/share` when that variable is unset or relative.
`main()` parses `--destination` and `--gui` and returns a process status.
`install_gui.run_gui(destination)` starts the Tkinter interface with the given
directory pre-filled and returns a process status when the window closes.
Its `InstallerWindow(root, destination)` runs `install.py --destination` in
a background subprocess, forwarding its combined output through a queue to
the Tk event loop. Tkinter is provided by the OS `python3-tk` package on
Ubuntu and Debian.

The `build-deb.py` script stages the application sources, resources, desktop
entries and maintainer scripts and invokes `dpkg-deb` to create the
architecture-independent `venice-ai-tools` package. Use `--version` and
`--output-dir` to control the archive name and destination. APT owns the
application files under `/usr/share/venice-ai-tools` and commands in `/usr/bin`.
The package's `postinst` calls `configure_runtime(destination)` in
`packaging/debian/configure_runtime.py` to install `requirements.txt` in a
versioned private environment under `/var/lib/venice-ai-tools`. The runtime
helper shares the environment creation and atomic release publication logic
with `install.py`. It reuses a compatible environment when the Python ABI and
requirements remain the same and only publishes a new environment after
dependency installation and `pip check` succeed. The system launcher holds a
shared release lock while an application is running. The package's `postrm`
removes the package-managed runtime when the package is uninstalled.
See the [Linux installer user manual](linux-installer-user-manual.md).

Run Python from the repository root so that `modules` is importable. Use the normal Python import statements in this manual, including when developing a separate command-line script.

### Credentials and network operations

Venice API examples use the selected shared credential source. Configure a
password-protected native keyring with the [Keyring manager](venice-ai-keyring-user-manual.md),
or use `VENICE_API_KEY` or an explicit key in environment mode. Environment-mode
resolution also supports local `.env` or `venice.env` files. Suno uses a separate
OAuth authorization flow. Its tokens are stored in the account's private data directory.

```bash
python venice-ai-keyring.py store
python venice-ai-image-edit.py --list-models
python -m modules.suno_mcp
```

Model discovery and Suno tool discovery are read-only service calls. Image generation, image descriptions, speech, songwriting and song-generation requests can consume service credits. Examples that invoke generation are identified in the text. Local media examples require the referenced input files. Keep credential files outside source control and generated project documents.

### Common conventions

All desktop windows use [modules.qt_menus](../modules/qt_menus.py) for
standard menu actions. `add_quit_action(window, file_menu=None, *, budget_root=None)` returns a
`QAction` that invokes the window's existing `close()` handler and creates a
File menu when none is supplied. It assigns Qt's `QKeySequence.StandardKey.Quit`
so the shortcut follows the host platform. `add_full_screen_menu(window)`
returns an `F11` action in a View menu that switches the window between normal
and full-screen modes. `add_about_menu(window, name, purpose)`
returns the About action in a Help menu, displays the application's name and
purpose, and credits Michael Uman. Project actions use their native create,
open and save handlers, including their existing validation and unsaved-work
checks. A `budget_root` callback adds **Project Budget…** and resolves the active folder when the action runs. The File menu includes **Storage Settings…**. The action opens
`modules.qt_menus.StorageDialog(parent)`, which offers the recent roots in an
editable **Projects** dropdown, saves the shared Projects root
and emits `saved` on success. A window with `refresh_storage_defaults()`
can update its standalone form at that point.

`modules.qt_menus.RecentProjects(file_menu, settings, open_action, opener, *, kind)`
inserts **Recent Projects** after the supplied action and follows its enabled
state. Keep the instance on the window. Pass the app's own `QSettings` and
an opener that accepts `path=Path(...)` and performs the usual switch checks.
Call `remember(path)` after a successful create, open or Save As. For a
directory-based project, pass its manifest. The helper stores up to five
distinct absolute paths in `projects/recent`. It checks each manifest against
`kind` at registration, menu refresh and selection. The shared
`modules.document_queue.project_type(data)` returns the declared project type,
recognizes legacy formats by their fields and returns `None` for unknown data.
Project Browser uses the same identification rules. Suno's
`choose_project(*, path=None)` saves the active
project before opening the supplied path or showing its file picker.

`qt_menus.add_quit_action` also adds **File → Project Browser…** to other
desktop tools. `choose_project_name(parent, title)` returns a name and a
Boolean acceptance flag. Its editable list offers the existing folders.
`launch_app(command, *arguments)` starts an installed launcher or the
corresponding script in the current environment. It passes each argument
separately and raises an exception if startup fails.

`open_startup_project(app, handler)` passes `path=Path(...)` to the native
open handler for `--project <manifest>`. Story Writer, Illustrated Story,
Text Colorizer, Text to Speech, Image Generator, Image to Text, Reference
to Image and Video Generator use this switch. Their `open_project` or
`_open_project` methods accept a keyword-only `path=None`. With no path,
they display the usual picker. Directory-based editors use the manifest's
parent. Other editors use their existing positional project argument.

#### Shared project and output directories

[modules.suite_storage](../modules/suite_storage.py) uses a single
`QSettings.IniFormat` file under Qt's `GenericConfigLocation`. The
`[directories]` group stores `projects`, which defaults to `~/Venice AI/Projects`.
Saving the setting creates no directories. New projects get `video`, `audio`,
`images`, `markdown`, `html` and `text` beneath their named folder.
Apps may add working directories. A named folder can contain multiple
app manifests. New project creation checks only the requesting app’s
manifest and preserves existing resources. Low-level project APIs still accept
explicit parents for embedding, tests and nested production projects.

| API | Behavior |
| --- | --- |
| `settings_path()` | Return the shared `venice-ai-tools/settings.ini` path. |
| `directories(projects=None)` | Return a mapping of directory keys to `Path` objects for the saved root or a proposed absolute root. |
| `recent_project_directories()` | Return up to five distinct saved Projects roots as a list of `Path` objects, newest first. Includes the current root from older settings files. |
| `save_directories(values)` | Validate and persist `values["projects"]` without creating directories. Move the resolved root to the front of `directories/recent_projects` and retain up to five entries. Raises `ValueError` or `OSError` on failure. |
| `document_queue.project_root(parent, name)` | Validate the name and return a path without creating the folder. Reject a symlink or a non-directory at the proposed path. |
| `document_queue.create_project_root(parent, name)` | Create or reuse the named folder and ensure the six directories in `document_queue.RESOURCE_FOLDERS` exist. |
| `document_queue.project_creation(parent, name, *, filename=None, suffix=None, folders=(), matches=None)` | Context manager yielding the shared root. Supply one fixed manifest filename or an app-specific suffix. Supply extra folders in parent-first order. An optional `matches` predicate recognizes older JSON records. On failure, remove only empty directories created by this attempt. |
| `document_queue.check_project_file(path, *, suffix=None, matches=None)` | Raise `FileExistsError` for an occupied manifest path or a matching app suffix in a renamed folder. |
| `document_queue.find_project_document(root, matches)` | Find the first local JSON object matching a predicate, or return `None`. Used to identify older and renamed manifests. |
| `project_directory(*, create=False)` | Return the resolved parent. With `create=True`, initialize the settings file on first use and ensure the parent exists. |
| `project_folders(parent=None)` | Return the sorted immediate, selectable project folders as paths. Defaults to the configured parent. Skips symlinks and creates no directories. |
| `output_directory(kind)` | Return the Projects root for standalone file dialogs, falling back to the home directory if the root is missing. |
| `new_project_file(name, suffix, *, matches=None)` | Prepare a shared directory and return the unused app manifest path. The caller publishes the initial file exclusively. |
| `project_destination(root, directory)` | Resolve a local destination and reject paths outside the project. |
| `video_project.project_asset(root, source, folder, *, reuse=True, copy_local=False)` | Return an existing internal path or copy a local source to a project subfolder. Set `copy_local=True` to copy a project-local source into the target folder. Reuse identical files by default and suffix name conflicts. |

For example, create a queue using the desktop parent with
`TtsProject.create(project_directory(create=True), "Narration", copy_sources=True)`.
The speech and colorizer GUIs enable source copying for new projects using `copy_sources=True`.
Their manifests record `copy_sources` and, for each imported document,
an optional `origin` for deduplication during rescans. Processing reads
`source` inside the project. Older manifests retain their original paths.

#### Project Browser

[modules.project_browser](../modules/project_browser.py) offers
`scan_projects(parent=None)` and `inspect_project(root)`. The first returns
a list of `ProjectFolder` records for the configured or supplied parent.
The second reads one project directory. Both inspect on-disk records without
restoring folders, writing sidecars or launching editors. Missing parents
produce an empty list in `scan_projects`. An unreadable project document
adds an entry to `errors` while other documents remain available.

`ProjectFolder` exposes `root`, `documents`, `inputs`, `outputs`, `errors`
and the `problems` count. Each `ProjectDocument` has a display `name`,
manifest `path`, suite `command` and `arguments` tuple. Each `ProjectFile`
contains the resolved `path`, `status` and modification time `modified`
in seconds since the epoch. File and error dictionaries use paths as keys.

```python
from modules.project_browser import scan_projects

for folder in scan_projects():
    print(folder.root, folder.problems)
    for document in folder.documents:
        print(document.name, document.path)
```

`project_browser_gui.ProjectBrowserWindow()` starts a scan on show.
`refresh()` uses `qt_worker.RequestWorker` and preserves the current folder
when possible. The browser launches a selected document with
`launch_app(document.command, *document.arguments)`.

- Paths are usually strings or `pathlib.Path` values. Functions that use path methods directly require a `Path` object as documented.
- Resource paths stored in modern project documents are relative to the project root when the asset is owned by the project. Global and project-local character references are resolved through their respective libraries. Legacy paths may be absolute or relative to the project document.
- Quantities such as subtitle positions, media durations, delays and slide durations use seconds. The slideshow renderer converts seconds to frame counts at 30 fps.
- Synchronous API and media functions can take considerable time. Call them from a worker thread when integrating with PySide6. Suno MCP requests use `asyncio`.
- Many media functions accept a `threading.Event` as a cancellation flag. Set the flag to request cancellation. The media helpers generally report cancellation through `OperationCancelled`. Suno generation records the paused status in the project.
- Use separate output paths for source and resulting media. Several low-level FFmpeg and TTS functions replace their destination. Creating or saving project documents and importing media have their own collision and publication behavior.

The package initializer, [modules/__init__.py](../modules/__init__.py), identifies the shared helper package and declares no functions or classes. Import from an individual module.

The code also exposes inline documentation through Python's help system.

```bash
python -m pydoc modules.image_edit
python -m pydoc modules.music_video
python -m pydoc modules.suno_music_project
python -m pydoc modules.suno_library
python -m pydoc modules.venice_budget
python -m pydoc modules.scene_planning
```

The reference below omits inherited library methods and lists locally defined APIs. Constructor signatures are shown alongside the class descriptions, computed properties are labeled as properties, and underscore-prefixed implementation routines are described for maintenance.

### Shared Venice project usage

[modules/venice_budget.py](../modules/venice_budget.py) stores requests in
`metadata/venice-budget.sqlite3` below the shared project root. Every write
uses its own SQLite transaction. A unique request ID prevents replayed
responses from adding a second row. Requests with no ID get independent rows.
The record stores only the UTC time, application, endpoint, model, request ID,
token counts, currency amounts and estimate flag.

| API | Behavior |
| --- | --- |
| `ProjectBudget(root, application)` | Captures a folder and application name before a worker starts. Pass it as the optional `budget` argument to shared generation functions. Omit the argument for standalone requests. |
| `record(response, endpoint, model, *, data=None, estimate=None)` | Reads token usage and split currency costs from a successful response. A supplied USD estimate is used only when both reported amounts are absent. |
| `image(response, endpoint, payload, pricing=None, *, data=None, reference_count=None)` | Estimates the requested variants, resolution and edit inputs from the model price list if needed. |
| `speech(response, model, characters)` | Records one speech chunk at the advertised USD rate per million characters. |
| `read_budget(root)` | Reads `Usage` entries newest first. Returns an empty list for a missing database and creates no files. |
| `summarize(entries)` | Returns a `BudgetSummary` with request count, input, output and total tokens, reported and estimated USD, DIEM and unpriced count. Currency values use `Decimal`. |
| `BudgetDialog(root, parent=None)` | The dialog in `modules.venice_budget_gui` reads the project record offline. Call `refresh()` to load new requests. |

The video workers record accepted queue submissions with a matching USD quote
when available. Polls, quotes, cached outputs and local processing add no rows.
Pricing lookup uses the public model catalog when the caller lacks prices.
A failed database write logs a warning without retrying the generation.

## 2. Application architecture

The top-level Python scripts provide user interfaces and coordinate operations. The shared modules expose data models, service clients, file operations, rendering and reusable Qt components. A headless script can import the required data or service module without starting a desktop event loop.

| Application or utility | Entry point | Principal shared dependencies |
| --- | --- | --- |
| Story Writer | [venice-ai-story-writer.py](../venice-ai-story-writer.py) | `story_project` for history and exports, `word_lookup` for references, `tts` for narration. Venice chat runs in the script. |
| Project Browser | [venice-ai-project-browser.py](../venice-ai-project-browser.py) | `project_browser`, `project_browser_gui`, `suite_storage`, `qt_worker` and `qt_menus`. |
| Illustrated Story | [venice-ai-illustrated-story.py](../venice-ai-illustrated-story.py) | `illustrated_story_project`, `illustrated_story`, `markdown_converter`, `dictionary_menu`, `colorizer`, WeasyPrint and Qt PDF. |
| Image Generator | [venice-ai-image.py](../venice-ai-image.py) | `venice_pricing`, `tts` (credentials), `video_project` (character library). |
| Reference to Image | [venice-ai-reference-to-image.py](../venice-ai-reference-to-image.py) | `reference_to_image`, `image_edit`, `image_edit_gui` and the character library in `video_project`. |
| Image Editor | [venice-ai-image-edit.py](../venice-ai-image-edit.py) | `image_edit`, `image_edit_gui`. The executable dispatches to the CLI when arguments are supplied. |
| Image to Text | [venice-ai-image-to-text.py](../venice-ai-image-to-text.py) | `image_to_text`, `image_to_text_gui`, `image_to_text_project`, `image_catalog`, `image_catalog_gui`, `image_edit` for image decoding and `colorizer` for highlighting. Arguments select CLI mode. |
| Image Browser | [venice-ai-image-browser.py](../venice-ai-image-browser.py) | `image_catalog`, `image_catalog_browser_gui`, `image_edit_gui`, `qt_theme`, `qt_window`. An optional argument opens a catalog file or directory. |
| Character Editor | [venice-ai-character-editor.py](../venice-ai-character-editor.py) | `character_editor`, `character_editor_gui`, `video_project`, `slideshow_project`, `image_edit`, `image_edit_gui`, `qt_theme`. |
| Video Generator | [venice-ai-video.py](../venice-ai-video.py) | `music_video` for cancellation and subprocess execution, `video_project` for duration choices and exclusive file publication, `mediaman` for remote selection and transfers. The Project Builder reuses the video generation worker. |
| Video Project Builder | [venice-ai-video-project.py](../venice-ai-video-project.py) | `video_project`, `scene_planning`, `music_video`, `project_wizard`, `scene_input_preview`, `title_preview`, `venice_pricing`. The script loads the Video Generator to reuse its video models and generation worker. |
| Music Slideshow | [venice-ai-slideshow-project.py](../venice-ai-slideshow-project.py) | `slideshow_project`, `slideshow_planning`, `scene_planning`, `image_edit`, `music_video`, `video_project`, `project_wizard`, `title_preview`, `tts`, `qt_theme`. |
| Suno Library CLI | [suno-library.py](../suno-library.py) | `suno_library`, `suno_mcp`, SQLite, CSV, JSON. |
| Production Project | [venice-ai-production.py](../venice-ai-production.py) | `production_project`, `production_project_gui`, `suno_music_project`, `audio_post_processing`, `video_editor`. |
| Non-linear Video Editor | [venice-ai-nlve.py](../venice-ai-nlve.py) | `video_editor`, `video_editor_preview`, `video_editor_gui`, `music_video`, `qt_theme`, `qt_window`. |
| Suno Music Project | [suno-ai-music-project.py](../suno-ai-music-project.py) | `suno_library`, `suno_mcp`, `suno_music_project`, `venice_songwriting`, `slideshow_project`, `tts`, `qt_theme`. |
| Audio Post-Processing | [venice-ai-audio-post-processing.py](../venice-ai-audio-post-processing.py) | `audio_post_processing`, `audio_timeline`, `audio_timeline_gui`, `audio_post_processing_gui`, `music_video`, `qt_theme`. |
| Classic Video Generator | [venice-ai-video-classic.py](../venice-ai-video-classic.py) | Contains its fixed-length video workflow and worker in the script. |
| Text Colorizer | [venice-ai-colorizer.py](../venice-ai-colorizer.py) | `colorizer_gui`, `colorizer_project`, `document_queue`, `dictionary_menu`, `colorizer` and `html_text_extractor`. |
| Text to Speech | [venice-ai-tts.py](../venice-ai-tts.py) | `tts`, `tts_project` and `html_text_extractor`. |
| Model Listing Helper | [list-models.py](../list-models.py) | Queries Venice models and prints metadata matching Wan 2.7. |
| API Keyring | [venice-ai-keyring.py](../venice-ai-keyring.py) | `venice_credentials`, `venice_credentials_linux`, `venice_credentials_windows`, `venice_credentials_macos`, `keyring_gui`, `qt_credentials`. |

The diagram shows the principal module relationships. Each arrow points from a caller to a dependency.

```mermaid
flowchart TD
    Editor["Image Editor GUI / CLI"] --> Edit["image_edit"]
    ImageText["Image to Text GUI / CLI"] --> Vision["image_to_text"]
    ImageText --> Catalog["image_catalog"]
    Browser["Image Browser"] --> Catalog
    Catalog --> Vision
    Vision --> Edit
    Character["Character Editor"] --> Edit
    Character --> Slide
    Character --> Video
    Edit --> Pricing["venice_pricing"]
    Edit --> Credentials["venice_credentials"]
    Credentials --> SecretService["Linux Secret Service"]
    Credentials --> WinCred["Windows Credential Manager"]
    Credentials --> MacKeychain["macOS Keychain"]
    TTS["tts (speech)"] --> Credentials
    Slide["Slideshow project"] --> Edit
    Slide --> Video["video_project"]
    Slide --> Media["music_video"]
    Wizard["project_wizard"] --> Video
    Video --> Media
    Preview["title_preview"] --> Media
    Song["suno_music_project"] --> Video
    Song --> MCP["suno_mcp"]
    MCP --> Media
    Writer["venice_songwriting"] --> Song
    Writer --> TTS
    Writer --> Credentials
```

### Where to begin

The module names below are relative to `modules`. For example, import
`Clip` with `from modules.video_editor import Clip`. Use the chapter links
for argument types, return values, error handling and file ownership.

| Task | Module and entry point | Chapter |
| --- | --- | --- |
| Edit a still | `image_edit.EditSession`, `image_edit.edit_image` | [3](#3-image-editing) |
| Embed a Qt image preview | `image_edit_gui.ImagePreview` | [4](#4-image-editor-gui) |
| Estimate an image request | `venice_pricing.image_unit_price` | [5](#5-venice-image-pricing) |
| Narrate a document | `tts.text_file_to_mp3`, `tts_project.TtsProject` | [6](#6-text-to-speech) |
| Read HTML | `html_text_extractor.extract_text_from_html` | [7](#7-html-text-extraction) |
| Align lyrics | `music_video.align_lyrics_to_words` | [8](#8-music-video-and-subtitle-processing) |
| Plan scenes and characters | `video_project.plan_scene_durations`, `scene_planning.plan_video_prompts`, `character_editor.generate_character_views` | [9](#9-video-project-management) |
| Create a project wizard | `project_wizard.NewProjectWizard` | [10](#10-video-project-wizard) |
| Preview a title | `title_preview.StillTitlePreview` | [11](#11-still-title-preview) |
| Render a slideshow | `slideshow_project.render_slideshow` | [12](#12-slideshow-projects) |
| Connect to Suno | `suno_mcp.connect_suno` | [13](#13-suno-authorization-and-mcp) |
| Manage song requests | `suno_music_project.MusicProject` | [14](#14-suno-music-projects) |
| Prepare a draft | `venice_songwriting.parse_songwriting` | [15](#15-venice-songwriting) |
| Style Qt windows | `qt_theme.theme_palette` | [16](#16-qt-themes) |
| Mix audio | `audio_post_processing.AudioProject`, `audio_timeline.TimelineEdit` | [18](#18-audio-post-processing) |
| Assemble a film | `video_editor.VideoEditorProject`, `video_editor.render_project` | [19](#19-non-linear-video-editing) |
| Publish a mix | `production_project.ProductionProject` | [20](#20-production-projects) |
| Describe and catalog images | `image_to_text.describe_image`, `image_catalog.apply_catalog` | [21](#21-image-to-text) |
| Authenticate a request | `venice_credentials.VeniceRequestAuth` | [22](#22-venice-credential-storage) |
| Highlight documents | `colorizer.story_html`, `colorizer_project.ColorizerProject` | [23](#23-text-colorizer) |
| Save story prompts and responses | `story_project.StoryProject` | [25](#25-story-writer-projects) |

## 3. Image editing

Source file [modules/image_edit.py](../modules/image_edit.py).

This is the headless API and session implementation for instruction-driven image editing. It discovers model metadata, validates local images, submits edits to Venice, keeps immutable revisions and exports image data. It imports Pillow and Requests without importing Qt.

### Constants and errors

| Name | Meaning |
| --- | --- |
| `API_BASE_URL` | `https://api.venice.ai/api/v1` |
| `DEFAULT_MODEL` | `firered-image-edit` |
| `HTTP_TIMEOUT` | Connect and read timeouts of 30 and 240 seconds. |
| `MAX_IMAGE_BYTES` | 25,000,000 bytes. Uploads must be smaller than this value. |
| `MIN_IMAGE_PIXELS`, `MAX_IMAGE_PIXELS` | 16,384 and 33,177,600 total pixels for input validation. |
| `MAX_PROMPT_LENGTH` | Fallback prompt limit of 32,768 characters. Individual models may impose smaller limits. |
| `IMAGE_FORMATS` | Maps PNG, JPEG and WebP filename extensions to Pillow formats. |
| `ImageEditError` | A `RuntimeError` subclass for Venice request failures, missing credentials and malformed service results. |

### EditModel

`EditModel(model_id, name, pricing={}, constraints={}, privacy="", uncensored=False)` is a frozen dataclass. The mapping defaults are independent dictionaries for each instance.

| Attribute or method | Behavior |
| --- | --- |
| `model_id`, `name` | Service model identifier and human-readable name. |
| `pricing`, `constraints` | Raw pricing and capability metadata returned by Venice. |
| `privacy` | Reported privacy tier. |
| `uncensored` | True only when Venice returns the boolean `true` in `model_spec.uncensored`. |
| `resolutions` (property) | Tuple of advertised resolution tiers, or an empty tuple. |
| `aspect_ratios` (property) | Tuple of single-image aspect ratios. Empty when the model explicitly disables that control. |
| `prompt_limit` (property) | Maximum prompt character count from metadata or fallback. |
| `max_input_images` | Uses the model’s advertised limit. Without a limit, the fallback is one for `combineImages=false` and three otherwise. |
| `base_price(resolution=None)` | Returns the base USD edit price as a float, or `None`. Uses the model's default resolution and quality when available, with a fallback to its inpainting price. Optional image-input and enhancement charges are excluded. |

### EditImage

`EditImage(data, format, width, height, blurred=False)` is a frozen dataclass representing an image snapshot. Prefer the factory methods so its metadata is verified. `blurred` records a positive `x-venice-is-blurred` response header for an edit. This flag is held in memory.

| Attribute or method | Behavior |
| --- | --- |
| `data`, `format`, `width`, `height` | Encoded bytes, Pillow format name and pixel dimensions. |
| `from_bytes(data, *, blurred=False)` (class method) | Creates an immutable snapshot of a PNG, JPEG or WebP. Fully decodes the image and raises `ValueError` on invalid or unsupported data. |
| `has_visible_detail()` | Estimates local color variation in a thumbnail. Returns false for flat colors and smooth gradients. |
| `validate_generated_pixels()` | Checks the decoded response using `validate_generated_pixels(image)` on a Pillow image. Raises `ValueError` for an entirely black or fully transparent result. |
| `from_file(path)` (class method) | Reads the file and calls `from_bytes()`. The snapshot retains its bytes when the source file moves or changes. |
| `validate_input()` | Raises `ValueError` when the encoded size or total pixel count falls outside the Venice upload constraints. |
| `save(path)` | Exports to the format indicated by the filename extension, atomically replaces the destination and returns a `Path`. Matching formats preserve the original bytes. Conversion to JPEG places transparency on a white background. |

### EditRevision and EditSession

`EditRevision(image, parent=None, prompt="", model="")` stores the image, parent revision index, edit instruction and model ID. The original revision has no parent.

`EditSession(original)` creates an in-memory history with index 0 referring to the original `EditImage`. The public `revisions` list contains all completed revisions. The `current_index` points to the active revision.

| Method or property | Behavior |
| --- | --- |
| `current` (property) | Returns the active `EditRevision`. |
| `can_redo` (property) | Indicates whether an undone revision can be restored. |
| `add(image, prompt, model)` | Appends a successful revision using the current index as its parent and selects the new revision. Clears redo navigation. |
| `select(index)` | Selects an existing revision and clears redo navigation. Raises `IndexError` for an invalid index. |
| `undo()` | Selects the current revision's immediate parent and records the undone child for redo. |
| `redo()` | Restores the most recently undone revision. |

Editing after undo or selecting an earlier revision creates a new branch. Previous branches remain in the revision list. The session stores images in memory. Save individual versions to retain them across process restarts.

### Functions

| Signature | Behavior |
| --- | --- |
| `fetch_edit_models(*, api_key=None, api_base_url=API_BASE_URL, timeout=HTTP_TIMEOUT)` | Calls `GET /models?type=inpaint`. Returns a list of `EditModel` values sorted by name. |
| `edit_image(source, prompt, *, model=DEFAULT_MODEL, api_key=None, resolution=None, aspect_ratio=None, enhance_prompt=False, safe_mode=None, api_base_url=API_BASE_URL, timeout=HTTP_TIMEOUT, budget=None)` | Accepts an `EditImage` or a file path and a directional prompt. Validates the upload and known model constraints, sends a base64 JSON request to `POST /image/edit`, requests PNG and returns a decoded `EditImage`. |
| `edit_images(sources, prompt, *, model=DEFAULT_MODEL, api_key=None, resolution=None, aspect_ratio=None, enhance_prompt=False, safe_mode=None, api_base_url=API_BASE_URL, timeout=HTTP_TIMEOUT, budget=None)` | Accepts ordered paths or `EditImage` objects. One image uses `/image/edit` with `model` and `image`. Multiple images use `/image/multi-edit` with `modelId` and `images`. Returns a decoded `EditImage`. |
| `main(argv=None)` | CLI entry point. Parses arguments, lists models or runs sequential edits. Returns 0 on success or 1 on an operational failure. Invalid arguments use the standard argparse error exit. |

Pass a discovered `EditModel` to `edit_image()` when local model-specific validation is needed. A string model ID is also accepted. Leaving `resolution`, `aspect_ratio` and `safe_mode` unset preserves the service defaults. The edit response is saved only after decoding. Service failures raise `ImageEditError`, while invalid local inputs can raise `ValueError` or `OSError`.

Internal routines `_headers(api_key)` and `_check_response(response)` resolve authentication and translate HTTP failures.

### Example — inspect models

This calls the model catalog without generating an image.

```python
from modules.image_edit import fetch_edit_models

for model in fetch_edit_models():
    print(model.model_id, model.privacy, model.base_price())
    print("  Resolutions:", model.resolutions)
    print("  Aspect ratios:", model.aspect_ratios)
```

### Example — sequential editing through the Python API

The example makes two billable image-edit requests. Supply a local `original.png` that satisfies the upload constraints.

```python
from modules.image_edit import EditImage, EditSession, edit_image

original = EditImage.from_file("original.png")
session = EditSession(original)
model = "firered-image-edit"

for prompt in (
    "Replace the cloudy sky with a warm sunset.",
    "Remove the sign near the road.",
):
    result = edit_image(session.current.image, prompt, model=model)
    session.add(result, prompt, model)
    result.save(f"revision-{session.current_index}.png")

session.undo()
session.current.image.save("previous.png")
session.redo()
session.current.image.save("final.png")
```

### Example — use the command-line interface

```bash
python venice-ai-image-edit.py
python venice-ai-image-edit.py --list-models
python venice-ai-image-edit.py --input original.png --output final.png --model firered-image-edit --prompt "Make the sky orange" --prompt "Remove the trees"
python -m modules.image_edit --help
```

The CLI applies repeated `--prompt` values in order and updates the destination after each successful edit. If a later request fails, the latest saved result remains available. Use `--resolution`, `--aspect-ratio`, `--enhance-prompt`, `--safe-mode` or `--no-safe-mode` as needed. Output format follows the filename extension. See the [Image Editor user manual](venice-ai-image-edit-user-manual.md) for desktop operation.

### Example — offline revision history

```python
# Offline example
from io import BytesIO
from PIL import Image
from modules.image_edit import EditImage, EditSession

def snapshot(color):
    buffer = BytesIO()
    Image.new("RGB", (128, 128), color).save(buffer, format="PNG")
    return EditImage.from_bytes(buffer.getvalue())

session = EditSession(snapshot("white"))
session.add(snapshot("red"), "Make it red", "example-model")
session.add(snapshot("blue"), "Make it blue", "example-model")
session.undo()
session.add(snapshot("green"), "Make it green", "example-model")

assert len(session.revisions) == 4
assert session.current.parent == 1
assert session.revisions[2].prompt == "Make it blue"
```

## 4. Image editor GUI

Source file [modules/image_edit_gui.py](../modules/image_edit_gui.py).

The Qt layer presents the reusable image session with two previews, model controls, history and a prompt editor. All widget mutations belong on the application's GUI thread. Synchronous network requests are performed by a `RequestWorker`.

### Image model selectors

`populate_image_models(combo, models, selected_id, default_id="")` fills an editable
Qt combo box with `EditModel` or `TextImageModel` objects and prefixes flagged items
with **[Uncensored]**. It selects the requested ID, the default ID if available,
or the first item. `selected_image_model(combo, model_class)` resolves a label
or typed ID to a catalog model, or creates a model for a custom ID.

### RequestWorker (QThread)

`modules.qt_worker.RequestWorker(operation, parent=None)` is also available from `modules.image_edit_gui`. It receives a zero-argument callable, usually a partially bound API function.

| Method or signal | Behavior |
| --- | --- |
| `run()` | Executes the callable in the background and emits the result or failure. Use the inherited `start()` method to launch the worker off the GUI thread. |
| `result_ready(object)` | Signals a successful operation result. |
| `failed(str)` | Signals an error message for an exception raised by the operation. |

`open_in_image_viewer(path)` opens a local image through Qt's desktop services.
It raises `OSError` if the file is missing or the viewer cannot open it.

### ImagePreview (QLabel)

`ImagePreview(placeholder)` initializes an aspect-preserving preview widget.

| Method | Behavior |
| --- | --- |
| `set_image(image)` | Loads an `EditImage` or clears the preview when passed `None`. Uses Qt auto-transformation for image orientation. |
| `set_pixmap(pixmap)` | Display a decoded `QPixmap` on the GUI thread. An empty pixmap restores the placeholder. |
| `update_preview()` | Rescales the stored source pixmap to the available widget area. |
| `resizeEvent(event)` | Repeats the fit when the widget dimensions change. |

### ImageEditorWindow (QMainWindow)

`ImageEditorWindow(*, theme_settings=None, on_theme_change=None)` creates the model selector, API key field, preview widgets and active revision controls. Its principal state is `session` (an `EditSession` or `None`), `source_path`, `saved_revisions`, and the active `worker`. Its Qt settings namespace is `VeniceAI/ImageEditor`. An embedded editor can supply its parent application's `QSettings` and a theme-change callback to share the appearance preference.

| Method | Behavior |
| --- | --- |
| `selected_model()` | Returns the current catalog `EditModel` or an option created from a manually entered model ID. |
| `refresh_models()` | Launches model discovery when a key is present and no request is running. |
| `models_loaded(models)` | Fills the model selector, retaining the selected ID when available. |
| `model_changed(*_args)` | Rebuilds the resolution and aspect-ratio controls from the selected model and retains supported selections. |
| `update_cost(*_args)` | Displays the base price and indicates optional enhancement charges. |
| `update_controls(*_args)` | Enables or disables controls according to the session, API key, prompt length and active request. |
| `confirm_discard()` | Returns whether it is acceptable to discard the current session after checking for unsaved revisions. |
| `open_image()` | Opens a file chooser and delegates loading to `load_image()`. |
| `load_image(filename)` | Reads and validates a source image, asks about unsaved edits, and initializes a new history. |
| `show_current_revision()` | Synchronizes the selected history list row, previews and controls. |
| `update_previews(*_args)` | Shows the active revision on the right and original or parent revision on the left. |
| `select_revision(index)` | Selects a revision from the history list. |
| `undo()`, `redo()` | Navigate the session's current branch and refresh the display. |
| `reset()` | Selects revision 0 while retaining the history. |
| `apply_edit()` | Starts an edit of the active image using the current model, prompt and settings. Sends the boolean state of `safe_mode_check` explicitly. |
| `edit_finished(prompt, model, image)` | Adds the edit to history and marks any reported blur. If the image lacks visible detail, warns the user and keeps the current revision selected. |
| `save_image()` | Prompts for a path and exports the selected revision. Tracks saved revision indices. |
| `start_request(operation, on_success, message)` | Starts the background worker, shows progress and disables conflicting actions. |
| `request_succeeded(result)` | Main-thread Qt slot that calls the registered success callback. |
| `request_failed(message)` | Qt slot that reports failure and preserves the current revision. |
| `request_finished()` | Qt slot that releases the completed thread, hides progress and updates controls. |
| `closeEvent(event)` | Defers closing during a request, checks unsaved edits and stores model/window preferences. |

The module's `main()` function creates a `QApplication`, shows the editor, starts the event loop and returns its exit status.

### Example — embed an image preview into a Qt window

```python
from PySide6.QtWidgets import QApplication
from modules.image_edit import EditImage
from modules.image_edit_gui import ImagePreview

app = QApplication([])
preview = ImagePreview("No image")
preview.set_image(EditImage.from_file("original.png"))
preview.resize(640, 480)
preview.show()
app.exec()
```

To use the full editor in an existing PySide6 application, create an `ImageEditorWindow()` after creating the `QApplication`, call `load_image(path)` if appropriate, and show the window. Retain a reference to the window for its lifetime.

### Image Generator model selection

New projects use `<name>.venice-image-project.json`. The window still opens
legacy `<name>.json` image projects. `write_project(path, *, output=None, new=False)`
writes the initial file exclusively with `new=True` and replaces the active
project settings on subsequent saves.

In [venice-ai-image.py](../venice-ai-image.py), `extract_image_models(data, model_type="image")`
returns a list of `ImageModelOption` objects for the requested model type.
The `uncensored` field defaults to `False` and is true only when Venice sends
`model_spec.uncensored` as JSON `true`. The picker prefixes those display labels
with **[Uncensored]** and lists them first within each model type. The
`inpaint` options also carry **[Image-to-image]** and their edit constraints.
`selected_model()` returns the model ID for requests and saved settings.
The **Safe mode** checkbox controls the separate `safe_mode` request field.

`ImageGenerationWorker.run()` checks each returned image before saving it.
It skips undecodable, entirely black, and fully transparent images. It reports
partial responses, the `x-venice-is-content-violation` header when true, and
any positive `content_policy_violation_count` in the generation response.
The `finished` signal supplies `(paths, enhanced_prompt, warning)`, with an
empty warning string for a complete result. If no variants are usable, the
worker emits `failed(str)`. `ImageGenerationWindow.generation_finished(paths,
enhanced_prompt, warning="")` shows the saved files and displays any warning.
The completed generation log includes the warning when present.

## 5. Venice image pricing

Source file [modules/venice_pricing.py](../modules/venice_pricing.py).

These pure helpers normalize price metadata used by image-generation applications. They make no HTTP requests.

| Signature | Behavior |
| --- | --- |
| `model_pricing(model)` | Returns the nested `model_spec.pricing` or top-level `pricing` object, or `None` for an unsuitable input. |
| `usd_amount(value)` | Converts numeric values, dollar strings or nested price dictionaries to a USD float. Returns `None` if no amount can be parsed. |
| `image_unit_price(pricing, payload)` | Returns `(amount, label)`. Evaluates per-resolution quality prices first, then resolution-only prices, then flat generation pricing. Defaults to high quality when absent. The amount may be `None` and the label then explains the missing price. |

`image_unit_price()` computes a unit image-generation price. For single-image edit-model prices use `EditModel.base_price()`. Additional fees and variants can affect total request cost.

### Example — estimate a generation

```python
# Offline example
from modules.venice_pricing import image_unit_price, model_pricing

model = {
    "model_spec": {
        "pricing": {
            "resolutions": {"1K": {"usd": 0.03}, "2K": {"usd": 0.07}}
        }
    }
}
payload = {"resolution": "2K"}
price, basis = image_unit_price(model_pricing(model), payload)
if price is not None:
    print(f"Four images: ${price * 4:.2f} ({basis})")
```

## 6. Text-to-speech

Source file [modules/tts.py](../modules/tts.py).

The TTS module provides text-to-MP3 conversion and re-exports the shared Venice API-key lookup from `venice_credentials`. It uses Requests and Python's filesystem utilities and FFmpeg for WAV conversion. It is shared by the Story Writer and standalone Text-to-Speech application.

### Configuration

- `API_BASE_URL` is the Venice v1 endpoint.
- `DEFAULT_MODEL` is `tts-kokoro`. `ELEVENLABS_TURBO_MODEL` is `tts-elevenlabs-turbo-v2-5`.
- `TTS_MODELS`, `TTS_MODEL_LABELS`, `VALID_VOICES`, `ELEVENLABS_TURBO_VOICES`, `VOICES_BY_MODEL` and `DEFAULT_VOICE_BY_MODEL` provide the built-in choices and voices used by Story Writer and the standalone app before discovery.
- `VENICE_VOICE_ALIASES` maps familiar Kokoro voice labels to Venice voice identifiers.
- `DEFAULT_CHUNK_SIZE` is 1,800 characters unless overridden by `VENICE_TTS_CHUNK_SIZE`.
- `DEFAULT_TIMEOUT_SECONDS` is 180 seconds unless overridden by `VENICE_TTS_TIMEOUT`.
- `DEFAULT_DELAY_SECONDS` is one second between chunks.
- `TextToSpeechError` is the runtime exception used for invalid voice choices, missing credentials, empty or missing text and API failures.

### Functions

| Signature | Behavior |
| --- | --- |
| `env_int(name, default)` | Reads a positive integer environment setting, or uses the supplied default. |
| `parse_speech_models(payload)` | Reads the decoded `GET /models?type=tts` response. Returns a dictionary keyed by model ID for online models with voices and MP3 or WAV output. Raises `TextToSpeechError` for an unusable catalog. |
| `get_venice_api_key(api_key=None, *, unlock=True)` | Re-export of `venice_credentials.get_venice_api_key()`. Resolves the selected source, prompting for keyring unlock if permitted. Returns `None` for missing environment credentials and raises `CredentialError` if keyring access fails. |
| `env_file_candidates()` | Returns paths for `.env` and `venice.env` in the current directory and repository root. |
| `read_env_file_value(env_file, key)` | Reads a shell-style key assignment, including an optional leading `export` and quotes. Expects a `Path` and returns the string value or `None`. |
| `chunk_text(text, chunk_size=DEFAULT_CHUNK_SIZE)` | Returns a list of text chunks, preferring available paragraph, sentence or word breaks near the character limit. |
| `synthesize_text_to_mp3(text, output_path, voice_id="default", *, api_key=None, model=DEFAULT_MODEL, response_format="mp3", api_base_url=API_BASE_URL, timeout=DEFAULT_TIMEOUT_SECONDS, budget=None)` | Sends one chunk to `POST /audio/speech` and saves an MP3. Returns the output `Path`. |
| `text_file_to_mp3(text_file_path, output_path=None, voice_id="default", *, api_key=None, model=DEFAULT_MODEL, response_format="mp3", chunk_size=DEFAULT_CHUNK_SIZE, delay_seconds=DEFAULT_DELAY_SECONDS, timeout=DEFAULT_TIMEOUT_SECONDS, progress_callback=None, budget=None)` | Reads UTF-8 text, converts and joins chunks in order, and returns the resulting `Path`. Defaults to the source filename with an MP3 extension. |
| `text_to_mp3(text, output_path, voice_id="default", *, api_key=None, model=DEFAULT_MODEL, response_format="mp3", chunk_size=DEFAULT_CHUNK_SIZE, delay_seconds=DEFAULT_DELAY_SECONDS, timeout=DEFAULT_TIMEOUT_SECONDS, progress_callback=None, source_description="text", budget=None)` | Converts in-memory text using the same chunked workflow and returns the output `Path`. |
| `model_label(model)` | Returns the display label for a known model, or the supplied model ID. |
| `voices_for_model(model)` | Returns the tuple of known voice choices for that model. |
| `default_voice_for_model(model)` | Returns the preferred default voice or `"default"`. |
| `normalize_voice(voice_id, model=DEFAULT_MODEL)` | Resolves Kokoro aliases, canonical IDs and `vv` identifiers. Preserves case for other models. Raises `TextToSpeechError` for an unsupported Kokoro voice. |

Each `SpeechModel` contains a display `label`, a tuple of case-sensitive `voices`, a `response_format` and an `uncensored` status. The status is `True` for an explicit uncensored flag or trait, `False` for an explicit false flag and `None` when the catalog is silent. Privacy metadata describes data handling.

`SpeechModel(label, voices, response_format="mp3", uncensored=None, supports_custom_voice_id=False, voice_cloning=False)` stores the model's voice capabilities. `accepts_voice(voice)` checks the supplied ID against the catalog, custom voice support or a `vv_` handle for a cloning model. The TTS window also resolves saved Kokoro aliases.

Pass the model ID, a matching voice and the model’s `response_format` to a conversion function. The default is `"mp3"`. With `"wav"`, FFmpeg converts each response to MP3 locally before joining chunks.

The optional progress callback receives `(current_chunk, total_chunks, message)`, with 1-based chunk numbers. The functions run synchronously and log request status and timing through Python logging. They assemble an output MP3 incrementally and delete temporary chunk files. An interrupted conversion can leave a partial destination. Choose a fresh temporary destination when the completed file must replace an existing recording only after success.

### Example — inspect chunking and voices

```python
# Offline example
from modules.tts import chunk_text, voices_for_model, DEFAULT_MODEL

chunks = chunk_text("This is a short narration. It has two sentences.", 25)
print(chunks)
print(voices_for_model(DEFAULT_MODEL))
```

### Example — generate MP3 narration

Both calls make billable TTS requests. Use the form appropriate to your source.

```python
from modules.tts import text_to_mp3, text_file_to_mp3

def progress(current, total, message):
    print(f"[{current}/{total}] {message}")

text_to_mp3(
    "Welcome to the garden.",
    "render/narration.mp3",
    voice_id="nova",
    progress_callback=progress,
)

text_file_to_mp3(
    "article.txt",
    "render/article.mp3",
    model="tts-elevenlabs-turbo-v2-5",
    voice_id="Rachel",
    progress_callback=progress,
)
```

### Narration projects

[modules/tts_project.py](../modules/tts_project.py) manages the standalone app's queue without making service calls. The manifest is a version 1 JSON object with `project_type` set to `venice-tts`. It stores `output_dir` and an ordered `files` list. Each entry records `source`, the MP3 filename in `output`, `model`, `voice`, `response_format`, `review_html`, `status` and `error`. Paths beneath the project folder are relative to the manifest. External paths are absolute.

| API | Behavior |
| --- | --- |
| `scan_directory(directory)` | Return supported files in sorted path order, including subfolders. Skip symbolic links. |
| `TtsProject(output_dir=None, jobs=[], directories=[], source_root=None, preview_style=ReportStyle())` | Hold a destination directory, ordered `SpeechJob` entries, recursive scan roots and preview choices. Each instance gets independent lists. |
| `TtsProject.create(parent, name, *, copy_sources=False)` | Create the named directory, `audio/` and `project.venice-tts-project.json`. Return the project and manifest path. |
| `project.add_files(files, *, model, voice, response_format, review_html)` | Add distinct supported files with the given settings and reserve unique MP3 names. Return the number added. |
| `project.add_directory(directory, *, model, voice, response_format, review_html)` | Scan the selected folder once, append its documents recursively with the supplied settings and record the root. Return the number added. |
| `project.save(filename, *, new=False)` | Atomically write the project JSON. |
| `TtsProject.load(filename)` | Validate the JSON and return a project. Retain missing sources. Restore interrupted jobs and completed jobs with missing output as queued. |
| `SpeechJob(source, output, model, voice, response_format, review_html, status="queued", error="", origin=None)` | Store the source and output as `Path` objects with per-file settings and state. |

The optional `preview_style` object stores `font_family`, `font_size` and
`background` for the **Preview** tab. Older manifests use `ReportStyle()`.
`TextToSpeechWindow.update_preview()` clears the previous source on selection
changes and reads the current `SpeechJob.source` when **Preview** is active.
`SourcePreview.show_source(path, style)` renders a read-only Qt document.
Markdown uses the same fenced code and table extensions as narration. HTML
uses `read_html()` and text files use UTF-8. Local images can load from the
source directory and its subfolders. `preview_style_changed()` updates the
project and redraws the document without starting a speech worker.

`TextToSpeechWindow.convert_text()` validates the independent **Text** form and starts a worker with `DIRECT_TEXT` as its index. The standalone job uses the selected model's response format and keeps the queue and project budget separate. `restore_text_models()` retains supported choices when the shared catalog refreshes.

`TextToSpeechWindow.start_conversion(*, regenerate=False, clear_output=False)` processes queued and failed jobs from `project.jobs` without scanning folders. With `regenerate=True`, the window asks for confirmation and also queues completed jobs with their existing settings. With `clear_output=True`, it confirms regeneration and deletion together, saves the pending queue for an open project and deletes the assigned MP3s before starting the worker. A deletion error stops the run with the jobs queued.

`TextToSpeechWindow.stop_queue()` signals the active worker and prevents the next job from starting. `conversion_cancelled(queue_index)` restores the interrupted queue job to `queued` or reports cancellation on **Text**. The next run starts that document from its first chunk.

`TextToSpeechWindow.clear_thread()` runs when the conversion thread signals completion. It waits for Qt to finish deleting the worker before releasing the Python references. A standalone run returns to idle. A batch continues with the next queued document unless stopped.

`TextToSpeechWindow.remove_selected()` removes all selected rows from the idle queue, keeps the source files and recordings, and saves an open project once. The next selection is the first surviving row at or after the first removed position, or the last row if the selection reached the end. `queue_menu(point)` targets only the row at the viewport position. `delete_source(row)` confirms the queued source path and moves it to the trash while retaining the job and its MP3.

`open_player(path)` loads a local MP3 in **Player** and starts playback. The window calls it after a successful standalone conversion, at the end of a batch with a successful output, or from **Play in app**. `open_external_player(path)` uses the desktop's default application. `update_player_time()` synchronizes the seek slider in milliseconds with the player while blocking feedback signals.

`TextToSpeechWindow.apply_to_queue(*, use_one_voice)` applies the displayed model to every job. With `use_one_voice=True`, all jobs use the displayed voice. With `False`, each job keeps its supported voice or falls back to the displayed one. The window updates the response format, clears errors and sets the status to `queued` for changed jobs. It saves the open project once per bulk edit.

The window saves queue changes automatically for open projects. `TtsWorker(queue_index, job, *, stop_requested=None, budget=None, text=None)` stages each conversion in a temporary folder under the output directory and publishes the MP3 after success. With `text` supplied, the worker calls `text_to_mp3()` and writes the UTF-8 source and MP3 exclusively. If publishing the MP3 fails, the worker removes the new source file. The optional `threading.Event` signals cancellation. The worker checks it before speech requests and publication, discards staged audio on cancellation and emits `cancelled(queue_index)`. A blocking request or external editor must return before the worker can stop. A keyring failure raises `CredentialError` during conversion. The worker reports the failure for that job and the queue retains it for retry. Loading a project never starts the worker.

## 7. HTML text extraction

Source file [modules/html_text_extractor.py](../modules/html_text_extractor.py).

This module extracts readable text from HTML using Beautiful Soup. It is useful before passing HTML files into the TTS pipeline.

| Signature | Behavior |
| --- | --- |
| `format_text(text, width=80, indent="    ")` | Joins lines within paragraphs and preserves blank-line paragraph breaks. The width and indent arguments are reserved for compatibility. |
| `extract_text_from_html(html, source=None, *, body_only=False)` | Parses HTML text or a readable stream, preserving paragraph boundaries. Uses the optional source label in warnings. Returns a string. |
| `read_html(filename)` | Decode an HTML file as UTF-8, warning and falling back to Windows-1252 on a decoding error. Return the original markup as a string. |
| `extract_text(filename, *, body_only=False)` | Reads a file as UTF-8 with a Windows-1252 fallback and a warning when necessary. Returns extracted text. |
| `dump_text(filename)` | Prints the result of `extract_text()` to standard output. |

Both extractors normalize paragraphs. With `body_only=True`, they use the body
when present, skip metadata, scripts, styles and templates, and add breaks
between headings, list entries, table rows and other blocks.

### Example — extract paragraphs

```python
# Offline example
from modules.html_text_extractor import extract_text_from_html

html = "<h1>Garden notes</h1><p>Early light.</p><p>Clouds gather.</p>"
text = extract_text_from_html(html)
print(text)
```

For a file-based narration workflow, call `extract_text("article.html")`, then pass the resulting string to `text_to_mp3()` documented in section 6.

## 8. Music-video and subtitle processing

Source file [modules/music_video.py](../modules/music_video.py).

The module provides shared project paths, cancellable subprocess execution, vocal isolation, speech-to-text transcription, lyric alignment and FFmpeg rendering. It supports the video project and slideshow workflows, and is also used by Suno to maintain project resources.

### ProjectPaths

`ProjectPaths(root)` is a frozen dataclass whose `root` must be a `Path` object. It defines the canonical project resource layout.

```text
project/
├── audio/
├── images/
├── characters/
│   ├── characters.json    # created on first character save
│   └── images/
├── metadata/
├── video/
│   ├── scenes/
│   └── output/
└── tmp/
```

| Property or method | Result |
| --- | --- |
| `root` | Root directory. |
| `audio` | Audio files, soundtracks and retained vocal stems. |
| `images` | Images owned by the project. |
| `characters` | Project-local character library directory. |
| `character_images` | Project-local character reference-image directory. |
| `character_library` | Path to the project-local `characters.json`. |
| `scenes` | Intermediate independent video scenes and caches. |
| `output` | Final rendered video files. |
| `temporary` | Temporary working files. |
| `metadata` | Project sidecar files such as lyrics and SRT. |
| `resource_directories` | Tuple of persistent resource directories, including the character directory and its image subdirectory. |
| `create()` | Creates the resource and temporary directories and returns itself. |
| `clean_temporary()` | Attempts to remove an empty temporary parent only. Renders and vocal preparation allocate and clean up separate working directories. |

### Subtitle and transcription data

Both data classes are frozen, and timestamps are seconds measured from their respective audio or video origin.

| Constructor | Fields and use |
| --- | --- |
| `SubtitleCue(start, end, text)` | Start, end and text of an SRT subtitle cue. |
| `TimedWord(start, end, text)` | Start, end and recognized token returned by transcription. |
| `OperationCancelled()` | Runtime exception raised by cancellable operations. |

`TITLE_CAPTION_POSITIONS` defines positions using ASS numeric-keypad alignment values (1, 2, 3, 5, 7, 8, 9). `DEFAULT_TITLE_ALIGNMENT` is 2, bottom center.

### Paths and cancellable processes

| Signature | Behavior |
| --- | --- |
| `title_caption_alignment(value)` | Returns a supported alignment integer or the default. |
| `stored_project_path(value, project_root)` | Converts project-owned resources to root-relative POSIX paths. External resources remain absolute. Returns an empty string for empty input. |
| `resolve_project_path(value, project_root, project_file, version=2)` | Converts a stored path to an absolute path string. Version 2 or later uses the project root, while older documents use the directory containing the project file. |
| `copy_project_asset(source, destination_directory, preferred_name="")` | Copies the source into the destination folder, creates the folder if needed and returns a `Path`. It reuses an identical copy or allocates a numbered suffix for a conflicting filename. Use the returned path when storing a reference. |
| `run_cancellable(command, cancel_event=None, cwd=None, on_process=None)` | Executes an argument sequence as a subprocess with no standard input. Terminates or kills on cancellation. Captures stderr for failures, raises `RuntimeError` on nonzero exit and returns an empty string on success. The optional callback receives the running process and later `None`. |

### Audio analysis and subtitles

| Signature | Behavior |
| --- | --- |
| `extract_vocals(audio_path, output_directory, cancel_event=None, on_process=None)` | Runs Demucs using the htdemucs two-stem model and retains a `*-vocals.wav` file. Returns the retained `Path`. |
| `transcribe_words(vocal_path, model_name="small", cancel_event=None)` | Uses faster-whisper with word timestamps and repeats transcription in sustained vocal gaps when needed. Returns a list of `TimedWord` values. |
| `lyric_lines(text)` | Returns the list of nonempty, stripped lyric lines. |
| `align_lyrics_to_words(lyrics, words)` | Aligns supplied lyric lines to ordered transcription tokens, retaining the authoritative text and assigning timed cues. Raises `ValueError` when sufficient lyrics and timed words are unavailable. |
| `cues_from_words(words, words_per_cue=6)` | Groups recognized words into draft subtitle cues when authored lyrics are absent. Returns a list of `SubtitleCue`. |
| `validate_cues(cues, media_duration=None)` | Checks nonempty text, ordered positive durations, lack of overlaps and optional media bounds. Returns `True` or raises `ValueError`. |
| `normalize_caption_text(text)` | Converts typed newline escapes and carriage returns into real subtitle line breaks, stripping blank lines. |
| `format_srt(cues)` | Normalizes, validates and serializes cues into numbered SRT text with millisecond timestamps. |
| `offset_cues(cues, seconds)` | Returns new cues shifted by the supplied number of seconds. Useful when inserting a title before the soundtrack. |
| `parse_srt(text)` | Parses SRT text into `SubtitleCue` objects and validates the resulting timeline. |

Use the original soundtrack timeline for editable lyrics and SRT. Offset the cues once when building a separate final video timeline that starts with a title card.

### FFmpeg rendering

These functions require FFmpeg. Subtitle rendering requires support for libass.

| Signature | Behavior |
| --- | --- |
| `ffmpeg_filter_path(path)` | Resolves and escapes paths for FFmpeg filter expressions. |
| `subtitle_filter(srt_path, font_name, font_size, alignment=DEFAULT_TITLE_ALIGNMENT)` | Builds a libass subtitle filter string with sanitized font, size (clamped to 8–144), style and alignment. |
| `burn_subtitles(input_video, srt_path, output_video, font_name, font_size, cancel_event=None, *, alignment=DEFAULT_TITLE_ALIGNMENT)` | Encodes an H.264 video with burned-in subtitles while copying existing audio. Returns the output `Path`. |
| `title_frame_filter(frame_size)` | Returns a scale-and-pad FFmpeg filter for the requested width and height, preserving the source aspect ratio and normalizing sample aspect ratio. |
| `make_title_clip(image_path, output_path, duration, cancel_event=None)` | Produces a silent 1920×1080 H.264 still-title clip for a duration from 5 to 10 seconds. Returns the output `Path`. |
| `prepend_title_card(input_video, image_path, output_path, duration, cancel_event=None, *, preserve_audio=False, frame_size=(1920, 1080), generated_video=False)` | Normalizes and concatenates a still or generated video title with the main video. Retained original audio is delayed by the title duration. Still titles require 5–10 seconds. Returns the output `Path`. |
| `normalize_video_1080p(input_video, output_path, cancel_event=None, *, preserve_audio=False)` | Scales and pads to 1920×1080, encodes H.264 and optionally copies audio. Returns the output `Path`. |

### Internal processing routines

| Implementation routine | Responsibility |
| --- | --- |
| `_cancelled(cancel_event)`, `_check_transcription_cancelled(cancel_event)` | Check the cancellation event, including during speech-to-text. |
| `_transcribed_words(segments, cancel_event)` | Yield valid timestamped transcription tokens. |
| `_missed_vocal_windows(samples, sample_rate, words)` | Identify audible gaps between recognized words. |
| `_merge_recovered_words(words, recovered, windows)` | Insert recovered words inside the selected gap windows while retaining initial timestamps. |
| `_alignment_token(text)`, `_align_tokens(lyrics, transcript)` | Normalize tokens and find a minimum-cost alignment across lyric and transcription sequences. |
| `_resolve_generated_cue_overlaps(cues)` | Adjust generated cue boundaries to keep durations positive and avoid overlaps. |
| `_srt_timestamp(seconds)` | Convert seconds to a formatted SRT timestamp. |

### Example — build subtitles without a transcription service

```python
# Offline example
from modules.music_video import (
    TimedWord, align_lyrics_to_words, format_srt, offset_cues, parse_srt,
)

words = [
    TimedWord(0.5, 0.9, "Morning"),
    TimedWord(1.0, 1.4, "light"),
    TimedWord(2.0, 2.4, "Carry"),
    TimedWord(2.5, 2.9, "me"),
]
lyrics = "Morning light\nCarry me"
song_cues = align_lyrics_to_words(lyrics, words)
song_srt = format_srt(song_cues)
assert parse_srt(song_srt) == song_cues
final_srt = format_srt(offset_cues(song_cues, 5))
print(final_srt)
```

### Example — extract vocals and burn subtitles locally

Requires an existing soundtrack, video and matching lyrics, plus Demucs, faster-whisper and FFmpeg. The example assumes the video begins at the same point as the song.

```python
from pathlib import Path
from threading import Event

from modules.music_video import (
    ProjectPaths, extract_vocals, transcribe_words, align_lyrics_to_words,
    format_srt, burn_subtitles,
)

paths = ProjectPaths(Path("music-demo")).create()
cancel = Event()

vocals = extract_vocals("song.wav", paths.audio, cancel)
words = transcribe_words(vocals, cancel_event=cancel)
lyrics = Path("lyrics.txt").read_text(encoding="utf-8")
cues = align_lyrics_to_words(lyrics, words)

srt = paths.metadata / "song.srt"
srt.write_text(format_srt(cues), encoding="utf-8")
video = burn_subtitles(
    "assembled.mp4", srt, paths.output / "captioned.mp4",
    "DejaVu Sans", 22, cancel,
)
print(video)
```

## 9. Video project management

### Video Generator documents

The video catalog uses `model_spec.uncensored` when it is a boolean. When the flag is absent, `is_uncensored_model(model)` checks for the exact `uncensored` trait. The **Uncensored models only** checkbox filters the current catalog in memory. The project stores the chosen model ID and settings. The video queue accepts model-specific parameters and has no `safe_mode` field.

The **preferred** label comes from the local model list. In particular,
the fallback `seedance-2-0-enhanced-reference-to-video` has `uncensored=False`.
In automatic mode the worker submits a separate prompt for each clip. With a starting image,
it calls `extract_final_frame(..., exact=True)` for each continuation. Without
one, the worker reuses the reference images and omits `image_url`.
Failed queue and retrieval requests report the segment number and stage.
`poll_video_job()` stops on a terminal response with `credits_refunded`,
`retryable: false` or `provider_content_policy`, even for a transient HTTP status.

The [Video Generator](../venice-ai-video.py) uses version 1 `*.venice-render.json` documents. Its `RenderProject(name, mode, model, output_directory, ...)` dataclass holds a `VideoModelOption` snapshot, `model_settings`, `starting_image`, ordered `reference_images`, `character_names`, the current `prompt` and `retain_intermediate_files`. The mode is `image-to-video` or `text-to-video`. The JSON stores local paths or MediaMan references.

New projects use `new_project_file(name, PROJECT_SUFFIX)`. On save, the generator
copies external local images into `images/` beside the active manifest. The
shared Projects setting controls new project locations and the open dialog.
Project-owned inputs, outputs and retained scene paths are relative to the
manifest. Loading resolves them against its directory and accepts older
absolute paths. MediaMan references remain URLs.

The optional [MediaMan client](../modules/mediaman.py) runs `mediaman browser --pick`, `download` and `upload` through Qt's `QProcess`. The CLI handles GNOME Keyring, private HTTPS certificates and previews. The transfer dialog reads progress from stderr and the receipt from stdout. The [setup instructions](../README.md#use-mediaman) cover the executable and environment.

Remote input and completed output fields use `mediaman:https://media.example/v1/resources/ID#frame.png`. A destination uses `mediaman:https://media.example/library/scenes#scene.mp4`. Path components and filenames are URL encoded. A pending upload stores its local MP4 path in `output` and destination in `pending_upload`. Success replaces the path with the returned resource reference and removes `pending_upload`.

| API | Behavior |
| --- | --- |
| `RenderProject.load(path)` | Reads a `Path` and returns a validated project. Invalid data raises `ValueError`. |
| `project.validate_name()` | Raises `ValueError` for an empty name, path separators, a null character or a dot directory name. |
| `project.validate_media()` | Checks MediaMan references and pending destinations on save and load. |
| `mediaman.remote(value)` | Tests for a MediaMan reference prefix. |
| `mediaman.parse(value, *, output=False, suffix=".mp4")` | Returns `(server, resource_id, filename)` or, for an output destination, `(server, container_and_folder, filename)`. Set `suffix=".png"` for a character destination. |
| `mediaman.pick(parent, *, limit=1, filename="", current="", server="")` | Returns a list of selected references, empty on cancel. A suggested filename opens the destination picker. An existing reference takes precedence over the suggested server. |
| `mediaman.download(parent, value, directory)` | Returns the staged path as a string. |
| `mediaman.upload(parent, destination, source, *, suffix=".mp4")` | Returns the assigned resource reference after upload. |
| `mediaman.view_destination(destination, view)` | Appends the lower-case view name to a PNG base name for a character upload. |
| `VideoWindow.stage_images(source, references, settings)` | Resolves remote inputs into a temporary workspace and updates the worker's end-image setting. `clear_images()` releases it. |
| `VideoWindow.local_directory()` | Returns the project parent for remote output, or the selected local directory. |
| `VideoWindow.publish_remote(render)` and `retry_upload()` | Save upload receipts and retry completed renders without contacting Venice. |
| `project.manual_clip_paths(durations, reference_files, directory=None)` | Computes local scene paths using the stable media IDs for remote inputs. Pass the project parent for remote output. |
| `project.save(path, *, new=False)` | Writes UTF-8 JSON using `QSaveFile` for updates and exclusive creation for `new=True`. The window holds a `QLockFile` while a project is open. |
| `project.next_output(directory=None)` | Returns the next `(index, Path)` after the highest recorded index, skipping occupied filenames. The directory defaults to `output_directory`. |
| `VideoWindow.character_library()` | Returns shared characters and, for an open project, local entries under the JSON file’s parent. |
| `VideoWindow.character_inputs(option, reference_count)` | Resolves the selected keys and returns continuity text and ordered image paths or deferred MediaMan characters. Missing characters raise `ValueError`. On models supporting flat references, the first character image uses index `reference_count + 1`. |
| `VideoWindow.planned_durations()` | Returns a list of seconds. Fixed length repeats `clip_seconds` exactly `multiplier` times. A zero `clip_seconds` selects automatic planning for `automatic_seconds`. |
| `model_aspect_ratios(model, *, reference_video=False)` | Returns the model's catalog choices or fallback ratios for Seedance reference models. With a Seedance reference video, includes `adaptive` and `auto` for source matching. |
| `default_model_settings(model, mode)` | Returns the initial resolution and aspect ratio. Prefers 16:9 when supported, with automatic source framing for compatible image models. Models without selectable ratios use `None`. |
| `VideoWindow.current_model_settings()` | Combines defaults and saved choices for the active mode and model. Replaces missing or unsupported ratios with the current default. |
| `VideoWindow.update_aspect_ratio()` | Synchronizes the main selector with the selected model and its saved settings. |
| `VideoWindow.aspect_ratio_changed()` | Stores the selected ratio in the active model's settings for project saves and rendering. |

The main **Aspect ratio** selector and **Model Settings…** edit the same
| `VideoModelOption.allows_reference_start` | Enables the combined input controls for flat reference models except Grok. The provider determines whether it accepts both inputs. |
| `reference_image_limit(model)` | Use a positive integer `max_reference_images` or `maxReferenceImages` from reference-model constraints when supplied. Otherwise use the model-family limit. |
| `VeniceVideoWorker.compose_segment_prompt(segment, *, model_id, has_source, reference_count, character_prompt="")` | Format the automatic segment prompt and reference tags without reading files or submitting a request. |
| `VideoWindow.can_continue_from_previous()` | Checks for manual image-to-video mode, a model offering combined inputs and an empty starting image. |
| `VideoWindow.update_continuation_control()` | Updates visibility and availability of **Use previous frame**. |
| `RenderProject.uses_continuation` | Checks for image-to-video mode with a starting image or an enabled `continue_from_previous` flag. |
| `RenderProject.manual_clip_paths(durations, reference_files)` | Returns clip paths under the project's scene folder. Each filename reflects the prompt, model, settings, source media and duration. With frame continuity, later clips also depend on the preceding scene. |
| `VideoWindow.load_scene_plan()` | Reads a matching segment JSON file, reconstructs prompts with the current inputs and offers to reuse adjacent completed clips. This action makes no API calls. |
| `VideoWindow.assemble_video()` | Assembles the current manual clips locally and publishes the next numbered render. |
value. `VeniceVideoWorker.clip_payload()` sends the selected ratio to both
the quote and queue endpoints. Seedance reference-to-video edits using
`auto` or `adaptive` need reference video URLs and their combined duration for
the quote. Older projects with a null ratio use the current model default.

The **Project name** field sets `name` and the output pattern `<name>-<index>.mp4`. A rename preserves the recorded indexes. The project’s `character_names` holds selection keys and defaults to an empty list for older projects. The optional `character_prompt` argument to `VeniceVideoWorker` supplies continuity text for automated segmentation and each automatic clip. The generator saves the form before starting the worker. The worker stages clips in a unique directory and records the individual queue prompts in `segment_prompts`. On success the window publishes the final MP4 and appends a record to `renders` with `index`, `output`, `prompt`, `mode`, `model` (ID), `segment_durations` and `segment_prompts`. A selected cast adds `character_names`. Retained automatic intermediate files add a `parts_directory` path.

Version 1 projects also accept `manual_scenes`, `scene_prompts`, the zero-based
`scene_index`, `scene_cache_id` and `continue_from_previous` (default `False`). Older projects default to automatic
segmentation. `VeniceVideoWorker` accepts an optional
`manual_plan=ManualScenePlan(prompts, clips, scene_index, continue_from_previous=False)`. With a scene index,
it quotes and renders that scene using the supplied prompt directly. With
`scene_index=None`, it assembles the listed clip paths locally. Manual render
history includes `scene_files` alongside the prompts.

With an explicit starting image or `continue_from_previous=True`, the worker
extracts the preceding clip's final frame for every manual scene after the
first. It sends that frame as `image_url` alongside the ordered reference images.
With an empty starting image, toggling the flag preserves the first clip's
cache key and changes the keys for dependent scenes.

### Video Project Builder helpers

Source file [modules/video_project.py](../modules/video_project.py).

This module manages global and project-local character descriptions and reference images, scene data, video probing, project creation and organization, cache paths, prompts and final audio muxing.

### Data classes

`Character(name, description="", image_path="", generation_prompt="", side_image_path="", back_image_path="", scope="global", media_destination="", single_image=False)` is a mutable dataclass representing a reusable identity. With `single_image=True`, only `image_path` is active. Side and back paths are retained for the three-view layout. `Character.from_dict(value)` restores saved fields and defaults older records to the three-view layout. The library JSON omits `scope` and omits `single_image` when false. The optional `media_destination` specifies a MediaMan folder and PNG filename.

- `selection_key` is the legacy plain character name for global characters and `project:<name>` for project-local characters. The project builders store these keys in the existing `character_names` list.
- `display_name` returns the plain name for global characters, or the name with a `(Project)` suffix for project-local characters.
- `reference_views` returns active `(view, source)` pairs in front, side, back order. A source is a local `Path` or a MediaMan reference string. A single image uses the `front` key.
- `reference_sheet_instruction` returns a prompt instruction identifying the views of a single character when multiple views are configured, or an empty string for zero or one view.
- `reference_source()` returns the character for deferred MediaMan loading or the result of `reference_image()` for local views.
- `reference_identity()` returns ordered view identities using remote server and ID pairs or local image hashes.
- `staged_reference_views(directory=None, *, parent=None)` returns ordered `(view, path)` pairs with local files for each available angle. Supply a workspace for MediaMan downloads. Missing images raise `FileNotFoundError`.
- `reference_image(directory=None, *, parent=None)` returns `None` for a description-only character, a single image path, or a combined JPEG. Local sheets are cached under `.reference-sheets/` beside the images. For any remote view, supply a temporary directory for the downloads and sheet. A Qt parent displays transfer progress. Background workers omit the parent. Missing local images raise `FileNotFoundError`.
- `CHARACTER_IMAGE_FIELDS` lists the three persisted reference-path attributes.

`Scene(number, duration_seconds, prompt="", character_names=[], renderer=None, use_previous_frame=False)` represents a numbered clip and its selected characters. `Scene.from_dict(value)` validates the optional renderer and frame setting. Missing or null `renderer` inherits the project defaults. Set `use_previous_frame` to true for a compatible reference continuation after scene 1. The builder omits the field when false.

An explicit override records the model ID, kind and chosen framing in the scene's JSON.

```json
{
  "number": 2,
  "duration_seconds": 10,
  "prompt": "Continue toward the lighthouse.",
  "character_names": [],
  "renderer": {
    "model_id": "example-image-to-video",
    "kind": "image",
    "resolution": "720p",
    "aspect_ratio": "16:9"
  }
}
```

Important constants are `APP_DATA_DIR` (under the user's local application data directory), `CHARACTERS_PATH` (the persistent library JSON), `TAIL_DURATIONS` (default supported scene lengths of 10, 15 and 30 seconds), and `SCENE_DURATION_TOLERANCE_SECONDS` (one second).

### Character library

The [Character system programmer’s guide](character-system-programmers-guide.md)
walks through library selection, project paths, copying and a runnable example
with two characters of the same name.

| Signature | Behavior |
| --- | --- |
| `load_characters(path=CHARACTERS_PATH)` | Resolves local images to absolute paths, imports available legacy references when needed and preserves MediaMan IDs. Returns a list of `Character` values, or an empty list for a missing library. |
| `save_characters(characters, path=CHARACTERS_PATH, *, expected_contents=None)` | Imports external local image files, persists relative paths or MediaMan references using a locked atomic JSON update, and returns resolved character records. The optional prior-content check avoids overwriting a concurrent library update during migration. |
| `update_character(original, updated, path=CHARACTERS_PATH)` | Creates (`original=None`), replaces or deletes (`updated=None`) one character under a write lock. Checks that the existing record still matches `original`, rejects duplicate names in that library, and returns the saved character or `None` after deletion. |
| `load_project_characters(paths, global_characters=None)` | Combines the global library (or a supplied list) with characters from `paths.character_library`, marking the latter as project-local. Returns a combined list with distinct selection keys. |
| `project_root_for_asset(path)` | Returns the nearest ancestor with a recognized project document or `None` for a standalone asset. |
| `project_document_root(project_file, data)` | Resolves a video project's recorded media root, including legacy relative or absolute paths. |

The global character library lives in `~/.local/share/venice-ai-video/characters.json`. A project-local library lives in `<project>/characters/characters.json`. Each library has its own adjacent `images/` folder for copied references. Library loading can modify the stored JSON if legacy references need migration. Use a dedicated temporary library path for tests and sample projects.

### Standalone character generation and editor

Source files [modules/character_editor.py](../modules/character_editor.py) and
[modules/character_editor_gui.py](../modules/character_editor_gui.py).

| Signature | Behavior |
| --- | --- |
| `VIEWS` | Ordered mapping of `Front`, `Side` and `Back` to the three character image-path fields. |
| `VIEW_DIRECTIONS` | Required angle instructions for turnaround views. |
| `character_project_paths(project_file)` | Validates a supported video, slideshow, Suno or Reference to Image project document and returns its `ProjectPaths`. Video Generator uses the JSON parent. Video Project Builder can have a separately recorded media root. |
| `view_prompt(character, view, *, use_reference=None)` | Combines name, description and generation prompt. In single-image mode, `Front` describes the entire subject without pose or angle instructions. Turnarounds use the requested viewing direction. `use_reference=True` adds reference continuity guidance. |
| `generation_settings(model, aspect_ratio, *, resolution=None, safe_mode=False)` | Validates framing and returns text-image settings. An explicit tier selects resolution sizing. Otherwise the editor uses automatic sizing with the advertised default or first tier. Quality uses the model default or `high`. |
| `estimate_character_costs(text_model, edit_model, aspect_ratio, missing, *, resolution=None)` | Returns `(front, total, remaining)` in USD using the front request's sizing and the default edit price. `missing` is an iterable of distinct view names. Each unavailable estimate is `None`. |
| `character_image_has_detail(image)` | Returns a boolean for a decoded `EditImage`. Checks local color variation in a thumbnail against a blurred copy to detect flat colors and smooth gradients. |
| `generate_character_view(character, view, reference, edit_model, api_key, *, aspect_ratio="9:16", safe_mode=False, budget=None)` | Generates one image from an `EditImage` or image path. Use `Front` for a single image or the requested direction for a turnaround. Returns the generated `EditImage`. |
| `generate_character_views(character, text_model, edit_model, api_key, *, aspect_ratio="9:16", existing=None, on_view=None, front_only=False, resolution=None, safe_mode=False, front_prompt=None, budget=None)` | Returns a mapping of view names to validated `EditImage` objects. The default generates a front from text and uses it for both edits. With `character.single_image` or `front_only=True`, only `Front` is returned and `edit_model` may be `None`. `existing` supplies decoded images to reuse. With an existing front, other views can be generated without a text model or identity text. `on_view(view, image)` runs after each newly completed request. |

`resolution` applies to the front. `safe_mode` is sent explicitly for both
generation and edits. A nonempty `front_prompt` overrides the composed front
prompt. The editor uses this option when **Use front prompt as written** is checked.

Both generation functions raise `ValueError` for a reference or generated
view that lacks visible detail. The check runs before a new view reaches
`on_view` or becomes the source for another request.

`CharacterEditorWindow(project_file=None, global_library=CHARACTERS_PATH)` is a
Qt window holding the current character library, selected original record,
editable draft, temporary image snapshots and background request worker.
`library_path` returns the current library JSON path. `set_theme(theme)` applies
the shared Qt palette (`"light"` or `"dark"`) and stores the selection in
`VeniceAI/CharacterEditor` QSettings. `generated_view(str, object)` relays
completed views to the GUI thread. `closeEvent(event)` resolves unsaved work
and cleans up the temporary images after the request worker finishes.

**Refresh Models** calls `fetch_image_models()` through `RequestWorker` and
updates both selectors together. The editor stores the selected IDs in
QSettings and passes the model objects to the generation functions. It
updates the estimates when the selected models, aspect ratio or draft views
change. **Single image** displays one price and one preview. **Generate Image**
stages only the primary image. **Save image to MediaMan…** uses the chosen
filename directly. **Generate Front** uses the current text and stages only the front.
**Generate Missing Views** treats empty, unreadable local and blank views as missing.
It pauses when an existing MediaMan view is unavailable. **Save Character** uploads
the staged PNGs for a configured destination and retains confirmed IDs in the draft
on failure. See the [character storage workflow](character-system-programmers-guide.md#what-gets-saved).

Each **Full Screen** button opens a window-modal `QDialog` with the `Qt.Window`
type and the full geometry of the editor's screen. On GNOME, this lets the
preview cover the area reserved for the desktop panel. Its `ImagePreview`
uses the selected pane's full-resolution pixmap.
Escape dismisses the dialog without changing the draft or editor window state.

Each view's **Generate from Image…** button selects an image file or an
available character view, loads a decoded snapshot and runs
`generate_character_view()` through the shared `RequestWorker`. The returned
image is staged only for the selected target view. The user can review and save
the character draft after completion.

`CharacterViewEditor(parent, view, path, api_key, model, on_accept)` extends
`ImageEditorWindow` using the selected character view and the inherited image
revision session. Its `save_image()` action returns the chosen `EditImage` to
`on_accept` and closes after successful acceptance. The callback returns a
boolean. The editor uses the same application palette as the parent. The
module's `main(argv=None)` accepts an optional existing project document path
and starts the desktop event loop.

Example of storing a private character definition in an existing project.

```python
from pathlib import Path
from modules.music_video import ProjectPaths
from modules.video_project import Character, update_character, load_project_characters

paths = ProjectPaths(Path("/path/to/project"))
character = update_character(
    None,
    Character("Mara", "Red expedition coat", generation_prompt="Graphic novel style", scope="project"),
    paths.character_library,
)
cast = load_project_characters(paths)
assert character.selection_key == "project:Mara"
```

### Media probing and scene planning

| Signature | Behavior |
| --- | --- |
| `probe_audio_duration(path)` | Returns the positive length of an audio file in seconds using FFprobe. |
| `probe_video_duration(path)` | Returns the positive video duration, checking that the file includes a video stream. |
| `scene_duration_matches(actual_seconds, expected_seconds, tolerance=SCENE_DURATION_TOLERANCE_SECONDS)` | Returns whether the absolute difference falls within the specified tolerance. |
| `trim_overlong_video(path, expected_seconds, cancel_event=None)` | Trims a clip that exceeds the duration tolerance, encodes to a temporary MP4, validates the output and replaces the source only after success. Returns the resulting duration. Short or acceptable clips are returned as-is. |
| `probe_video_dimensions(path)` | Returns the coded `(width, height)` of the first video stream. |
| `plan_scene_durations(audio_seconds, supported_durations=TAIL_DURATIONS)` | Returns a list of scene lengths using the longest permitted duration and rounding the tail up to the shortest supported length that covers it. |
| `supported_scene_durations(option)` | Returns sorted, unique positive whole-second durations from the option object's `durations` sequence, such as `("5s", "10s")`. |
| `scene_clip_path(paths, slug, number, framing=None)` | Returns a scene MP4 `Path`. When framing settings are present, hashes them to a separate cache directory. Without framing, can resolve an existing legacy root-level clip. |
| `stitch_mixed_clips(clips, output, cancel_event=None, *, preserve_audio=False)` | Joins ordered MP4s with FFmpeg on the first clip's canvas. Optional audio is padded to each clip's duration. The source files stay intact. |

### Project creation and organization

| Signature | Behavior |
| --- | --- |
| `project_slug(value)` | Retains the existing ASCII filename prefix where available and uses Unicode letters and digits for names without an ASCII prefix. Project folders preserve the entered name. Raises `ValueError` for an empty result. |
| `new_project_paths(parent, name)` | Resolves a new project beneath an existing parent directory. Rejects an existing Video Project Builder document or unsuitable root. Returns `(ProjectPaths, project_file)` without creating the document. |
| `loose_project_assets(paths)` | Returns a mapping from recognized top-level media or metadata file paths to suggested resource directories. |
| `project_asset_directory(paths, source)` | Classifies a source `Path` and returns its canonical destination directory, or `None` for unrecognized resources and project documents. |
| `misplaced_project_assets(paths, project_file)` | Recursively discovers recognized resources located outside their expected folders. Returns a source-to-destination mapping. Skips hidden files, temporary files, symlinks and nested project-owned directories. |
| `remap_project_assets(data, paths, project_file, moved)` | Returns a deep-copied project dictionary with known resource references updated after relocation. Preserves the document version. |
| `organize_project_document(paths, project_file, data, destinations)` | Validates user-selected relocations, installs destination copies or links without filename collisions, saves updated references and removes the originals after successful publication. Returns `(updated_data, moved_mapping, remaining_originals)`. |
| `create_project_document(paths, project_file, data, *, organize_assets=False)` | Creates the resource layout and installs selected audio, starting image and title image into the project. Can organize recognized loose files. Publishes the initial JSON exclusively, updating the supplied dictionary's owned resource paths. Returns the list of originals that could not be removed after organization. |
| `is_wan_reference_model(model_id)` | Identifies Wan 3.0 standard, Prime, Pro and Prime Pro reference IDs, including dotted aliases. |
| `uses_character_elements(model_id)` | Identifies Kling reference models that use structured character elements. |
| `reference_image_tag(model_id, index, *, elements=False)` | Returns a one-based tag such as `<Image 2>` for Seedance, `@Image2` for other flat references or `@Element2` for structured elements. |
| `character_continuity(characters, model_id, *, first_image_index=None, elements=False)` | Formats selected characters in order. A supplied first index adds tags. Flat references also include sheet instructions for multiple views. Returns an empty string for an empty cast. |
| `build_scene_prompt(overall_style, scene, characters, model_id, *, include_reference_images=True)` | Combines style, selected characters, scene number, duration and instructions. Chooses element or image tags for the model when references are enabled. |
| `save_project(path, payload)` | Writes a JSON payload using an adjacent temporary file and replaces the project document. Creates parent directories. |

The organization APIs accept mappings of source `Path` objects to ordinary media destinations within `ProjectPaths.resource_directories`. The private character library directory and its image folder are excluded from the organizer. Existing destination names are preserved by allocating suffixed filenames. Organization verifies the saved project has not changed before updating it and publishes the new references before removing originals.

The usual project wizard data includes `version`, `project_name`, `output_directory`, `audio_path`, `audio_seconds`, `remove_generated_audio`, `video_model`, `video_model_kind`, `render_settings`, `starting_image_path`, `overall_style`, `scenes` and `music_video`. In particular, `create_project_document()` expects the `audio_path`, `starting_image_path` and nested `music_video.title_image_path` keys even when no media is supplied.

### Audio muxing

| Signature | Behavior |
| --- | --- |
| `mux_project_audio(input_video, output_video, audio_path="", remove_generated_audio=True, audio_delay_seconds=0, cancel_event=None, timeout=1800, *, match_video_duration=False)` | Writes the final MP4. Slideshow rendering sets `match_video_duration=True` to delay the replacement soundtrack in 48 kHz samples and pad it to the last video frame. With a soundtrack, replaces or mixes the generated clip audio with stereo AAC and limits the output to the applicable media length. Delays the soundtrack for the title period when requested. Without a soundtrack, either removes generated audio or retains available audio according to the flag. Returns normally after verifying a nonempty output. |
| `media_has_audio(path)` | Returns whether FFprobe reports an audio stream. |

Both input and output must be distinct files for muxing. The output slot is cleared before FFmpeg runs. Use a staging path when preserving a prior render is important.

### Internal methods and functions

| Implementation routine | Responsibility |
| --- | --- |
| `_character_from_record(record, directory)` | Resolve a saved library-relative reference image for a character. |
| `_is_project_document(candidate)` | Recognize video project JSON by filename or contents. |
| `_create_project_directories(paths, created_dirs, *, new=False)`, `_rollback_project_assets(installed, created_dirs)` | Track created directories and installed assets for recovery if organization fails. |
| `_install_project_asset(source, directory, *, link=False, reuse=False, preferred_name="")` | Allocate a collision-safe destination and install the resource, optionally linking or reusing identical content. |
| `publish_new_file(source, destination)` | Publish a file exclusively by hard link, falling back to `_copy_new_file` when links are unsupported. An occupied destination raises `FileExistsError`. |
| `_asset_version(path)`, `_remove_original_assets(sources, original_versions)` | Track original filesystem identity/version and remove an original only while its recorded version is still current and its destination is present. |

### Timed scene prompts

[modules/scene_planning.py](../modules/scene_planning.py) shares the lyric
overlap and structured completion logic between Video Project Builder and Music
Slideshow. The video document stores `planning_brief` at the top level and
`music_video.srt_offset_seconds` for the subtitle clock. The offset is zero
for song-relative cues and the title duration for automatic alignment with a
title. The planner subtracts this offset only in memory.

| Signature | Behavior |
| --- | --- |
| `timed_windows(items, intervals, cues, characters, *, unit, locked=())` | Associates one-based slide or scene numbers with `(start, end)` display intervals. Includes lyric text on positive overlap, existing directions and selected descriptions. Marks locked items as fixed media. |
| `scene_windows(scenes, characters, srt_text, audio_seconds, *, subtitle_offset=0, locked=())` | Validates the SRT and queue, derives song-relative intervals and records each display length as `duration_seconds`. The final interval ends with the soundtrack. With zero audio seconds, uses the queue length. Explicitly locked windows are fixed context. |
| `plan_video_prompts(windows, api_key, cancel, progress, *, overall_style, brief="", continuous=False, budget=None, replace_existing=True)` | Returns one prompt per eligible scene keyed by number. Replacement omits old directions for the scenes being rewritten. Pass `replace_existing=False` to fill only blank prompts. Use `continuous=True` for image-to-video continuity. Pass the project's `ProjectBudget` to record text usage. |
| `plan_prompts(windows, context, instructions, unit, api_key, cancel, progress, *, budget, replace_existing=False)` | Requests up to 32 prompts per completion and carries the preceding direction into the next batch. Rejects missing, duplicate, unexpected and empty entries. Returns only a complete mapping. |

The editor's `ScenePlanningDialog(parent, scenes, brief, has_srt, subtitle_offset, title_seconds)`
collects the timing and brief for the entire queue, including scenes with cached clips.
`ScenePlanningWorker` runs the request on a background thread. The editor
validates the combined prompts against the current video model's limit before
saving. Planning leaves the original scene lengths and the SRT intact.
On success, the editor stores a new `scene_plan_id` in the project JSON.
`independent_scene_cache_key(model_id, resolution, aspect_ratio, render_settings, plan_id)`
uses that ID for independent clips. Older projects without an ID retain their
existing cache paths until the next successful plan.

### Example — model-aware scene planning and prompts

```python
# Offline example
from modules.video_project import Character, Scene, plan_scene_durations, build_scene_prompt

character = Character("Mara", "Yellow coat, dark curly hair")
durations = plan_scene_durations(38, (5, 10, 15))
assert durations == [15, 15, 10]

scene = Scene(1, durations[0], "Walk through the park.", ["Mara"])
prompt = build_scene_prompt(
    "Soft morning light, documentary cinematography.",
    scene,
    [character],
    "example-text-to-video",
    include_reference_images=False,
)
print(prompt)
```

### Example — create a portable project document

The example creates an empty video project in a temporary directory using a minimum wizard-compatible document and reads it back.

```python
# Offline example
import json
from tempfile import TemporaryDirectory
from modules.video_project import new_project_paths, create_project_document

with TemporaryDirectory() as directory:
    paths, project_file = new_project_paths(directory, "Garden Film")
    data = {
        "version": 2,
        "project_name": "Garden Film",
        "output_directory": str(paths.root),
        "audio_path": "",
        "audio_seconds": 0.0,
        "remove_generated_audio": True,
        "video_model": "example-model",
        "video_model_kind": "text",
        "render_settings": {
            "resolution": "1080p", "aspect_ratio": "16:9",
            "max_scene_seconds": 10,
        },
        "starting_image_path": "",
        "overall_style": "Quiet garden documentary.",
        "scenes": [{"number": 1, "duration_seconds": 10}],
        "music_video": {"lyrics_text": "", "title_image_path": ""},
    }
    create_project_document(paths, project_file, data)
    saved = json.loads(project_file.read_text(encoding="utf-8"))
    assert saved["project_name"] == "Garden Film"
    assert paths.scenes.is_dir()
```

`reference_scene_characters(scenes, characters, option)` in
`venice-ai-video-project.py` returns image-bearing characters by selection key
for the pending scenes. It raises `ValueError` for missing images or a scene
that exceeds the model's reference limit. The editor, quote plan and render
worker check only scenes that need new clips. The worker resolves local and
MediaMan images after validation.

The desktop Video Project Builder also uses the generation worker from the Video Generator script for live video model discovery, queueing, quoting and retrieval. See the [Video Project Builder user manual](venice-ai-video-project-user-manual.md) for its complete scene and renderer workflow.

In `ProjectWindow`, the **Project** tab's `refresh_models_button` triggers
`refresh_models_action`, the same action exposed in **Tools**. It calls
`load_models()` to fetch video and title image choices in the background.
The editor disables both controls during discovery and generation.

`ProjectWindow.scene_renderer(scene)` resolves the project's default or a scene
override to a `SceneRenderer(model_id, kind, resolution, aspect_ratio, cache_framing, option=None, durations=())`.
The live option can be absent during offline preview. `scene_model_changed()`
updates only the selected scene and its supported durations. `uses_image_model()`
checks the opening scene. Mixed prompt planning marks individual windows with
`continues_previous` for shots that use the preceding frame.

`scene_prompts(scenes, characters, style, renderers)` returns prompts keyed by
scene number. The `renderers` mapping uses the same keys.
`SceneRenderer.supports_reference_frame` checks model support for combined
inputs. `chained(scene)` recognizes Image-to-video and opted-in reference
continuations. `ProjectWindow.previous_frame_changed(checked)` updates that
scene and invalidates dependent clips. `reference_limit(option)` returns the
reference limit. `SceneRenderer.frame_reference(scene)` identifies Wan
continuations that use an image slot for the previous frame.
`SceneRenderer.uses_start_frame(scene)` identifies an explicit opening image.

`SceneRenderer.clip_path(paths, slug, scene, prompt, previous, source, characters=())` resolves
the independent MP4 or the image cache key based on the opening data URL or
the preceding clip's identity. It returns `None` when an input is missing.
For reference continuations the cache key also includes the selected views'
identities. `inventory_scene_clips(paths, slug, scenes, renderers, prompts, source=None, *, trim=None, characters=())`
returns reusable paths, missing scenes and invalid files. A missing predecessor
blocks its image continuations. Later independent scenes remain eligible.

`validate_scene_inputs(scenes, characters, renderers, prompts, *, require_prompt=True)`
checks pending clips and returns selected reference characters. The estimator
allows empty prompts. `render_quote_requests(paths, slug, scenes, characters, style, renderers, starting_image, title)`
returns video quote requests, image requests and reusable paths. The optional
`scene_renderers` argument to `ProjectGenerationWorker` supplies the same
mapping for generation. Without it, the worker uses the project model. For
each pending continuation, it extracts the exact final frame of the immediately
preceding clip. A fixed opening frame uses `image_url`. Kling elements use
`frontal_image_url` and optional `reference_image_urls` for the other angles.
Wan 3.0 Reference uses `reference_image_urls` with the preceding frame first.
The prompt tags that frame as `@Image1` and starts character references at
`@Image2`. The frame counts toward the ten-image limit.

`ProjectWindow.build_player_tab()` connects the scene selector to the queue.
`tab_changed(index)` starts `preview_selected_scene()` when **Player** opens and
releases the clip when the user leaves. Independent clips use `scene_clip_path()`
with the current framing and plan key. For Image-to-video,
`scan_existing_scene_clips()` can identify the cached sequence from the saved
model ID and framing before a catalog refresh. The player uses the validated
path in `ready_scene_paths` for the selected scene.

`ProjectWindow.build_preview_tab()` connects **Preview** to the same queue.
`preview_scene_inputs()` resolves the selected scene's visual inputs and shows
the current model, framing, duration, cast and reference count. The builder
checks for reusable clips on entry. `add_preview_character()` and
`remove_preview_character()` update the scene's character checkboxes through
the normal editor path. The picker excludes image-bearing characters when the
selected reference model's slots are full. `show_render_settings()` displays
the output settings and planned prompt. For a live model,
`project_render_prompt(option, segment, *, image_mode, has_source, reference_count)`
uses the same continuity and prompt-length rules as the generation worker.
`independent_scene_path(scene_number)` returns the clip path shared with
**Player**. `project_opening_path(aspect_ratio)` returns the generated opening
image's cache path or `None` if the project lacks the required settings.

`SceneInputPreview(extract_final_frame)` in [scene_input_preview.py](../modules/scene_input_preview.py)
accepts the video worker's exact frame extractor. Its
`show_scene(*, clip, opening, previous, chained, first_scene, title, characters, reference_model="")`
uses optional local paths, two scene flags and the selected characters in
reference order. Background tasks load images, stage MediaMan views and reuse
`Character.reference_image()` for flat multi-view sheets. The separate `thumbnails`
list shows the starting frame followed by tagged references when both are
supplied. A separate start frame leaves character numbering unchanged. Wan's
frame reference occupies the first slot. `open_image(tile, path=None)` opens a local
source or writes a full-size temporary PNG for a derived preview. The
`viewer_error` signal reports failures to the status bar. `clear()` discards the
gallery when the user leaves the tab. `title_preview.video_preview_image(path)`
returns a first-frame `QImage` for worker threads. `video_preview_frame(path)`
converts it to a `QPixmap` for the GUI.

## 10. Video project wizard

Source file [modules/project_wizard.py](../modules/project_wizard.py).

The wizard module contains Qt forms, lyrics-file parsing and an asset-organization review dialog. The main desktop application supplies the video model objects and the project-creation callback.

### OrganizeProjectDialog (QDialog)

`OrganizeProjectDialog(parent, paths, assets, missing)` presents a source and destination table. `paths` is a `ProjectPaths` object. The `assets` mapping contains source paths and suggested destination directories. `missing` lists resource directories to be created.

| Method | Behavior |
| --- | --- |
| `selected_destinations()` | Returns a dictionary of source paths and selected destination `Path` values, excluding rows left in place. Call after the dialog has been accepted. |

The caller uses this mapping with `organize_project_document()`. Accepting the dialog alone produces the map.

### RendererOptions (QWidget)

`RendererOptions()` presents model-specific generation resolution, aspect ratio and maximum segment duration controls.

| Method or signal | Behavior |
| --- | --- |
| `set_model(option, preferences=None)` | Populates the controls from the option's `resolutions`, `aspect_ratios` and `durations`. Uses saved preferences when supplied, with defaults otherwise. Retains unavailable saved values labeled as saved. |
| `settings()` | Returns a dictionary with `resolution`, `aspect_ratio` and `max_scene_seconds` keys. Values can be `None` when unspecified by the model. |
| `changed()` | Qt signal emitted when the user activates a renderer field. |

### TitleVideoOptions (QWidget)

`TitleVideoOptions()` contains a text-to-video model selector and a duration selector.

| Method | Behavior |
| --- | --- |
| `set_models(models, model_id=None, duration=None)` | Refreshes the selector from `(option, kind)` pairs. Includes only text-to-video options with supported durations and tries to retain the saved selection. |
| `selection()` | Returns `(model_id, option, duration)`. The option can be `None` if live metadata is missing. |
| `_set_durations(preferred=None)` | Rebuilds duration choices from the selected model. |

### TitleImageOptions (QComboBox)

`TitleImageOptions()` contains the text-to-image model selector for generated still title cards.

| Method | Behavior |
| --- | --- |
| `set_models(models, model_id=None)` | Refreshes the selector from `TextImageModel` objects, preserving the selected or saved ID. Defaults to `venice-sd35` for legacy projects. |
| `selection()` | Returns `(model_id, option)`. A saved model missing from the current catalog has a `None` option until it becomes available. |

The Video Project Builder persists the still title model as `music_video.title_image_model` in its project document. `project_image_request(paths, prefix, prompt, aspect_ratio, *, image_model=None)` builds the generation request and its hashed cache path. With a selected title model, it respects that model's framing constraints, default resolution and quality. The default SD3.5 request retains its established cache key. Opening-frame generation continues to use the project image default.

### NewProjectWizard (QWizard)

`NewProjectWizard(parent, parent_folder, default_model, create_project)` builds pages for project location, overall style, rendering and media. The parent field is read-only. The callback accepts `(paths, project_file, data, organize_assets)`.

Model options are expected to supply `model_id`, `label`, `resolutions`, `aspect_ratios` and `durations`. Model pairs identify the generation kind as `"reference"`, `"image"` or `"text"`.

| Method or signal | Behavior |
| --- | --- |
| `set_models(models, message="")` | Updates video model options, keeps compatible renderer choices, refreshes video-title choices and displays the catalog status. |
| `set_image_models(models)` | Refreshes the title-image model dropdown with the live text-to-image catalog. |
| `set_loading(loading)` | Reflects an active model request and prevents finishing the renderer page during discovery. |
| `validateCurrentPage()` | Validates the current wizard page. On the last page, assembles project data and invokes the callback after validation and any required file-organization approval. |
| `refresh_requested()` | Signal requesting the host application's model refresh. |

The internal `_PathField(title, filters=None)` widget exposes `text()` and `_browse()` to handle a directory or file chooser. The wizard's internal `_update_folder_preview()`, `_model_changed()`, `_update_title_prompt()` and `_update_media()` methods coordinate the page state. `_finish_project()` validates files and duration settings, plans scenes and invokes the supplied creation callback.

### Module function

`read_lyrics_file(path)` reads UTF-8 lyrics with an optional BOM. It drops any source line containing a matching square bracket pair, including inline directions and Markdown links. Plain text retains the remaining lines and whitespace. For `.md` and `.markdown`, the loader then removes headings, metadata lines and formatting while preserving distinct lyric lines and paragraph breaks.

### Example — populate renderer settings from a local model object

A small object with the advertised model attributes can stand in for a live video model.

```python
# Offline example
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
from modules.project_wizard import RendererOptions

app = QApplication.instance() or QApplication([])
model = SimpleNamespace(
    model_id="example-video", label="Example video",
    resolutions=("720p", "1080p"),
    aspect_ratios=("16:9", "9:16"),
    durations=("5s", "10s"),
)

renderer = RendererOptions()
renderer.set_model(model, {
    "resolution": "720p",
    "aspect_ratio": "9:16",
    "max_scene_seconds": 5,
})
assert renderer.settings() == {
    "resolution": "720p",
    "aspect_ratio": "9:16",
    "max_scene_seconds": 5,
}
```

### Example — integrate the wizard

```python
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
from modules.project_wizard import NewProjectWizard
from modules.video_project import create_project_document

app = QApplication([])
model = SimpleNamespace(
    model_id="example-video", label="Example video",
    resolutions=("1080p",), aspect_ratios=("16:9",),
    durations=("5s", "10s"),
)

def create(paths, project_file, data, organize_assets):
    create_project_document(
        paths, project_file, data, organize_assets=organize_assets,
    )

wizard = NewProjectWizard(None, str(Path.cwd()), model, create)
wizard.set_models([(model, "text")])
wizard.show()
app.exec()
```

In a live application, connect `refresh_requested` to an asynchronous discovery worker and supply updated model pairs to `set_models()` on the GUI thread.

## 11. Still-title preview

Source file [modules/title_preview.py](../modules/title_preview.py).

`StillTitlePreview(*, placeholder="Select or generate a still title image.")` is a reusable `QLabel` widget for displaying titles with the same FFmpeg/libass caption appearance as the final render. It maintains a source pixmap and a rendered captioned pixmap. Caption requests are debounced with a Qt timer and executed with `QProcess`.

| Method or signal | Behavior |
| --- | --- |
| `video_preview_frame(path)` | Decode the first video frame with PyAV and return a `QPixmap`. |
| `set_path(path)` | Loads a still image with automatic orientation or the first frame of an MP4. Resets the rendered caption and shows an explanatory placeholder if the file is unavailable. |
| `set_caption(text, font, size, alignment, frame_size)` | Normalizes the caption and queues a new FFmpeg render if the path and caption are available. The frame size is a width/height tuple. |
| `stop()` | Stops the timer and any running preview process, then removes the temporary preview files. Call during window shutdown. |
| `update_preview()` | Fits the current rendered or source pixmap to the widget while preserving aspect ratio. |
| `resizeEvent(event)` | Handles rescaling when the widget is resized. |
| `status_changed(str)` | Emits preview progress, error descriptions or an empty message on successful completion. |

Internal `_render_caption()` constructs a temporary SRT file and renders a captioned PNG frame. `_caption_finished(exit_code, _exit_status)` accepts the result only when it matches the current request, preventing outdated captions from replacing newer ones. `_caption_process_error(error)` handles process startup failures. `_cleanup_preview_directory()` releases per-request temporary resources.

### Example — show a caption preview

Caption preview requires a local title image or MP4 and an FFmpeg build with libass. PyAV decodes the first video frame.

```python
from PySide6.QtWidgets import QApplication
from modules.title_preview import StillTitlePreview

app = QApplication([])
preview = StillTitlePreview()
preview.status_changed.connect(print)
preview.set_path("title.png")
preview.set_caption("Garden Film", "DejaVu Sans", 28, 2, (1920, 1080))
preview.resize(640, 360)
app.aboutToQuit.connect(preview.stop)
preview.show()
app.exec()
```

## 12. Slideshow projects

Source file [modules/slideshow_project.py](../modules/slideshow_project.py).

The slideshow module manages soundtrack-driven presentations with local MP4 clips, supplied stills and generated images. It renders with FFmpeg once the media is available. The Slides tab uses PyAV to preview the first video frame and FFprobe to verify that the clip has a video stream.

### Constants and settings

- `PROJECT_SUFFIX` is `.venice-slideshow-project.json`.
- `FPS` is 30.
- `DEFAULT_TEXT_MODEL` and `DEFAULT_REFERENCE_MODEL` are `venice-sd35` and `firered-image-edit`.
- `ASPECT_RATIOS` supports landscape 16:9, portrait 9:16 and square 1:1.
- `TRANSITIONS` maps stored transition IDs to their display labels. `"fade_in_out"` selects the original per-still fade, `"cut"` selects direct cuts, and the other IDs are FFmpeg `xfade` effects such as `"fade"` (crossfade), `"dissolve"`, `"wipeleft"`, and `"slideup"`.
- `DEFAULTS` contains the default project settings. The project starts at 10 seconds per slide, 1080p video, 16:9 aspect ratio, a 0.5-second fade, and an optional five-second title.

### Project setting groups

| Group | Settings |
| --- | --- |
| Soundtrack and timing | `audio_path`, `audio_seconds`, `seconds_per_slide` |
| Generation and appearance | `planning_brief`, `overall_style`, `text_model`, `reference_model`, `safe_mode`, `image_sizing`, `image_resolution`, `aspect_ratio`, `video_resolution` |
| Slide transitions | `transition`, `fade_seconds` (the transition duration in seconds, including for `xfade` effects) |
| Title card | `title_enabled`, `title_image_path`, `title_prompt`, `title_seconds`, `title_caption`, `title_alignment`, `title_revision` |
| Lyrics and subtitles | `lyrics_text`, `srt_text`, `vocal_path`, `whisper_model`, `burn_subtitles`, `font_name`, `font_size` |

### Slide and TextImageModel

`Slide(duration_seconds=10.0, prompt="", character_names=[], mode="auto", image_path="", revision=0, id=<generated UUID>, generated_path="")` is a mutable dataclass. The list and ID are created separately for each instance. A local still or MP4 in `image_path` takes precedence over a generated still in `generated_path`. Both paths are project-relative.

- `mode="auto"` uses available character references when selected.
- `mode="text"` uses the text-to-image model, even when selected characters have visual references.
- `mode="reference"` requires at least one character reference image.

`Slide.from_dict(data)` restores fields from a saved record and ignores unknown keys. The slide's `id` and `revision` help identify legacy stills. The current filename uses the slide's one-based position.

`TextImageModel(model_id, name, constraints={}, pricing={}, uncensored=False)` is a frozen dataclass holding a text-to-image model ID, display name, generation constraints and pricing metadata. The `uncensored` flag is true only for an explicit boolean `true` in `model_spec.uncensored`.

The desktop model lists show **[Uncensored]** first for both text and edit
models with the flag set. The project stores the model IDs. The **Safe mode**
choice controls the separate `safe_mode` request field on `/image/generate`,
`/image/edit` and `/image/multi-edit`. The values `False` and `True` request
unblurred and blurred output respectively. The default `None` omits the field
so Venice applies the API key setting. Older projects use this default.

### SlideshowProject

`SlideshowProject(file, settings, slides)` is a mutable dataclass holding a project JSON file `Path`, settings dictionary and list of `Slide` objects. Use the class factories for creation and loading.

| Method or property | Behavior |
| --- | --- |
| `paths` (property) | Returns the standard `ProjectPaths` for the project file's parent directory. |
| `slug` (property) | Computes a filesystem-safe filename prefix. |
| `output_path` (property) | Returns the final MP4 path. New projects set `separate_output=True` and use `video/output/<slug>-slideshow.mp4`. Existing projects retain `video/output/<slug>.mp4`. |
| `create(parent, name)` (class method) | Creates a slideshow in the named folder with one slide and the standard resource folders. Rejects an existing slideshow manifest. |
| `read(file)` (class method) | Read a slideshow with defaults and slides without creating folders. |
| `load(file)` (class method) | Restores a version-1 slideshow document, merges settings with current defaults, restores slides, creates resource directories and calls `recover_scenes()`. |
| `scene_path(number)` | Returns the numbered PNG path for the specified one-based slide position. |
| `recover_scenes()` | Copies matching legacy generated stills to the numbered paths and records the paths in the project. Checks earlier safe mode values and rejects blank results. |
| `archive_scene(slide)` | Archives a generated still under `images/archive/` and clears its project reference. Call before removing a slide, then save the project. |
| `payload()` | Returns a serializable dictionary with `version`, `project_type`, settings and slide records. Callers should use `import_asset()` to establish portable media paths. |
| `save()` | Renumbers generated stills after timeline edits, writes the project and synchronizes editable lyrics and song-relative SRT sidecars in the metadata directory. Empty text values remove the associated sidecar. |
| `resolve(path)` | Returns an absolute `Path` for a stored media path, or `None` for empty input. |
| `import_asset(source, directory)` | Copies media into a project resource `Path`, choosing a suffixed filename if needed to preserve existing files. Returns the stored project-relative path. |

### Timeline, model discovery and still generation

| Signature | Behavior |
| --- | --- |
| `plan_slides(seconds, interval)` | Returns the list of `Slide` objects covering the soundtrack duration at the desired interval. Shortens the last slide to fit. |
| `timeline_frames(slides, seconds)` | Returns a list of frame counts totaling the soundtrack length rounded up to whole frames. The last slide is extended or shortened as needed. |
| `frame_size(settings, image=False)` | Returns `(width, height)` for the selected canvas. For image generation it accepts positive integer aspect ratios and uses a 1,024-pixel long edge rounded to multiples of 64. Video dimensions follow the configured resolution and aspect ratio. |
| `fetch_text_image_models(api_key, *, timeout=30)` | Discovers the live text-to-image catalog, returning `TextImageModel` objects with constraints and pricing. |
| `fetch_image_models(api_key)` | Discovers text-to-image models and edit models, returning `(text_models, edit_models)` lists. |
| `text_image_payload(settings, prompt, model)` | Builds a text-to-image request with model-aware sizing. Includes optional `safe_mode` and `quality` when supplied. Used by still generation and video-project title requests. |
| `slide_inputs(project, slide, characters)` | Returns `(prompt, references)` using overall style, selected character descriptions resolved by selection key, and ordered, deduplicated local paths or deferred MediaMan characters. Validates reference mode and nonempty instructions. |
| `image_plan(project, slide, characters, *, regenerate=False)` | Returns `(destination, prompt, references)`. Local media and saved scenes return the existing path with an empty prompt and references. Use `regenerate=True` to prepare a fresh request for a saved scene. |
| `title_plan(project)` | Returns a plan for a local title image, MP4 or generated still, or `None` when the title is disabled. The existing `title_image_path` setting stores the relative path for either local format. |
| `usable_image(path)` | Returns whether a still can be loaded and decoded. |
| `validate_still_request(project, plan, text_models, edit_models, *, workspace=None)` | Checks prompt and upload constraints and returns `(model, images)` with decoded references. The optional temporary workspace shares MediaMan downloads across a batch. |
| `generate_text_image(settings, prompt, model, api_key, *, budget=None)` | Sends a single text-to-image request using model-aware `image_sizing`, `image_resolution` and `aspect_ratio` settings, decodes the response and returns an `EditImage`. |
| `generate_still(project, plan, api_key, text_models, edit_models, cancel, *, workspace=None, regenerate=False)` | Reuses a saved image or generates the missing still. A validated result for a timeline slide is saved immediately with its project reference. With `regenerate=True`, archives the previous scene and replaces it. Returns the image `Path`. |

In the desktop editor, **Build Slide Plan** checks the current SRT field
before replacing the slides. An empty field offers **Open Lyrics & Subtitles**,
**Build Timing Only** or **Cancel**. The editor validates a supplied SRT
against the song duration. `plan_slides()` remains independent of subtitles
and returns slides with empty scene prompts.

For a timeline slide, pass the slide object from `project.slides` to `image_plan()`. A saved scene stays attached through changes to prompts, models, references and safe mode. Pass `regenerate=True` to both planning and generation to replace it. Standalone previews and title backgrounds retain signature-based cache paths. Title regeneration uses `title_revision`.

### Plan still-image prompts

[modules/slideshow_planning.py](../modules/slideshow_planning.py) provides two
functions for an existing slide sequence. The optional `planning_brief` setting
defaults to an empty string when opening older projects.

| Signature | Behavior |
| --- | --- |
| `slide_windows(project, characters)` | Returns one dictionary per slide with the one-based slide number, song-relative start and end seconds, and overlapping lyric excerpts. Includes existing directions, selected character descriptions and a local media flag where applicable. |
| `plan_image_prompts(project, characters, api_key, cancel, progress, *, replace_existing=False)` | Uses the preferred Venice text model to return a dictionary of one-based slide numbers to nonempty prompts. Skips local media and, by default, existing prompts. Raises on cancellation or incomplete results. |

The planner uses `timeline_frames()` so the last scene matches the actual
remaining soundtrack, excluding the opening title. A cue overlaps a slide
when `cue.start < slide_end` and `cue.end > slide_start`. The lyric text guides
the scene for the entire interval. A song with supplied lyrics requires a valid
song-relative SRT. Instrumental projects can use a visual brief alone.

The worker sends up to 32 requested slides per completion, validates every
returned slide number and collects all prompts before returning. The GUI applies
the complete mapping and saves the project. Image generation is a separate action.

### Soundtrack analysis and rendering

| Signature | Behavior |
| --- | --- |
| `prepare_music(project, mode, cancel, progress)` | Checks the soundtrack, extracts or reuses vocals and saves the vocal path. In `"subtitles"` mode, transcribes and aligns authored lyrics or creates draft cues from the transcription. Saves the lyrics/SRT settings and sidecars. |
| `render_slideshow(project, images, title, cancel, progress)` | Renders stills and MP4 clips with the selected transition effect, optionally inserts the title and caption, installs the original soundtrack with the corresponding delay, optionally burns synchronized lyrics and publishes the final MP4. Returns the output `Path`. |

Both functions receive a cancellation `Event` and a progress callable that accepts one message string. Give `render_slideshow()` one still or MP4 path per planned slide and a title image or MP4 path, or `None`. The renderer probes the actual soundtrack length, stages media in a private temporary folder under the project root and replaces the published video after successful rendering. It trims long clips and holds the last frame of short clips. The selected soundtrack replaces clip audio. When subtitles exist, the offset final-video SRT is stored in metadata.

For an MP4 title, the renderer probes the clip duration and rounds up to
the next 30 fps frame boundary. The duration control shows the clip length
and is read-only. For a still, the renderer uses `title_seconds`. The title
is silent, and the soundtrack delay and lyric offset use the same title
frame count. The `fade_in_out` transition fades the title out before the
boundary and the first slide in after it without adding time.

For projects without a `transition` setting, `"fade_in_out"` is the default, retaining the saved `fade_seconds` value. For other effects, FFmpeg's `xfade` filter blends the next slide during the final portion of each outgoing clip, including the optional title clip. Both inputs are normalized to the output dimensions, frame rate, pixel format and sample aspect ratio. The overlap is rounded to frames and capped at half the length of either neighboring slide and the filter's 60-second limit. Overlaps shorter than two frames become cuts, and the last slide covers the remaining song duration. An incoming video holds its first frame during the overlap and starts moving at the scheduled boundary. Every rendered segment retains its planned frame count, so the title duration, soundtrack and SRT timestamps have the same timing for any effect. The original fade setting continues to specify the duration of each fade-in and fade-out separately. FFmpeg 4.4 or newer supports the supplied effects.

| Internal signature | Responsibility |
| --- | --- |
| `_atomic_text(path, text)` | Publishes sidecar text atomically. |
| `_image_signature(project, prompt, references, identity, revision)` | Hashes generation inputs for cache identity. |
| `_slide_input(path)` | Build FFmpeg input arguments for a looping still or a single MP4. |
| `_render_slide(ffmpeg, image, output, frames, size, fade, cancel, caption_filter="", *, transition="fade_in_out", next_image=None, next_frames=0)` | Encode the requested number of frames, blending into the next slide when the selected effect uses `xfade`. |

### Example — plan a soundtrack-length slideshow

```python
# Offline example
from modules.slideshow_project import plan_slides, timeline_frames, frame_size

slides = plan_slides(25.5, 10)
assert [slide.duration_seconds for slide in slides] == [10, 10, 5.5]
counts = timeline_frames(slides, 25.5)
assert counts == [300, 300, 165]
assert frame_size({"aspect_ratio": "9:16", "video_resolution": "1080p"}) == (1080, 1920)
```

### Example — render with existing local images

This example uses local files `song.wav`, `still-1.png` and `still-2.png` and runs FFmpeg. The last slide holds or shortens as needed for the actual song length.

```python
from pathlib import Path
from threading import Event
from modules.slideshow_project import (
    Slide, SlideshowProject, image_plan, render_slideshow,
)
from modules.video_project import probe_audio_duration

project = SlideshowProject.create(Path.cwd(), "Garden Slideshow")
audio = project.import_asset("song.wav", project.paths.audio)
duration = probe_audio_duration(project.resolve(audio))
project.settings.update(audio_path=audio, audio_seconds=duration,
                        transition="fade", fade_seconds=0.75)

project.slides = [
    Slide(duration / 2, image_path=project.import_asset(name, project.paths.images))
    for name in ("still-1.png", "still-2.png")
]
project.save()
images = [image_plan(project, slide, [])[0] for slide in project.slides]
output = render_slideshow(project, images, None, Event(), print)
print(output)
```

For a generated still, assign a prompt to a slide in `project.slides` with no `image_path`. Discover models with `fetch_image_models(api_key)`, build the plan with `image_plan()`, and call `generate_still(project, plan, api_key, text_models, edit_models, cancel)`. The generation call can consume Venice credits. A saved scene is reused without another generation request.

## 13. Suno authorization and MCP

Source file [modules/suno_mcp.py](../modules/suno_mcp.py).

The module implements browser-based OAuth authorization, persistent token storage, MCP session initialization and paginated discovery of Suno's remote tools. It uses the official MCP endpoint configured in `SUNO_MCP_URL`, with a loopback callback at `http://127.0.0.1:8767/callback`. `SCOPES` contains the requested API, credit, download, library, profile and offline-access scopes.

### Credentials and browser functions

| Signature | Behavior |
| --- | --- |
| `credentials_path()` | Returns `<XDG_DATA_HOME>/suno-ai-music/oauth.json` when `XDG_DATA_HOME` is configured, or `~/.local/share/suno-ai-music/oauth.json`. The result is a `Path`. |
| `chrome_profiles()` | Returns a map of installed Google Chrome profile directory IDs and display names, or an empty mapping if unavailable. Supports platform-specific Chrome configuration locations. |
| `authorization_chrome_profile()` | Reads the saved Chrome profile ID from Qt application settings. An empty string selects the system browser. |
| `set_authorization_chrome_profile(profile)` | Stores the preferred Chrome profile ID in per-user Qt settings. |
| `open_authorization_browser(url)` | Opens the URL in the requested Chrome profile or the system browser. Returns a success indicator and raises a runtime error for an unavailable selected profile or executable. |

### SunoTokenStorage

`SunoTokenStorage(path=None)` implements MCP's token storage interface. A custom path must be a `Path`. The default uses `credentials_path()`. The storage file contains the OAuth client registration and token data and is written using a temporary file with restricted permissions.

| Method | Behavior |
| --- | --- |
| `await get_tokens()` | Returns an `OAuthToken` object or `None`. |
| `await set_tokens(tokens)` | Stores a new or refreshed `OAuthToken`. |
| `await get_client_info()` | Returns stored `OAuthClientInformationFull` or `None`. |
| `await set_client_info(client_info)` | Stores the client registration from the MCP authorization flow. |

Internal `_read()` reads the storage JSON, returning an empty dictionary if it is absent. `_write(key, value)` serializes the OAuth model and atomically updates its named storage section.

### SunoAuthorization

`SunoAuthorization(open_browser=open_authorization_browser, manual=False, cancel=None)` handles a single authorization attempt. The supplied browser callback receives the authorization URL. The default browser flow starts the loopback receiver. With `manual=True`, the module prints the URL and prompts for the redirected URL in the terminal.

| Method | Behavior |
| --- | --- |
| `await redirect(url)` | Records the OAuth state, starts a loopback-only HTTP receiver when appropriate, and opens the browser. |
| `await callback()` | Waits for the matching browser callback or reads the pasted redirect URL in manual mode. Returns an MCP `AuthorizationCodeResult`. |
| `close()` | Signals completion and shuts down the loopback server and its background thread. |

The callback validates the incoming OAuth state and the manual redirect's host, path and parameters. It rejects foreign callbacks. Browser-driven authorization times out after ten minutes. Internal `_check_cancel()` raises `OperationCancelled` when cancellation is requested. The local callback handler overrides `do_GET()` to accept and report the matching OAuth response, and `log_message(*_args)` suppresses logging of sensitive redirect details.

### MCP service functions

| Signature | Behavior |
| --- | --- |
| `connect_suno(storage=None, open_browser=open_authorization_browser, manual=False, cancel=None)` | Async context manager. Authenticates with an OAuth provider, creates an HTTP MCP session, initializes it and yields a `ClientSession`. Releases authorization resources upon exit. |
| `await list_tools(session)` | Returns a list of tool definitions from all pages of the connected MCP session. |
| `describe_error(error)` | Formats nested MCP exceptions and redacts known stored token and client-secret values from the diagnostic string. |
| `await main()` | CLI entry point for authorization and discovery. Prints tool names and returns a status code. Supports `--no-browser` for manual authorization. |

### Example — discover available account tools

This authenticates the user if necessary and lists the tools exposed to the account.

```python
import asyncio
from modules.suno_mcp import connect_suno, list_tools

async def inspect_tools():
    async with connect_suno() as session:
        for tool in await list_tools(session):
            print(tool.name, tool.description)

asyncio.run(inspect_tools())
```

The module also provides command-line discovery.

```bash
python -m modules.suno_mcp
python -m modules.suno_mcp --no-browser
```

The Suno Library CLI (`suno-library.py`) also uses `connect_suno(manual=args.no_browser)` with the shared browser preference and token storage. It discovers tool schemas and calls `library-list`, `library-search`, `audio-retrieve`, and `audio-download`. The `SunoClient.songs()` method enumerates cursor pages and deduplicates track IDs. The `detail()` method retrieves a single track. The CLI stores its local catalog and audio files separately from the shared OAuth credential file.

The CLI and **File → Suno Library…** share the client and metadata helpers in
[modules/suno_library.py](../modules/suno_library.py). The CLI keeps its SQLite
catalog and command dispatch in `suno-library.py`.

`MusicProjectWindow.open_library()` opens `SunoLibraryDialog(project, parent)`
even when `project` is `None`. The startup `library_button` triggers the same
`library_action` as the File menu. Browsing checks download offers without
spending credits. The dialog enables downloads only with an active
`MusicProject` and a visible selection.

| Library API | Behavior |
| --- | --- |
| `await SunoClient.discover(session, *, cancel=None)` | Discovers permitted library tools. A supplied threading event stops subsequent calls when set. |
| `track_duration(track)` | Returns the first valid duration in seconds as a float or `None`. The grid sorts by this value. |
| `format_track_duration(track)` | Formats duration metadata in seconds as `MM:SS` for table output, truncating fractional seconds. Returns `--:--` when no valid duration is present. JSON and CSV exports retain the underlying metadata values. |
| `response_json(result, *, download=False)` | Parses structured or JSON-text results. With `download=True`, returns credit requirements and preparation states even when the MCP result flags them as errors. |
| `download_state(response)` | Classifies the response as `available` (valid HTTPS URL), `requires_credit`, `processing`, or `unavailable`. |
| `await SunoClient.download_offer(track_id, audio_format, *, approve=None, wait=False)` | Requests an MP3 or WAV offer. If the response requires a credit, the optional synchronous `approve()` callback must return true before the CLI sends `confirm=True`. With `wait=True`, retries processing states at two-second intervals without repeating confirmation. Returns the resulting response dictionary. |
| `matching_tracks(tracks, title)` | Prefers exact title matches and sorts by creation time and UUID for consistent numbered selections. |
| `export_tracks(tracks, fmt, path, *, numbered=False)` | Writes table, JSON or CSV output. With `numbered=True`, table rows also display their one-based index. |
| `select_track(tracks, title, *, version=None)` | Selects a unique result or a one-based index from `matching_tracks()`. Lists numbered matching UUIDs for ambiguous or invalid selections. |
| `await resolve_track(client, track, page_size, *, version=None)` | Retrieves a UUID directly or selects a title search result, optionally by its numbered index. Raises `UserError` for ambiguous or missing tracks. |
| `audio_path(directory, track_id, audio_format, *, title=None, version=None)` | Builds a `Path` with the full canonical track UUID and extension. When supplied, the sanitized title and version number appear in the filename. |
| `existing_audio_path(directory, track_id, audio_format)` | Returns a valid saved UUID-only or title-based audio file for the track, or `None`. |
| `approve_download(title, audio_format, free_only)` | Returns true for an explicit interactive `y` or `yes` response. Returns false in free-only mode, when standard input is noninteractive, or when the user declines. |
| `await audio_command(client, args)` | Checks download credit eligibility or downloads requested formats. Reuses `valid_audio_file()` and `fetch_audio()` from `modules.suno_music_project` and saves track metadata to the local catalog for playback. |
| `play_local(args)` | Resolves a local UUID or cached title and plays a valid saved file with `ffplay`. Prefers MP3 by default and accepts an explicit MP3 or WAV format. |

The `versions` command displays numbered title matches. Both `check-download` and `download` accept `--version N` to select one of those matches. The `check-download` command omits the approval callback so checking eligibility consumes no download credit. The `download` command accepts `--format mp3`, `wav`, or `both`, and `--free-only` skips credit-required tracks. By default audio is saved in `audio/` under `DEFAULT_STATE` (or the configured `--state-dir`). New filenames include the title and UUID, with an optional version label. Existing audio is found by UUID, including legacy filenames. The `--directory` option overrides the audio directory for download and playback. See the [Suno Library CLI manual](suno-library-user-manual.md).

The user responds to Suno's authorization and consent screen when required. Keep the MCP session inside the async context manager. The GUI application uses cancellation events and background workers to manage account connectivity. See the [Suno OAuth setup guide](suno-oauth-setup.md) for additional setup details.

## 14. Suno music projects

Source file [modules/suno_music_project.py](../modules/suno_music_project.py).

This module models the song draft, saved generation requests, clip results and downloaded audio files. The application saves a generation record before submitting it to Suno, allowing interrupted operations to resume with the existing request identity.

### Constants and data structure

- `PROJECT_SUFFIX` is `.suno-music-project.json`.
- `LYRICS_LIMIT` is 5,000 characters and `STYLE_LIMIT` is 1,000.
- `DEFAULT_DRAFT` contains fields for mode, description, title, lyrics, style, instrumental, model, duration, format, Venice model and optional songwriting metadata.

`MusicProject(file, data)` is a mutable dataclass. The project file is a `Path` and `data` is a dictionary with `version=2`, `project_type="suno-music"`, project name, root-relative output directory, draft and a generations list.

Each generation record contains a sequential number, creation/update times, status, the service request including its idempotency key, selected audio formats, clip metadata and last error details. The record can also include submission time, songwriting metadata and a project-relative lyrics export path.

### MusicProject methods

| Method or property | Behavior |
| --- | --- |
| `paths` (property) | Returns the `ProjectPaths` associated with the music project. |
| `slug` (property) | Produces the safe output filename prefix. |
| `create(parent, name)` (class method) | Creates an exclusive new music project file and its audio, metadata and character directories. Requires an existing parent directory. |
| `load(file)` (class method) | Validates and restores a version-2 Suno music project, supplies missing draft defaults, creates media directories and repairs lyric exports when needed. |
| `save()` | Exports draft and numbered lyrics under `metadata/` and library lyrics under `text/`, then atomically updates the project JSON. |
| `find_take(track_id)` | Returns `(record, one_based_take_number, clip)` for a known Suno track ID or `None`. |
| `new_generation(draft)` | Validates the draft, assigns a unique idempotency key and sequential generation number, stores the pending record and returns that record. This is a local operation. |
| `destination(record, index, clip, format)` | Returns a stable audio destination `Path` for a generation, take index, clip ID and file format. |
| `resolve_output(relative_path)` | Resolves a recorded output and raises `ValueError` when it points outside the project's audio directory. |
| `resolve_cover(relative_path)` | Resolves a saved cover within the project's `images/` directory or raises `ValueError` for an outside path. |

`_export_lyrics()` is the internal method maintaining the latest draft's lyric export and generation-specific numbered lyrics. The project preserves unrelated or externally edited lyric files with distinct filenames.

`MusicProject.read(file) -> MusicProject` parses the versioned manifest
without creating media directories or exporting lyrics. `MusicProject.load(file)`
also restores directories and updates lyric exports as before.

### Draft and MCP helpers

| Signature | Behavior |
| --- | --- |
| `utc_now()` | Returns a timezone-aware UTC timestamp in ISO format. |
| `generation_arguments(draft)` | Validates simple or custom song input and constructs Suno audio-create arguments. Checks duration (auto or 15–360 seconds), required description or lyrics and field character limits. |
| `subtitle_lyrics(lyrics)` | Removes bracketed Suno section tags and performance instructions, retaining sung lines and meaningful blank lines. |
| `result_data(result)` | Decodes an MCP result from structured content or JSON text blocks. Returns the data dictionary, raising `RuntimeError` for unhandled errors or a missing result. Credit and processing states remain available to callers. |
| `await call_suno(session, name, arguments=None)` | Calls a named MCP tool with arguments and returns decoded data through `result_data()`. |
| `await account_models(cancel=None)` | Connects to the account, calls the usage tool and returns its allowed model labels. |
| `valid_audio_file(path, format)` | Checks the MP3 or RIFF/RF64 WAV file signature and returns a boolean. |
| `cover_prompt(record, clip)` | Returns editable image instructions based on the saved take and its generation request. |
| `cover_audio(project, clip)` | Returns `(Path, format)` for a valid saved MP3 or WAV, in that order. Raises `FileNotFoundError` if neither is available. |
| `generate_cover(project, clip, prompt, api_key)` | Requests a square Venice image with the shared default text-to-image model, saves a JPEG and returns the tagged MP3 path. Pass `None` for the configured credential source. |
| `embed_cover(project, clip)` | Reuses the saved JPEG and returns the tagged MP3 path. Runs locally and raises on conversion or tag failure. |
| `await request_audio_download(session, clip_id, format, title, cancel, approve)` | Returns a signed Suno download URL or `None` when the user declines a required download credit. |
| `await fetch_audio(url, destination, format, cancel)` | Streams an HTTPS download to a temporary file, checks cancellation and the audio signature, then atomically installs the completed audio. The destination must be a `Path` whose parent exists. |
| `await run_generation(project, record, cancel, approve, progress)` | Submits or resumes a saved request, waits for the returned clips and downloads requested audio formats. Updates the project at each stage. |

The draft `mode` is either `"simple"` (a song description) or `"custom"` (lyrics and style), with a separate instrumental flag. A duration of 0 leaves duration selection automatic. Set the output `format` to `"mp3"`, `"wav"` or `"both"` before creating a generation record.

### Generation lifecycle and callbacks

`run_generation()` expects a `threading.Event` named `cancel`, a synchronous callback `approve(title, format)` returning a boolean when Suno requires a download credit, and a synchronous `progress(message)` callback.

1. The function marks and saves the record as working.
2. If clip IDs are absent, it records the submission timestamp and sends the saved request and idempotency key.
3. Once IDs are available, it waits for completion and records status and metadata.
4. It fetches the requested MP3 and/or WAV results for completed clips. Existing valid local transfers are reused. Credit-required downloads call the supplied approval callback.
5. It saves the final record as complete or partial. Cancellation saves paused state. Other exceptions save interrupted state with an error description, so callers inspect the record after the await.

A resumed request with stored clip IDs continues retrieving those clips. A submission without IDs is retried with the same idempotency key within the supported 24-hour window. For older uncertain submissions, the module stops and records a message to check the Suno library.

| Internal signature | Responsibility |
| --- | --- |
| `_record_clips(result)` | Extracts and deduplicates returned clip IDs, initializing local clip records. |
| `_merge_clip(clip, result)` | Copies recognized clip metadata from a service result into the local record. |
| `_check_cancel(cancel)`, `await _wait(cancel, seconds)` | Coordinate cancellation checks and pauses between service requests. |
| `await _download(session, project, record, index, clip, format, cancel, approve, progress)` | Handles per-take format requests, optional credit approval, download reuse and persisted output state. |
| `_write_lyrics_export(directory, filename, text, saved_path=None, previous_digest=None)` | Publishes lyric exports while preserving unrelated files and uses the prior content digest to identify an owned previous export. |

### Import tracks from a Suno library

The GUI loads `SunoClient.songs()` and calls `download_offer()` without approval
for each track and selected format. It retains the eligibility state only.
The download worker retrieves details and checks the offer again through
`await import_library_track(project, client, track, audio_format, cancel, approve)`
in `modules.suno_music_project`. Pass a track dictionary from `songs()`, `"mp3"`
or `"wav"`, a threading event and a synchronous `approve(title, format)`
callback. The function returns the saved record or `None` if a credit is
declined. Check the track ID before using `find_take()` to locate its output.

An imported record has `source="library"`, one existing clip ID and no
generation request key. The project stores returned lyrics with section labels
in `request["lyrics"]` and exports them to `text/` at `record["lyrics_path"]`.
For a clip already in a generated pair, the clip stores `library_lyrics` and
`lyrics_path` independently of the original request. The importer reuses a
valid audio file for the same ID and format. The Production Project reads the
matching library text and strips section labels for alignment.

### Cover art

The **Song Draft**, **Takes** and **Cover Art** tabs share a project. The artwork
selector follows the selected downloaded take. The GUI runs the synchronous
cover functions in a worker thread. For a saved clip, the equivalent calls are

```python
from modules.suno_music_project import cover_prompt, generate_cover, embed_cover

# With a loaded project and a selected generation record
clip = record["clips"][0]
prompt = cover_prompt(record, clip)
mp3 = generate_cover(project, clip, prompt, api_key=None)  # One Venice image request
mp3 = embed_cover(project, clip)  # Local retry using the saved JPEG
```

The optional `clip["cover"]` dictionary stores the project-relative `path`,
`model`, `prompt`, `embedded` flag and any embedding `error`. The project saves
the JPEG reference before tagging so a failed operation can be retried. Version-2
projects without cover data load normally. Mutagen replaces the ID3 front
picture on a staged copy of the MP3 and preserves its audio frames. For WAV-only
takes, FFmpeg encodes a local MP3 using `libmp3lame` and the app records
`source="wav"` in `clip["outputs"]["mp3"]`. A resumed download reapplies a saved
cover after replacing an MP3. Cover errors are tracked independently of the
Suno request status.

### Guitar-to-drums jobs

Source file [modules/suno_guitar_drums.py](../modules/suno_guitar_drums.py).

| Signature | Behavior |
| --- | --- |
| `import_guitar(project, source)` | Validates and copies a WAV into the project, then returns its saved job dictionary. |
| `guitar_drum_paths(project, record)` | Returns the local job directory, guitar WAV, downloaded stem MP3 and aligned drum WAV as project-owned paths. |
| `parse_alignment(guitar_times, drum_times)` | Parses matching comma-separated seconds into `(drum_seconds, guitar_seconds)` pairs. Both fields can be blank for automatic alignment. |
| `match_downbeats(guitar, cover)` | Pairs downbeats from the Suno analysis responses and raises `AlignmentNeeded` when the grids cannot be paired. |
| `render_aligned_drums(guitar, stem, output, pairs, cancel)` | Uses FFmpeg to stretch between anchors and pads or trims the stereo WAV to the guitar's exact frame count at its sample rate. |
| `await run_guitar_drums(project, record, cancel, approve, progress, *, anchors=None)` | Runs or resumes a guitar-to-drums job with the same callbacks as `run_generation()`. Pass matching beat pairs for manual alignment or an empty list to use automatic alignment. The default reuses saved anchors when present. |

The optional `guitar_drums` manifest array preserves compatibility with existing
version-2 projects. Each entry stores its recording ID, display name, duration,
style, Suno upload and generation IDs, request timestamps, anchors and status.
The cover and stem requests have separate durable idempotency keys. A cached raw
stem and manual anchors allow offline rendering. Inspect the job status after
the coroutine returns. A `needs_alignment` result means a local stem is available
but automatic alignment could not finish.

### Example — prepare a project and pending generation locally

```python
# Offline example
from tempfile import TemporaryDirectory
from modules.suno_music_project import MusicProject, DEFAULT_DRAFT

with TemporaryDirectory() as parent:
    project = MusicProject.create(parent, "Morning Light")
    draft = {
        **DEFAULT_DRAFT,
        "mode": "custom",
        "title": "Morning Light",
        "lyrics": "[Verse]\nMorning light, carry me.",
        "style": "Acoustic folk, soft piano and warm vocals.",
        "format": "mp3",
    }
    record = project.new_generation(draft)
    assert record["status"] == "queued"
    assert record["request"]["idempotency_key"]
    reopened = MusicProject.load(project.file)
    assert reopened.data["generations"][0]["number"] == record["number"]
```

### Example — resume a saved request

The following makes Suno service calls and can consume generation credits if the selected pending request has never been submitted. Replace the project filename with the path of an existing project containing a saved generation.

```python
import asyncio
from threading import Event
from modules.suno_music_project import MusicProject, run_generation

project = MusicProject.load("Morning Light/Morning-Light.suno-music-project.json")
record = project.data["generations"][-1]
cancel = Event()

def approve_download(title, audio_format):
    answer = input(f"Approve download credit for {title} ({audio_format})? [y/N] ")
    return answer.strip().lower() == "y"

asyncio.run(run_generation(project, record, cancel, approve_download, print))
print(record["status"], record.get("last_error", ""))
```

For a new generation, call `new_generation(draft)` first. To resume, use the existing saved record. Creating a second record would assign a new idempotency key and represent a new paid request. See the [Suno Music Project user manual](suno-ai-music-project-user-manual.md) for the interactive workflow.

## 15. Venice songwriting

Source file [modules/venice_songwriting.py](../modules/venice_songwriting.py).

The songwriting module uses Venice text completion to generate structured Suno-ready lyrics and a separate music-style prompt. It reuses the Venice credential helper and the Suno lyrics/style limits.

`SongwritingModel(id, label, supports_schema=False)` is a frozen dataclass with the Venice model ID, display label and whether the API reports support for structured response schemas.

| Signature | Behavior |
| --- | --- |
| `fetch_songwriting_models(api_key)` | Retrieves the current Venice text model catalog using `GET /models?type=text`, filters unavailable entries and returns a list of `SongwritingModel` values. Models with the default trait are preferred. |
| `request_text_completion(api_key, model, instructions, prompt, schema_name, properties, *, budget=None)` | Sends a text request with a JSON object schema when the model supports it. Returns the message content and raises on truncation. |
| `parse_text_json(content)` | Decodes an object from a plain or fenced JSON response, stripping a leading thinking block. |
| `parse_songwriting(content, instrumental=False)` | Removes a leading thinking block and optional JSON fence, decodes the response object and validates the lyric/style strings and their limits. Returns `{"lyrics": ..., "style": ...}`. Instrumental drafts receive an empty lyric string. Invalid responses raise `ValueError`. |
| `generate_songwriting(api_key, model, draft, *, budget=None)` | Builds a Venice chat request containing the description, optional title and duration, instrumental preference and songwriting instructions. Uses a JSON response schema when supported and returns the validated lyrics/style dictionary. Calls `POST /chat/completions`. |

The draft passed to `generate_songwriting()` requires a nonempty `description` and can include `title`, `duration` and an `instrumental` flag. Both generated fields are validated before the caller updates the Suno project. A completion that reaches the token limit raises an error.

Internal `_headers(api_key)` resolves Venice authentication and `_check_response(response)` parses HTTP failures for useful service diagnostics.

### Example — validate generated song text offline

```python
# Offline example
import json
from modules.venice_songwriting import parse_songwriting

candidate = json.dumps({
    "lyrics": "[Verse]\nMorning light\nCarry me home",
    "style": "Acoustic folk, 80 BPM, gentle piano.",
})
song = parse_songwriting(candidate)
assert song["lyrics"].startswith("[Verse]")
assert "80 BPM" in song["style"]
```

### Example — generate a custom Suno draft with Venice

The call uses paid Venice text inference. It prepares the draft only. Use the generation workflow in section 14 when ready to submit it to Suno.

```python
from modules.tts import get_venice_api_key
from modules.suno_music_project import DEFAULT_DRAFT
from modules.venice_songwriting import (
    fetch_songwriting_models, generate_songwriting,
)

api_key = get_venice_api_key()
models = fetch_songwriting_models(api_key)
model = models[0]
draft = {
    **DEFAULT_DRAFT,
    "description": "A hopeful acoustic song about starting over.",
    "title": "New Morning",
    "duration": 120,
}
song = generate_songwriting(api_key, model, draft)
draft.update(song)
draft["mode"] = "custom"
draft["venice_model"] = model.id
print(draft["lyrics"])
print(draft["style"])
```

## 16. Qt themes

Source file [modules/qt_theme.py](../modules/qt_theme.py).

`theme_palette(theme)` creates and returns a PySide6 `QPalette`. Supply `"dark"` for the dark appearance or `"light"` for the light appearance. The function also assigns disabled control colors and link, selection and tooltip colors. All 20 graphical applications use the shared palette.

After creating the File menu with `modules.qt_menus.add_quit_action`, call
`add_theme_menu(window, settings, default="dark", on_change=None)` to insert
the Light and Dark choices before Quit and restore the saved theme from the
app's `QSettings` object. The returned callable accepts a theme name, applies
the palette and updates the menu's selected action and stored preference.
The optional `on_change(theme)` callback runs after the palette changes so
custom-styled windows, rich-text documents and plot widgets can refresh
their colors. `theme_stylesheet(stylesheet, theme)` converts the existing dark
stylesheet colors to their light equivalents without changing layout rules.

### Example — use the shared palette

```python
# Offline example
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPalette
from modules.qt_theme import theme_palette

app = QApplication.instance() or QApplication([])
palette = theme_palette("dark")
app.setPalette(palette)
assert palette.color(QPalette.ColorRole.Window).name() == "#202124"
```

The theme preference is stored under `appearance/theme` in each app's own
settings. The integrated character view editor shares the Character Editor's
theme settings and updates both menus together. Audio timeline color changes
preserve waveform data, zoom, selection and playhead position, while the NLVE
timeline repaints with the selected palette.

### Keeping Qt windows on the active display

`modules.qt_window` provides shared geometry handling for every desktop entry
point. Call `fit_window_to_available_screen()` after building the interface and
restoring saved geometry. It bounds the size and position to the active
screen's available work area; pass `center=True` for a new, unsaved window. A
queued post-show pass measures native frame decorations, keeping Windows title
bars and borders inside the work area as well as the Qt client geometry.

```python
from modules.qt_window import fit_window_to_available_screen

self.build_layout()
self.restoreGeometry(saved_geometry)
fit_window_to_available_screen(self)
```

`available_screen_geometry(window, margin=16)` returns the same inset work-area
rectangle for tests or additional placement logic. Content whose minimum size
can exceed that rectangle should be placed in a resizable `QScrollArea`, with
primary actions kept outside the scrolled region when they must remain visible.

Story Writer initializes the cost label and activates the `story_tab` layout
before measuring `tabs`. Text to Speech measures its layout after creating
all four narration tabs. The `QScrollArea` caps the
preferred size, so each window substitutes the content widget's size hint for
the scroll area's hint. This preserves the
space Qt reserves for the menu bar. If the preferred height exceeds the
available height, the window adds the vertical scrollbar's preferred width
before fitting the window to the screen.

## 17. Integration, testing and maintenance

### Calling synchronous APIs from a desktop application

Create a worker that receives immutable request inputs or an isolated snapshot of its settings. Keep references to the worker until it finishes. Transfer results and errors to GUI-thread slots, and update the window's state through those slots. The `RequestWorker` and `ImageEditorWindow` methods in section 4 provide an implementation example for Venice image editing.

For local media operations, pass a cancellation event through the render pipeline. Update progress callbacks through a Qt signal when working off the event-loop thread. For an async Suno request in a dedicated worker, run the coroutine within that worker's Python event loop and relay state changes through signals.

### Combining Suno, image editing and video rendering

A music-based project can reuse the shared modules throughout the production pipeline.

1. Author a Suno draft with `generate_songwriting()` or locally supplied lyrics.
2. Record a generation with `MusicProject.new_generation()`.
3. Submit or resume it through `run_generation()`.
4. Import the completed soundtrack into a slideshow or video project.
5. Use the exported sung lyrics and `extract_vocals()` / `transcribe_words()` to produce timed subtitles.
6. Build the scene or slideshow plan. Generate missing stills or supply local images.
7. Render video and apply the soundtrack and subtitle offset using the appropriate project workflow.

The numbered generation exports in `metadata/` omit section tags and instructions. Apply `subtitle_lyrics()` to library exports in `text/` before aligning them. Use the project's import helpers to carry audio and images into its resource folders. See the [music-video workflow](MUSIC_VIDEO_WORKFLOW.md) for the broader production sequence.

### Tests and development commands

The repository includes unit and regression tests using Python's standard `unittest` runner. Run them from the repository root after installing dependencies.

```bash
python -m unittest discover -s tests -p test_image_edit.py -v
python -m unittest discover -s tests -p test_music_video.py -v
python -m unittest discover -s tests -p test_video_project.py -v
python -m unittest discover -s tests -p test_slideshow_project.py -v
python -m unittest discover -s tests -p test_suno_music_project.py -v
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

The offscreen Qt platform allows GUI tests to run without a visible display. Media tests require the appropriate local FFmpeg tools. Test suites can mock external service calls to verify payload construction, failures, retries and output handling without incurring inference charges.

| Test module | Principal coverage |
| --- | --- |
| [test_character_editor.py](../tests/test_character_editor.py) | Three-view requests, partial generation recovery, scoped character persistence, conflict handling, theme settings and GUI image editing. |
| [test_image_edit.py](../tests/test_image_edit.py) | Model pricing, image request payloads, sequential revision handling and preservation after a failed request. |
| [test_music_video.py](../tests/test_music_video.py) | Paths, lyric timing, subtitle validation, vocal transcription recovery, cancellation and local rendering. |
| [test_video_project.py](../tests/test_video_project.py) | Project and scene helpers, file organization and character library behavior. |
| [test_video_project_image_to_video.py](../tests/test_video_project_image_to_video.py) | Image-to-video scene recurrence, opening image caching and resume behavior. |
| [test_project_wizard.py](../tests/test_project_wizard.py) | Offscreen Qt project creation, opening and renderer/media settings. |
| [test_qt_window.py](../tests/test_qt_window.py) | Oversized and off-screen geometry, centered startup placement and preservation of valid saved geometry. |
| [test_slideshow_project.py](../tests/test_slideshow_project.py) | Slideshow timeline, project resources, cached stills and local rendering. |
| [test_suno_guitar_drums.py](../tests/test_suno_guitar_drums.py) | Guitar import, resumable cover and stem extraction, credit approval, and WAV alignment with mocked Suno responses. |
| [test_suno_music_project.py](../tests/test_suno_music_project.py) | Draft validation, music project persistence, lyrics export, songwriting, cover embedding and resumable Suno generation. |

### Example — mock an image-edit API request

```python
# Offline example
from io import BytesIO
from unittest.mock import Mock, patch
from PIL import Image
from modules.image_edit import EditImage, edit_image

buffer = BytesIO()
Image.new("RGB", (128, 128), "green").save(buffer, format="PNG")
original = EditImage.from_bytes(buffer.getvalue())
with patch("modules.image_edit.requests.post",
           return_value=Mock(ok=True, content=original.data)) as post:
    edited = edit_image(original, "Change the garden", api_key="test")
    assert edited.format == "PNG"
    assert post.call_args.args[0].endswith("/image/edit")
    assert post.call_args.kwargs["json"]["prompt"] == "Change the garden"
```

### Maintaining this reference

When a shared module changes, update its API signatures, option defaults, record structure, side effects and relevant examples in this manual. Prefer using the existing helpers from the appropriate module when integrating a new tool. Keep module docstrings and public class and function docstrings in sync so `pydoc` remains useful alongside this manual.

For interactive operation, refer to the [repository README](../README.md) and the individual desktop user manuals in this directory.


## 18. Audio post-processing

[modules/audio_post_processing.py](../modules/audio_post_processing.py) provides
the local, non-destructive multirecording mixing pipeline for recorded and generated
audio. The shared `music_video.run_cancellable` helper executes both Demucs and
FFmpeg. NumPy scans the mixed floating-point PCM in bounded chunks to identify
the peak before conversion to a 24-bit WAV.

### Models and settings

- `STEM_MODELS` maps Demucs model names to the expected lowercase stems. The
  four-stem `htdemucs` model estimates vocals, drums, bass and other; the six-stem
  `htdemucs_6s` model also estimates guitar and piano.
- `SAMPLE_RATE` is 44100 Hz and `MAX_PEAK` is 0.95 of full scale.
- `GRAPHIC_EQ_FREQUENCIES` defines the ten graphic EQ band centers in Hz
  (31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000 and 16000).
  `GRAPHIC_EQ_GAIN_LIMIT` is 18 dB in either direction.
- `TrackSettings(gain=0, pan=0, mute=False, solo=False, noise_reduction=0,
  low_eq=0, mid_eq=0, high_eq=0, highpass=0, lowpass=22050, compression=False,
  graphic_eq=(0,)*10, graphic_eq_bypass=False)`
  is an immutable, validated set of effects. Gain is −60 to +24 dB, pan is −100
  (left) to +100 (right), noise reduction is 0–30 dB, and EQ gains are −18 to
  +18 dB. Cutoffs are in Hz. High-pass 0 and low-pass 22050 bypass those filters.
  `graphic_eq` contains ten integer gains in `GRAPHIC_EQ_FREQUENCIES` order.
  JSON arrays are converted to tuples. Set `graphic_eq_bypass=True` to bypass
  the ten peaking filters while retaining the gains. Absent graphic EQ fields
  in older project files default to flat bands with bypass disabled.
- `AudioTrack(name, path, settings=TrackSettings(), recording_id="original")` describes an immutable
  source track, with a `Path` pointing to the WAV and a recording association. Use
  `dataclasses.replace(track, settings=...)` to update controls.
- `AudioRecording(id, name, path, model=None, original_path=None)` identifies a
  copied recording, optional original-format file and its current Demucs model.
  Its `lane_name` is the stable source lane name and `stem_name(stem)` returns
  the recording-qualified stem name (`Original` and unqualified primary stem
  names remain compatible with older projects).
- `AudioProject(root, source, tracks, model="htdemucs", master_gain=0, timeline=AudioTimeline(), recordings=[])` contains
  the project folder, primary WAV, recordings, mixer tracks, timeline history and master gain (−60 to
  +24 dB). Its `project_file` property returns `root / "project.json"`.
  `source_frames` returns the primary recording duration in 44.1 kHz frames.
  `recording_list` returns every retained recording, including undone imports.
  `recording(recording_id)` looks up a recording. `active_recordings` and
  `mixer_tracks` return currently applied recordings and their mixer lanes.
  `timeline_tracks` includes grouped source references and active mixer lanes.
  `save()` atomically writes version 3 JSON with relative paths, recording
  associations, mixer settings and timeline history. `AudioProject.load(project_file)`
  accepts versions 1, 2 and 3, deriving the primary recording for old projects.
  Referenced audio files must exist within the project directory.

### Graphic EQ presets

[modules/audio_eq_presets.py](../modules/audio_eq_presets.py) defines
`BUILTIN_EQ_PRESETS`, a mapping from preset names to ten integer gains in
`GRAPHIC_EQ_FREQUENCIES` order. The names are Flat, Vocals, Drums, Bass,
Guitar, Piano, Spoken Voice and Full Mix.

`EQPresetLibrary(settings=None)` uses the Qt user settings namespace
`VeniceAI/AudioPostProcessing` by default. An optional `QSettings` instance
can provide an alternate preference store, for example in tests. Custom
preset names are trimmed, case-insensitive and stored under individual
`graphic_eq_presets/` keys, separate from project JSON.

| Method | Behavior |
| --- | --- |
| `custom_presets()` | Returns a sorted mapping of custom names to validated immutable ten-band gain tuples. |
| `save(name, gains, *, overwrite=False)` | Saves a named custom curve and returns its normalized display name. Raises `ValueError` for empty names, invalid gains, built-in names or unconfirmed replacement. |
| `delete(name)` | Removes an existing custom preset. Raises `ValueError` for built-ins or missing custom names. |

Preference access failures raise `OSError`. Applying a preset amounts to
replacing `TrackSettings.graphic_eq` with its gain tuple. Projects persist the
actual gain values and can be reopened without access to the original custom
preset library. The Qt equalizer dropdown selects a matching curve when tracks
change and sends preset updates through the live EQ change handler.

### Non-destructive timeline

[modules/audio_timeline.py](../modules/audio_timeline.py) defines the edit model
and disk-backed waveform preparation. All time ranges are integer frames at
`SAMPLE_RATE` and use an inclusive start and exclusive end. A
`TimelineEdit(kind, start, end, track=None, recording=None, origin=None)` is
an immutable operation with optional track-name or recording-ID scope. Editing
kinds are `silence`, `split` (equal start and end), `cut` (all tracks only),
`trim`, `fade_in` and `fade_out`. Global cut and trim change the shared
timeline duration. Scoped trim silences the samples outside the selection.
Placement kinds `import` and `move` identify the recording and its destination
span. `move` also carries the previous start frame in `origin`. Placement
can extend the shared timeline. A recording import enters the history at the
time of the operation, so earlier edits do not process the newly imported file.

`AudioTimeline(edits=(), cursor=0)` stores the immutable operation sequence
and the applied-operation count. `active` returns the applied prefix.
`append(edit, source_frames)` validates the operation, returns a new history
and discards superseded redo entries. `undo()` and `redo()` return histories
with adjusted cursors. `length(source_frames)` returns the edited duration,
`validate(source_frames)` validates the complete history, and
`split_points(name, source_frames, recording="original")` returns current split and placement boundaries
for a track. `changes_audio(name, recording="original")` reports whether an active edit
affects that lane's samples or timeline. `recording_bounds(recording, source_frames)`
returns the surviving recording's current span or None for an unapplied import.
`move_recording(recording, position, source_frames)` returns a history with
that recording and its stems moved to the requested frame. The project JSON stores the history and cursor under
`timeline`.

`source_frame_count(path)` probes source duration.
`materialize_audio(source, output, timeline, name, source_frames,
cancel_event=None, filters=None, *, recording="original")` decodes stereo floating-point PCM,
applies optional FFmpeg filters before edits, and writes the edited PCM in
the scratch file at `output`. `waveform_data(path, cancel_event=None,
block_size=256)` produces a `WaveformData` object with a file-backed stereo
PCM source, frame count and independent left and right peak envelopes.
Its `view(start, end, target=1500, *, channel=None)`
returns NumPy arrays of seconds and peak amplitudes for the requested frame
range, sampling the PCM at fine zoom levels. Choose channel 0 (left), 1
(right), or None for a combined envelope.

### Processing functions

| Function | Result and behavior |
| --- | --- |
| `create_project(source, parent, cancel_event=None, *, additional_sources=())` | Creates a uniquely named project from one or more supported audio files, placed at zero. Saves JSON and returns an `AudioProject`. WAVs are copied and other supported formats are retained and decoded to a stereo WAV. |
| `import_recordings(project, sources, position, cancel_event=None)` | Copies and imports a batch of audio files at an absolute 44.1 kHz timeline frame, saves atomically, and returns an updated project. Each import has a separate history operation. |
| `separate_project(project, model, cancel_event=None, *, recording_id="original")` | Invokes local Demucs for the selected recording only, replaces its mixer lanes with the new stem set and returns a saved project. Other recording groups, history and matching mixer settings are retained. |
| `active_tracks(tracks)` | Returns the tracks included in a mix. Solo restricts the mix to soloed tracks; mute takes precedence. |
| `track_filters(settings)` | Returns the FFmpeg stereo filter chain, including resampling, optional frequency cutoffs, FFT denoising, three-band EQ, nonzero graphic EQ peaking filters (unless bypassed), compression, gain and balance. |
| `graphic_eq_filters(settings, *, include_flat=False)` | Returns FFmpeg peaking filter argument strings. Include flat bands when constructing a live graph so every band can be adjusted. |
| `after_graphic_eq_filters(settings)` | Returns FFmpeg filter expressions for compression, gain and stereo balance. |
| `prepare_playback(project, parent, cancel_event=None, *, track=None, frame_range=None, enhancements=True)` | Creates a temporary `PlaybackAudio` containing disk-backed, stereo float PCM lanes. Preparatory filters and timeline edits are applied before the live graph. Pass a track for individual preview, or omit it for the audible mix. A frame range restricts the preview; false enhancements prepare a source reference. |
| `render_mix(project, output, cancel_event=None, *, frame_range=None)` | Renders audible edited tracks and master gain to a peak-protected stereo 24-bit WAV at 44.1 kHz. An optional frame range limits the output to a selection. Returns the output `Path`. Requires at least one audible track. |
| `render_track(track, output, cancel_event=None, *, project=None, frame_range=None, enhancements=True)` | Renders the individual track irrespective of mute or solo. Pass the project to include its timeline, and optionally a frame range to export a selection. Set enhancements to False for the source reference. Returns the output `Path`. |
| `export_stems(project, parent, cancel_event=None)` | Creates a uniquely named folder under an existing parent and exports every track separately; returns the folder `Path`. |
| `build_waveforms(project, directory, cancel_event=None, *, previous=None)` | Returns the original frame count and a mapping of lane names to waveform data for the edited timeline. The caller owns the scratch directory and may supply previous data to reuse unchanged lanes. |

The project-level export functions reject destinations inside the raw audio
folder. A render writes intermediates in a temporary directory and publishes
the resulting WAV only after successful completion. Peak protection attenuates
the complete render only if its sample peak exceeds 0.95. Cancel events raise
`music_video.OperationCancelled`; failed extractions and stem exports remove
their partial directories. Demucs first use may access its model repository.

### Live preview and spectrum

`PlaybackTrack(name, path, frames, settings)` describes prepared float PCM and
its effect settings. `PlaybackAudio(directory, tracks, start, end,
master_gain, enhancements)` contains the scratch directory, prepared lanes,
playable frame interval and master gain. Its `frames` property returns the
interval length. The caller owns the scratch directory until handing it to the
player.

[modules/audio_playback.py](../modules/audio_playback.py) uses PyAV 16 or later
to construct continuous FFmpeg filter graphs. `PlaybackMixer(preview)` mixes
the prepared lanes in float stereo. `read(start, count, *, loop=False)` reads and processes
`count` frames starting at the absolute PCM frame `start`, wrapping at the preview
interval when looping. `update_eq(name, settings)`
changes a lane's peaking gains through FFmpeg runtime commands. `reset()` clears
filter history at seeks or preview restarts while retaining the current gains.
Live output uses block peak protection followed by a gradual gain recovery;
exports retain full-render peak protection and source-side filter ordering.

`AudioPreviewPlayer(parent=None)` owns playback and scratch files. It uses a
small Qt `QAudioSink` buffer to apply the current EQ to successive blocks as they
are queued. Call `load(preview)` to transfer ownership of a `PlaybackAudio`, then
`play()`, `pause()`, `stop()`, `seek(position)` or `set_loop(loop)` for transport.
`position` and `frames` are relative to the playable interval and measured in
44.1 kHz frames. `playing` indicates active playback. `set_volume(volume)` adjusts
the output device from 0 to 1 and `update_eq(name, settings)` forwards band changes.
`clear()` releases the prepared preview and removes its scratch directory.
`positionChanged(int)`, `playingChanged(bool)`, `samplesReady(object)` and
`errorOccurred(str)` report playback progress, state, stereo PCM and failures.

[modules/audio_spectrum_gui.py](../modules/audio_spectrum_gui.py) provides
`spectrum_db(samples, sample_rate=SAMPLE_RATE)`, which accepts a stereo frame
array and returns FFT frequency and combined stereo amplitude arrays in Hz and
dBFS. `PlaybackSpectrum(parent=None)` displays an 8192-frame Hann-windowed FFT
at up to 20 updates per second with a logarithmic frequency axis. Connect
`samplesReady` to `append_samples(samples)` and call `reset()` at transport
discontinuities to clear old samples.

### Example — remix an existing WAV

```python
from dataclasses import replace
from pathlib import Path
from modules.audio_post_processing import (
    TrackSettings, create_project, import_recordings, separate_project, render_mix, export_stems,
)
from modules.audio_timeline import TimelineEdit, SAMPLE_RATE

project = create_project("demo.wav", Path("."))
project = separate_project(project, "htdemucs")
vocals = project.tracks[0]
project.tracks[0] = replace(vocals, settings=TrackSettings(
    gain=3, noise_reduction=6, highpass=80, mid_eq=2, compression=True,
    graphic_eq=(-3, -2, 0, 0, 0, 1, 2, 1, 0, 0),
))
project.master_gain = -2
project.timeline = project.timeline.append(
    TimelineEdit("silence", 0, SAMPLE_RATE, "Vocals"), project.source_frames
)
project = import_recordings(project, ["backing.flac"], 2 * SAMPLE_RATE)
backing = project.active_recordings[-1]
project.timeline = project.timeline.move_recording(backing.id, 3 * SAMPLE_RATE, project.source_frames)
project = separate_project(project, "htdemucs", recording_id=backing.id)
project.save()
render_mix(project, project.root / "remix.wav")
export_stems(project, project.root)
```

### Qt integration

[modules/audio_post_processing_gui.py](../modules/audio_post_processing_gui.py)
defines `AudioWorker(operation, parent=None)`, a QThread whose operation
receives a cancel event. `succeeded(object)` returns the operation result and
`failed(str)` reports errors; `cancel()` sets the event. The
`AudioPostProcessingWindow()` coordinates recording imports and placement, per-recording
stem extraction, waveform workers, mixer controls, the graphic equalizer tab,
timeline edits and `AudioPreviewPlayer`. Graphic EQ controls select the same
mixer track, update its immutable `TrackSettings` through the normal mixer
change handler and pass new band gains to the playing preview.
The File menu actions share the window's existing new, open and save handlers
and their enabled states. Quit uses the window's normal close event. The Help
menu opens the About dialog with the author credit.
`AudioTimelineWidget(parent=None)` in
[modules/audio_timeline_gui.py](../modules/audio_timeline_gui.py) uses PyQtGraph
for grouped stereo waveforms, synchronized zoom, playhead and selection overlays. Its
`set_waveforms(project, source_frames, data, visible_range=None)` displays
the prepared lanes, while `set_cursor(frame)` and `set_selection(selection)`
update the timeline. Signals report seeks, track selection and mute/solo,
editing commands, undo/redo, and selection playback/export. The window's
`closeEvent(event)`
requests cancellation for a pending job and checks for unsaved project edits.
`main()` starts the desktop application.

The [Audio Post-Processing user manual](venice-ai-audio-post-processing-user-manual.md)
covers the complete interactive workflow. The regression tests use synthetic
WAV fixtures and mocked Demucs output, with actual FFmpeg filtering, mixing and
export.

## 19. Non-linear video editing

Source files [modules/video_editor.py](../modules/video_editor.py) and
[modules/video_editor_gui.py](../modules/video_editor_gui.py).

The headless editor module stores all clip positions and source intervals
as integer frames at `FPS = 30`. `seconds_to_frames(seconds)` validates a
nonnegative finite time and rounds it to the nearest frame. FFmpeg renders
the picture in segments, then concatenates those segments, mixes audio
at 48 kHz, and burns subtitles using the shared `music_video` helpers.
There are no service calls.

### Data model

- `Asset(path, kind, frames=0, video_stream=None, audio_stream=None, channels=0, id=...)`
  is a frozen record for a source file. `kind` is `"video"`, `"still"` or
  `"audio"`. `frames` is the usable source length for timed media. Stream
  indices refer to FFprobe stream indices. `name` is the source filename.
  Use `probe_asset(path) -> Asset` to inspect and validate a local file.
- `Track(kind, name, enabled=True, id=..., gain_db=0.0, balance=0.0)` is a
  frozen lane record. Supported kinds are `"video"`, `"still"`, `"audio"`
  and `"subtitle"`. Track order controls visual priority. Gain and stereo
  balance apply to video and audio lanes (−60 to +12 dB, −100 to +100%).
  `track_channel_gains(track)` returns the left/right linear multipliers.
- `Clip(track_id, start, duration, asset_id="", source_in=0, text="", color="#171f30", effect="None", gain_db=0.0, use_audio=True, id=..., fade_in_frames=0, fade_out_frames=0, reverb_mix=0.0, reverb_decay=1.2)`
  is a frozen clip record. `end` is the exclusive timeline end. An empty
  `asset_id` indicates a generated color, title or subtitle depending on the
  track kind and text. `EFFECTS` maps supported effect names to FFmpeg
  filters. `use_audio` controls source sound from a timed asset. Fades are
  nonnegative whole frames bounded by the clip duration; reverb mix is
  0–100 percent and decay is 0.1–5 seconds. Audio effects require a source
  audio stream and are bypassed if `use_audio` is false. Version 1 documents
  lacking the new fields load with neutral defaults.
- `VideoEditorProject(assets=..., tracks=..., clips=..., width=1920, height=1080)`
  contains the media bin, ordered tracks, placed clips and render dimensions.
  Its `duration` property returns the maximum exclusive clip end.

All record IDs default to unique UUID strings. The project methods are:

| Method | Behavior |
| --- | --- |
| `asset(asset_id)`, `track(track_id)`, `clip(clip_id)` | Look up records by ID. Asset and clip lookups return `None` if absent. Track lookup raises `StopIteration` for an unknown ID. |
| `clip_name(clip)`, `track_end(track_id)` | Return the display label or the end of a track in frames. |
| `add_asset(asset) -> Asset` | Register a source; reuse an existing entry with the same path. |
| `add_track(kind, name) -> Track` | Create a lane above the existing lanes of that media type. |
| `put_clip(clip)` | Insert or replace by clip ID, rejecting incompatible lanes, out-of-source trims, invalid properties and same-lane overlaps. |
| `split(clip_id, frame) -> Clip` | Divide an interior clip interval, returning the new right-hand clip. |
| `ripple_cut(start, end)` | Remove a half-open frame interval from all tracks, preserving the source offsets of surviving pieces and shifting subsequent clips. |
| `import_subtitles(path, track_id, offset=0)` | Parse a UTF-8 SRT and insert its cues at the requested frame offset. The operation rolls back if any cue conflicts. |
| `validate()` | Validate dimensions, IDs, track types, source trims and non-overlapping lane intervals. |
| `save(path, *, new=False)`, `load(path) -> VideoEditorProject` | Atomically save and read a version 1 `venice-nlve` JSON project. Source paths inside the project directory are stored relative to it. |

### Local rendering

`render_project(project, output, cancel=None, progress=None, *, preview=False) -> Path`
validates the timeline and exports an MP4 to the destination. It requires
FFmpeg with libx264 and libass. Disabled tracks do not contribute picture,
audio or text. Picture gaps render black, audio gaps are silent, and the
highest active visual lane determines the picture. Audio from video and
audio clips is converted to stereo and mixed with a peak limiter. Subtitles
from active tracks combine into timed cues.

Set `preview=True` to produce a smaller composition MP4 using quicker encoder
settings. `preview_size(project)` returns the even, aspect-preserving dimensions
within 640 × 360. `audio_mix_inputs(project, clips, *, silence_input, limit, apply_track_mix=True, ffmpeg=None)`
returns additional FFmpeg inputs and a sample-aligned stereo filter graph.
It applies convolution reverb with a deterministic decaying room impulse,
then fades and clip gain, then track gain and balance, before the mix.
Pass `apply_track_mix=False` to prepare audio for live faders. `limit=True`
enables the final-mix limiter. The optional FFmpeg executable selects
convolution-filter options for the installed build. Pass a `threading.Event` to cancel with
`OperationCancelled`, and a callable receiving a status string for progress
updates. Export publishes atomically from a temporary file only after
successful completion.

```python
from modules.video_editor import Clip, VideoEditorProject, probe_asset, render_project

project = VideoEditorProject(width=1280, height=720)
video = project.add_asset(probe_asset("scene.mp4"))
audio = project.add_asset(probe_asset("music.wav"))
subtitle_track, video_track, still_track, audio_track, _ = project.tracks

project.put_clip(Clip(still_track.id, 0, 90, text="My film", color="#25405d"))
project.put_clip(Clip(video_track.id, 90, video.frames, video.id))
project.put_clip(Clip(audio_track.id, 0, min(audio.frames, project.duration), audio.id))
project.put_clip(Clip(subtitle_track.id, 90, min(60, video.frames), text="Opening scene"))
project.save("film.nlve.json")
render_project(project, "film.mp4")
```

### Qt workspace

`VideoEditorWindow` is the standalone `QMainWindow` with a media bin,
program preview, track controls, and clip properties. It commits edits
through validated project copies for session undo and redo. `TimelineWidget`
draws the track ruler, clip rectangles and playhead. Its
`selection_changed(clip_id, track_id)`, `seek_requested(frame)`,
`move_requested(clip_id, track_id, start)`, `edit_requested(clip_id)`,
`track_toggle_requested(track_id)`, and `track_solo_requested(track_id)`
signals request operations from the window. `refresh(project, clip_id,
track_id, playhead, solo_track="")` updates the painted state and `set_zoom(scale)` sets
horizontal pixels per second.

`ClipDialog(project, kinds, playhead, selected_track, *, asset=None,
clip=None, generated="", parent=None)` edits clip properties. A successful
dialog provides the validated `result_clip`, including audio fades and reverb.
`MixerChannel(track, parent=None)` provides volume and balance sliders and
spin boxes, emitting `mix_changed(track_id, gain_db, balance)`.
`set_track(track)` refreshes saved values without emitting an edit. The
Audio Mixer dock keeps these controls available during playback. `RenderWorker(project, output,
preview, parent=None)` is a cancellable QThread with a `progress(str)`
signal, a cancellation event, and `result` or `error` on completion.
`PreviewScreen.show_frame(frame)` presents a Pillow RGB image with its
aspect ratio preserved; `clear_frame(message)` resets the display.
`RenderWorker` returns a `TrackPreview` when preparing an interactive
preview and a `Path` for final MP4 rendering. `main()` starts the Qt application.

### Live track preview

[modules/video_editor_preview.py](../modules/video_editor_preview.py) uses
PyAV, Pillow, NumPy and Qt's QAudioSink for interactive playback.

- `prepare_track_preview(project, directory, cancel=None, progress=None)`
  prepares a `TrackPreview` with picture proxies, caption masks and
  sample-aligned stereo float PCM for all available lanes. The destination
  directory must not already exist. It is removed on cancellation or error.
- `TrackPreview.reusable_for(project)` allows enable-state, track gain and balance, name and track order changes
  while media, clips, track IDs and output dimensions match.
- `active_track_ids(project, solo_track="")` selects enabled lanes or the
  single temporarily soloed lane, including a disabled lane.
- `PreviewPictureReader.frame(project, position, active)` decodes the highest
  active picture and stacks enabled caption overlays in track order. Call
  `close()` to release the decoder.
- `PreviewAudioMixer.read(start, count, active)` returns a peak-protected
  stereo float block at 48 kHz for the selected audio lanes.
  `update_tracks(project)` updates live channel gain and balance;
  `reset()` clears limiter history.
- `LivePreviewPlayer.load(prepared, project, position, solo_track="")`
  takes ownership of the prepared media and silently displays the requested
  frame. `play()`, `pause()`, `seek(frame)`, `clear()` control transport
  and release resources. `update_tracks(project, solo_track="")` switches
  picture, captions, track faders and subsequent audio blocks without restarting the
  playhead. `frameReady(object)`, `positionChanged(int)`,
  `playingChanged(bool)`, `errorOccurred(str)` and `warningOccurred(str)`
  provide UI updates. Solo is a window-session state and is excluded from saved
  project files and the final renderer.

See the [Non-linear Video Editor user manual](venice-ai-nlve-user-manual.md)
for the normal interactive workflow.

## 20. Production projects

`modules.production_project` stores a version 1 `venice-production` manifest
named `project.venice-suite.json`. It indexes native Audio Post-Processing
projects, copied generation lyrics and versioned mix WAVs. Paths in the manifest
are relative to the production root. Each mix has a native NLVE timeline in that
root so the existing NLVE serializer writes relative asset paths. Publishing
uses a lock with a fresh manifest read to preserve concurrent updates.

| Interface | Behavior |
| --- | --- |
| `read_suno_takes(file) -> list[SunoTake]` | Read a Suno manifest without editing it. Each take has the Suno clip ID, generation number, take number, title, local audio path, and matching untimed lyrics. |
| `ProductionProject.create(parent, name)`, `ProductionProject.load(file)` | Create a production in a new or shared folder or read and validate an existing manifest. `takes` and `mixes` expose the saved records. |
| `import_take(source, cancel=None) -> ProductionTake` | Copy a downloaded `SunoTake` into an editable native audio project and save any lyrics. |
| `audio_document(take) -> Path`, `lyrics_text(take) -> str` | Resolve a saved take's native document and read the copied lyrics. |
| `publish_mix(take_id, cancel=None) -> ProductionMix` | Render the saved audio project and append a numbered WAV revision with a stable ID. |
| `timeline_path(mix) -> Path` | Resolve the cut path for a published mix without creating a file. |
| `timeline_options(mix)` | Return NLVE argument pairs for the production root and any take lyrics. |
| `timeline_document(mix_id) -> Path` | Resolve or create an NLVE document seeded with that WAV at frame zero. |
| `import_editor_media(root, source, *, kind=None) -> Asset` | Probe media, optionally enforce its type for relinking, and copy external sources into the production. |
| `owned_path(root, relative) -> Path` | Resolve a path inside the production boundary, rejecting absolute paths, traversal and links that escape it. |

The optional cancellation argument is a `threading.Event`. The production
window runs audio imports and mix publications off the Qt event loop.

```python
from modules.production_project import ProductionProject, read_suno_takes
from modules.video_editor import VideoEditorProject, render_project

project = ProductionProject.create("/path/to/parent", "Northern Lights Film")
downloaded = read_suno_takes("/path/to/Northern-Lights.suno-music-project.json")
take = project.import_take(downloaded[0])
audio_file = project.audio_document(take)  # Open in Audio Post-Processing to edit.
mix = project.publish_mix(take.id)
document = project.timeline_document(mix.id)
timeline = VideoEditorProject.load(document)
# Add and save visuals and caption clips in NLVE, or render the audio over black.
render_project(timeline, project.root / "exports" / "preview.mp4")
```

The desktop entry point is `python venice-ai-production.py [production-manifest]`.
`AudioPostProcessingWindow(project_path=None)` and
`VideoEditorWindow(project_path=None, *, production_root=None, lyrics_path=None)`
can open native
documents on startup. The NLVE entry point accepts a native timeline path and
`--production-root` for production-managed imports and `--lyrics` for the
optional production lyrics file. See
the [Production Project user manual](venice-ai-production-user-manual.md).

## 21. Image to Text

Import the synchronous service functions from
[modules.image_to_text](../modules/image_to_text.py). They are usable without
Qt. For a desktop interface, use
`modules.image_to_text_gui.ImageToTextWindow()` with a running `QApplication`.
`open_image(path, *, remember_source=True)` loads and previews the source, resets the previous
description, and persists the directory in `QSettings("VeniceAI", "ImageToText")`
under `paths/input` when `remember_source` is true. Invalid images raise an error without replacing the open
image or its saved directory. Standalone HTML exports start in `output_directory("html")`.
The main preview accepts a single local PNG, JPEG, or WebP file from Qt drag and
drop while a project is open and idle. The drop handler uses `open_image(path)`
and a copy drop action. The project saves its own image copy after a
successful description.
The desktop prompt library stores each custom prompt under `prompts/custom/`
in the same settings, using the hexadecimal encoding of the case-folded
UTF-8 name as its key. Each value is a map containing the display `name` and
the full multiline `text`. Prompt names are unique regardless of case.
The description display font is stored under `appearance/description_font`
as a `QFont.toString()` value. The GUI restores it to the main, history, and
directory catalog description widgets and updates them through Settings → Description Font.

The Describe tab keeps the source in `response` and displays the report in
`highlighted_response` when `highlight_checkbox` is checked.
The `frequency_checkbox` controls counts in the preview,
project history, and HTML exports. Both checkboxes start checked. The raw
Markdown remains available through **Copy Text** and in the manifest.
Both installers include `modules/sample-patterns.json` beside the Python
modules. The two windows use `modules.dictionary_menu.DictionaryMenu(window, *, project_selection=False)`
to select a shared dictionary. The menu exposes compiled `groups` and emits
`changed` after a selection or library change. A Qt file watcher refreshes
other open windows when the manifest is replaced.

Text Colorizer passes `project_selection=True` and calls
`menu.set_project_dictionary(identifier)` with a saved UUID or `None` to
start with the shared choice. Selecting an existing dictionary in this mode
changes the project selection. A missing UUID leaves `menu.active` unset
until the user selects a replacement.

`modules.dictionary_library.DictionaryLibrary(directory=None)` manages
`manifest.json` under `~/.local/share/venice-ai-tools/dictionaries/`, using
an absolute `XDG_DATA_HOME` in place of `~/.local/share` when configured.
The version 1 manifest contains `active_uuid` and a `dictionaries` list of
`DictionaryEntry(name, uuid, path, comment)` records. Each path points to
a managed `<uuid>.json` file. The menu imports a valid custom path from the
old `paths/highlight_dictionary` preference and clears it after migration.

| Library API | Behavior |
| --- | --- |
| `library.snapshot()` | Return the entries and selected entry. Initialize the library with the protected sample on first use. |
| `library.store(name, comment, text, *, identifier=None)` | Validate the JSON text and save a new dictionary or edit the specified UUID. New entries become active. Return the saved entry. |
| `library.select(identifier)` | Select the dictionary by UUID for both applications. |
| `library.delete(identifier)` | Remove a custom dictionary and select the sample if the deleted entry was active. |

`modules.dictionary_editor.DictionaryEditor(parent, name, comment, config=None)`
adapts the text-analysis-tool Word List Editor as a modal Qt dialog. The menu
passes a draft configuration and saves it only after acceptance. The editor
uses `pattern_expression(pattern)` to display whole-word objects as escaped
regular expressions and retains untouched objects in the draft. **Validate**
checks every group, including duplicate expressions across groups. The live
test compiles the selected pattern with its group style and uses the story
renderer to highlight matching ranges in the sample text.

The local [colorizer](../modules/colorizer.py) and
[Markdown converter](../modules/markdown_converter.py) adapt the in-memory
functions from text-analysis-tool. The preview uses the existing
`html_text_extractor.extract_text_from_html` function. To generate a report
without Qt or a Venice request, use the following code.

```python
from modules.colorizer import DEFAULT_DICTIONARY, colorize_markdown, load_config

groups = load_config(DEFAULT_DICTIONARY)
report = colorize_markdown("The **color** of the sky changes.", groups)
html_document = report["html"]
counts = report["frequency_rows"]
```

`load_config(config_file)` reads a UTF-8 JSON path and passes the decoded
object to `compile_config(config)`. Both return compiled groups
sorted by pattern length. Each group contains its name, label, style, CSS
class, pattern list, sort length and original index. Invalid configurations
raise `ValueError` and file errors raise `OSError`.
`markdown_converter.markdown_body(markdown_text)` returns an HTML fragment
using Markdown's `extra` and `sane_lists` extensions.
`markdown_converter.markdown_to_html(markdown_text, title="Document")`
wraps that fragment in a standalone HTML document.
`colorize_markdown(markdown_text, groups, font_family=None, font_size=None, *, include_frequencies=True)`
uses an empty HTML title for extraction and passes the normalized text to
`colorize_text(title, text, groups, font_family=None, font_size=None, *, include_frequencies=True, background="light")`.
Both return a dictionary with a complete CSS-styled HTML string and a list
of frequency rows containing `found_text`, `group_name`, `group_label` and
`count`. Font sizes are in points. With `include_frequencies=False`, both
skip counting and return an empty frequency list with no table in the HTML.
`story_html(markdown_text, *, groups=None, include_frequencies=True, font_family=None, font_size=None)`
returns the standalone HTML document. It loads the bundled dictionary when
`groups` is omitted. The colorizer escapes extracted text before inserting
highlight spans, so a response cannot inject its own HTML into the export.

`find_matches(text, groups)` returns non-overlapping matches in text order.
Each match includes start and end offsets, text, group, pattern, indices,
match length and discovery order. `highlighted_text(text, matches)` escapes
the text and wraps matches in spans. `frequency_rows(matches)` groups matches
by case-insensitive text and group. `frequency_table(rows)` renders the
counts as HTML. `style_rules(groups)` returns CSS for each group.
`render_html(title, text, groups, matches, rows, font_family=None, font_size=None, *, background="light")`
combines these components into a document. Pass `rows=None` to omit the
frequency section. Both functions accept `background="dark"` for light text
on a dark page and table. `css_class_name(group_name, index)`
produces a unique class for each group, `css_bool(value)` converts style
flags to Booleans and `css_font_family(font_family)` escapes a CSS font name.

The optional [modules.image_to_text_project](../modules/image_to_text_project.py)
project API uses a version 1 `project.venice-image-to-text-project.json` manifest
in a named directory created beneath the suite project directory. The name
entered in the New Project dialog becomes the project name, and
`images/` and `html/` contain numbered project-named assets. Older manifests use `descriptions/`. New images
use the filename `<project>-<image number>-r01.<extension>` and story exports
use `<project>-<description number>.html`. Existing image paths without the
revision suffix remain valid. The manifest
stores image numbers, original filenames, SHA-256 digests and relative paths,
plus description numbers, image references, prompts, model IDs, token limits,
`ImageDescription` values and exported story paths (which may be empty in older projects). The entire directory
can be relocated without changing its links. Project writes use a lock and an
atomic JSON update. For a new description generated in **Describe**, the app
saves a copy of the exact image bytes, the numbered UTF-8 HTML story and
the description record. The source stays in its original location.

The optional `settings` object in the version 1 manifest contains the current
`ProjectSettings(model, max_tokens, prompt, model_name="")`. The GUI initializes
these settings when creating a project, saves them explicitly through Save Project,
and records the request settings after a successful description. For older
manifests without `settings`, the last generated description supplies the values
when available.

| Project API | Behavior |
| --- | --- |
| `ImageToTextProject.create(directory, name=None, *, settings=None)` | Create or reuse the named project folder beneath an existing parent and add the manifest and missing resource directories. With `name=None`, initialize the supplied existing directory. Existing projects are protected from replacement. |
| `ImageToTextProject.load(directory)` | Load and validate the manifest and internal file references. |
| `project.save(settings=None, *, render_story=story_html)` | Atomically save the `ProjectSettings` and existing history and restore missing description files. |
| `project.restore_missing_descriptions(*, render_story=story_html)` | Restore missing or previously unexported story files from recorded descriptions, preserve existing story files, and return the number of files restored. The GUI invokes this on project open. |
| `project.save_as(directory, name, *, settings=None, render_story=story_html)` | Create an independent named copy of a project with recorded images, descriptions, and HTML exports. Keep the record numbers and rename assets and relative links for the copy. Return the new `ImageToTextProject`. |
| `project.record_description(source, image, result, *, prompt, model, max_tokens, model_name="", render_story=story_html)` | Copy an `EditImage` snapshot, automatically create a numbered HTML story, record an `ImageDescription`, and update the project settings. Return `(ProjectImage, ProjectDescription, warning)` with a warning for a changed source or symbolic link. |
| `project.copy_catalog_entry(suggestion, *, render_story=story_html)` | Load the approved `CatalogSuggestion.source` file, verify its SHA-256 digest, copy the image and description into numbered assets, and save the manifest. Return `(ProjectImage, ProjectDescription, EditImage)` with the loaded snapshot. Preserve the source and project settings. Reject empty descriptions or changed images with `ValueError`. |
| `project.image_path(image)` | Resolve a `ProjectImage` within the project image directory. |
| `project.story_name(description)` | Return the numbered story name for its generated or exported description. |
| `project.export_description(number, *, render_story=story_html)` | Save a generated record to a numbered UTF-8 HTML file in the project’s `description_dir`, returning its path and preserving existing unrelated files. |

The optional `render_story` callable accepts the saved Markdown and returns
an HTML string. The GUI passes the selected dictionary, font and frequency
setting. Existing TXT files stay in place. Explicit export creates an HTML
version and updates the manifest link. Missing stories are rebuilt from
`ImageDescription.text`.

The project directory chooser starts in `project_directory()`.
The GUI persists the selected model ID, display name, and completion token
limit in `generation/model`, `generation/model_name`, and `generation/max_tokens`.
Opening a project restores its saved instructions, model ID and token limit.
Model refresh replaces the temporary saved-model
entry with current catalog pricing and falls back to the default model if the
saved model is unavailable.

The [modules.image_catalog](../modules/image_catalog.py) module manages folder
cataloging independently of project manifests. `CatalogSuggestion` is an
immutable dataclass containing `source` (`Path`), `filename` and `description`
(strings), `sha256` (the digest of the submitted image), and `model` (model ID).
Constants `CATALOG_PROMPT` and `DATABASE_NAME` define the structured vision
instruction and the default SQLite filename, respectively. `CATALOG_PROMPT`
uses `image_to_text.DEFAULT_PROMPT` for the JSON `description` field, combining
the standard image description instructions with the catalog's
filename and JSON format requirements. The description string uses Markdown.
`suggest_image` passes `markdown=False` to keep the outer reply in JSON.

| Directory catalog API | Behavior |
| --- | --- |
| `scan_directory(directory)` | Return absolute PNG, JPEG, and WebP paths from the directory and its descendants, sorted by relative path. Skip symlinks and nested Image to Text projects. Reject a scan root inside a project. |
| `catalog_image_file(directory, image_path)` | Resolve a catalog-relative image path to a regular file. Reject absolute paths, traversal, unsupported extensions, and symlinks in the path with `ValueError`. Missing images raise `FileNotFoundError`. |
| `read_catalog(database)` | Open an existing SQLite file or the default database in a supplied directory in read-only mode. Return `(Path, tuple[CatalogRecord, ...])` with the resolved database path and records ordered by relative path. Missing linked files retain their records. Invalid databases raise `sqlite3.Error`, invalid record fields raise `ValueError`, and missing database paths raise `OSError`. |
| `CatalogRecord.image_file(directory)` | Resolve the record's existing image in the catalog tree with `catalog_image_file`. |
| `suggest_image(source, *, model=DEFAULT_MODEL, api_key=None, max_tokens=DEFAULT_MAX_TOKENS, additional_instructions="", budget=None)` | Load one supported image and send `CATALOG_PROMPT` through `describe_image`. Append `additional_instructions` after the built-in prompt when it contains text. Parse the JSON filename and description, sanitize the proposed name, preserve its extension, and return a `CatalogSuggestion`. Reject incomplete or invalid responses with `ImageToTextError`. |
| `unique_suggestion(suggestion, occupied)` | Return a new `CatalogSuggestion` with a numbered filename suffix if its proposed name conflicts with the iterable of occupied filenames. |
| `apply_catalog(directory, suggestions)` | Validate approved suggestions, check the submitted image digests and filename collisions, rename files exclusively, and commit the SQLite records. Return the database `Path`. Roll back changes on errors. |

The catalog database is `image-descriptions.sqlite3` with the table
`image_descriptions(image_path TEXT PRIMARY KEY, original_name TEXT,
description TEXT, model TEXT, sha256 TEXT, updated_at TEXT)`. `image_path` is
the current path relative to the database directory, using forward slashes
for subfolders. Existing single-filename records work as before. Renames and
filename collision checks operate within each image's own folder. Applying a new
suggestion to a cataloged file replaces its old path and description record.
SQLite writers use an immediate transaction. Exclusive renames use Linux
`renameat2` with `RENAME_NOREPLACE`, Windows `os.rename`, or exclusive hard-link
creation followed by removal of the old filename where needed.
The `ImageCatalogWidget` in `modules.image_catalog_gui` runs `scan(directory)`
in a worker. It reads the root database with `read_catalog` before calling
`scan_directory`. It matches discovered files to `CatalogRecord.image_path`
by their exact relative paths. Matching rows display the original name, current
filename, saved description and fingerprint. The widget marks them **Saved**
and excludes them from generation and approval. New paths start as **Queued**
with **Include** checked. Each group follows the scan order, with saved rows first.
Missing or excluded paths stay in SQLite. A failed scan preserves the previous queue.
The widget populates the table in batches on the GUI thread. Its `busy` property remains true
until discovery and queue population both complete. Before running sequential
vision requests in a Qt worker, the widget snapshots the model, key, token
limit, **Additional instructions**, and included unfinished images. Queued signals update
the current analysis status and each completed row on the GUI thread. A GUI timer
updates elapsed time and the ready and failed counts while a request is pending.
The table remains selectable during generation, and inclusion and suggestion editing
become available once the worker finishes or stops. The review panel displays
the submitted image's SHA-256 digest as a read-only, copyable fingerprint that
persists across edits and renames.
The widget's `selected_saved_entry` property returns a `CatalogSuggestion` with
the selected **Saved** row's current path and approved description. It returns
`None` for other rows and empty selections. With a project open, the main window's
`copy_to_project_action` calls `copy_catalog_entry` in a worker. After saving the
manifest, the window refreshes **Project History** and displays the new project
image and story in **Describe**. The database records the model ID. Copied
`ProjectDescription` entries use an empty prompt and `max_tokens=None` because
the catalog lacks those request settings. The loader skips these entries when
deriving settings for older manifests.
The main window's **Edit** menu also exposes the widget's `unselect_failed_action`
and `delete_selected_action` on the **Directory Catalog** tab. When idle,
**Unselect failed items** clears **Include** for failed rows. **Delete selected
items** uses the independent **Delete** checkboxes, which start unchecked.
The row context menu opens the current on-disk path using `QDesktopServices.openUrl`.
Both the single-row **Move to Trash…** and the bulk action confirm the selection
and use `QFile.moveToTrash` in a worker. The widget removes each successfully
moved row and emits `trashed(Path)` with its on-disk path. Failed moves retain
their rows and checkboxes. The main window marks a matching open image as
being in the Trash. Saved catalog
descriptions are preserved for potential file restoration.
It remembers its scan directory in `paths/catalog` and holds
unapplied review rows in memory.

`CatalogRecord` is an immutable dataclass with the six string fields
`image_path`, `original_name`, `description`, `model`, `sha256`, and `updated_at`.
The [Image Browser](venice-ai-image-browser-user-manual.md) uses these records
without changing the database or sending requests to Venice.

```python
from modules.image_catalog import read_catalog

database, records = read_catalog("photos")
for record in records:
    print(record.image_path, record.description)
```

`modules.image_catalog_browser_gui.ImageCatalogBrowserWindow()` creates the
standalone window. `open_catalog(path)` starts a background read of a database
file or folder and preserves the previous catalog on failure. The window
stores the current `database` and `records`, and remembers the chooser directory
in `VeniceAI/ImageCatalogBrowser` under `paths/catalog_directory`. Its initial
chooser location falls back to `VeniceAI/ImageToText` under `paths/catalog`.
A Qt proxy model filters the current paths, original filenames and descriptions.
The browser renders the selected record as colorized HTML in a `QTextBrowser`.
It uses the shared dictionary library and selects the sample by default.
Its **Word frequency table** checkbox controls the current preview.
A separate worker decodes the selected image with EXIF orientation and a maximum preview
dimension of 1920 pixels. Rapid selection changes retain only the latest
pending preview. `closeEvent(event)` defers closing until active reads finish.
`main(argv=None)` accepts an optional catalog path, starts the Qt application,
and returns its exit status.

| API | Behavior |
| --- | --- |
| `load_image(path)` | Load a local PNG, JPEG, or WebP into an `EditImage`. Raises `OSError` for file errors and `ValueError` for unsupported, invalid, or oversized images. |
| `fetch_vision_models(*, api_key=None)` | GET `/models?type=text` and return online vision-enabled models as a list of `VisionModel` values. Each contains `model_id`, `name`, and optional USD rates `input_price` and `output_price` per million tokens. |
| `estimate_cost(model, image, prompt=DEFAULT_PROMPT, *, max_tokens=DEFAULT_MAX_TOKENS)` | Return `(estimated_usd, estimated_input_tokens)` or `None` if pricing is missing. The image approximation uses one token per 32×32 pixel patch, plus prompt tokens, including the Markdown instruction. The output estimate uses the full completion limit. |
| `format_estimate(estimate, max_tokens)` | Format an estimate or missing-price message for display. |
| `describe_image(image, prompt=DEFAULT_PROMPT, *, model=DEFAULT_MODEL, api_key=None, max_tokens=DEFAULT_MAX_TOKENS, markdown=True, budget=None)` | Send one `EditImage` as an inline data URL to `POST /chat/completions`. Append `MARKDOWN_INSTRUCTION` unless `markdown=False`. Return an `ImageDescription` with `text`, `truncated`, and optional `billed_usd` and `billed_diem` fields. `billing_summary()` formats the reported charge. |
| `main(argv=None)` | Run CLI model listing, cost estimation, or image description and return an exit status. |

`DEFAULT_MODEL` is `venice-uncensored-1-2` and `DEFAULT_MAX_TOKENS` is 1024.
The client resolves the selected credential source through `get_venice_api_key()`.
Request and response errors raise `ImageToTextError`, and keyring failures raise
`CredentialError`. The model
lookup and local estimate do not upload an image. `describe_image()` makes
a billable request. The desktop app runs both network operations in a worker
thread.

```python
from modules.image_to_text import DEFAULT_MODEL, describe_image, estimate_cost, fetch_vision_models, load_image

image = load_image("reference.png")
models = fetch_vision_models()
model = next(model for model in models if model.model_id == DEFAULT_MODEL)
prompt = "Write one sentence of alt text for this image."
print(estimate_cost(model, image, prompt))
result = describe_image(image, prompt, model=model.model_id)
print(result.text)
```

See the [Image to Text user manual](venice-ai-image-to-text-user-manual.md)
for desktop and CLI usage.

## 22. Venice credential storage

Source files [modules/venice_credentials.py](../modules/venice_credentials.py),
[modules/venice_credentials_linux.py](../modules/venice_credentials_linux.py),
[modules/venice_credentials_windows.py](../modules/venice_credentials_windows.py),
[modules/venice_credentials_macos.py](../modules/venice_credentials_macos.py),
[modules/qt_credentials.py](../modules/qt_credentials.py),
[modules/keyring_gui.py](../modules/keyring_gui.py) and
[venice-ai-keyring.py](../venice-ai-keyring.py).

The credential resolver supports `keyring` and `environment` modes. The non-secret
preference uses the per-user native configuration directory (`~/.config`,
`%LOCALAPPDATA%`, or `~/Library/Application Support`), with an absolute
`XDG_CONFIG_HOME` override. A legacy preference under `~/.config` is read when
the native preference is absent on Windows or macOS. An explicit
`VENICE_CREDENTIAL_SOURCE` environment setting takes precedence over the
preference. With no preference, environment mode preserves existing callers and
automation. In keyring mode, even a supplied explicit key is superseded by the
dedicated keyring entry. A canceled unlock, missing key, or unavailable native
credential provider raises `CredentialError` and the operation fails without fallback.

The shared module selects one native backend on each operation. Each backend
exposes `read(*, unlock=True)`, `store(api_key)`, `lock()`, `unlock()`, `delete()`
and `is_locked()`. The Linux-only SecretStorage dependency opens and closes a
D-Bus connection for each call. The dedicated collection is `COLLECTION_LABEL`
(`Venice AI API Keys`); lookup uses fixed non-secret `ITEM_ATTRIBUTES`. The
Secret Service unlock prompt has a 120-second timeout.

On Windows, `pywin32` handles native Credential Manager access and CredUI prompts.
`WindowsKeyring` encrypts the API key with `cryptography` AES-256-GCM using a fresh
96-bit nonce for each write. The separate passphrase has a random 16-byte salt
and is processed by scrypt (`N=2^17`, `r=8`, `p=1`), producing a 32-byte key.
The versioned ciphertext is saved under `RECORD_TARGET` with
`CRED_PERSIST_LOCAL_MACHINE`. A successful unlock verifies authenticated
ciphertext decryption and stores the derived key bound to the encrypted record's
SHA-256 fingerprint under `SESSION_TARGET` with `CRED_PERSIST_SESSION`. This
credential is shared across applications in the current Windows login session,
and deleting it on lock removes their ability to decrypt the stored key until a
new unlock. A replacement invalidates old unlock credentials through a new record
fingerprint. The two targets contain base64-encoded binary records inside Windows
Credential Manager. A native mutex serializes requests and credential changes
within the current login session. CredUI requests and confirms the separate
master passphrase without persisting it. Setup requires at least 12 characters.
See the [Windows credential persistence API](https://learn.microsoft.com/en-us/windows/win32/api/wincred/ns-wincred-credentialw)
and [OWASP scrypt parameters](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).

On macOS, `MacOSKeychain` uses Apple Security.framework through the documented C
bindings for a separate file-based keychain. The dedicated file is
`~/Library/Keychains/Venice AI API Keys.keychain-db`. Generic-password item
operations always use the explicit keychain reference, and the file-backed
Keychain API manages the independent password, lock state and access-control
prompts. Before storing, the backend verifies that an empty password cannot
unlock the locked keychain. Noninteractive reads disable native user interaction
while holding a process-wide lock and restore the previous interaction setting
afterward. The dedicated-file lock APIs are legacy macOS Keychain APIs; the
explicit lock and unlock behavior relies on their continuing availability.
See [Apple's Keychain API guidance](https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains).

| API | Behavior |
| --- | --- |
| `credential_source_path()` | Return the `Path` of the non-secret per-user preference. |
| `credential_source()` | Return `keyring` or `environment`, considering an explicit per-process override. |
| `set_credential_source(source)` | Write the preference atomically. |
| `keyring_enabled()` | Return whether keyring mode is selected. |
| `has_venice_credentials(api_key=None)` | Return whether a keyring source or non-empty supplied key is available for an application control. Performs no unlock or secret retrieval. |
| `keyring_provider_name()` | Return the platform's credential provider display name. |
| `get_environment_api_key(api_key=None)` | Return an explicit key, an environment key or the first matching local file value, or `None`. |
| `env_file_candidates()` / `read_env_file_value(env_file, key)` | Resolve and read supported shell-style environment files. Both remain available through `modules.tts`. |
| `get_venice_api_key(api_key=None, *, unlock=True)` | Resolve the selected credential source. In keyring mode, `unlock=False` prevents automatic prompts and raises if locked. In environment mode, return `None` if missing. |
| `require_venice_api_key(api_key=None, *, unlock=True)` | Resolve the credential, raising `CredentialError` if it is unavailable. |
| `read_keyring_api_key(*, unlock=True)` | Retrieve the dedicated entry through the selected platform backend. |
| `store_keyring_api_key(api_key)` | Create the dedicated collection if needed, unlock it, replace the entry, relock it, and select keyring mode. |
| `migrate_environment_api_key()` | Copy an existing environment or local-file key to the collection using the storage workflow. |
| `lock_keyring()` / `unlock_keyring()` | Change the state of the dedicated collection only. |
| `keyring_is_locked()` | Check the native credential state without prompting or retrieving the API key. |
| `delete_keyring_api_key()` | Delete the credential entry and relock the collection. Preserves the selected source. |
| `VeniceRequestAuth(api_key=None, *, unlock=True)` | A `requests.auth.AuthBase` adapter that resolves the credential for each prepared request. The session itself has no cached keyring bearer header. |
| `CredentialError` | Runtime exception for missing, locked, canceled, misconfigured or inaccessible credentials. |
| `api_key_field(load_key)` | Return a masked Qt input in environment mode or a read-only keyring indicator. `load_key` is called only for environment-mode initialization. |
| `KeyringWindow()` | Desktop manager for storage and source selection. Runs native credential operations in a `RequestWorker` and never populates the key field with a stored credential. |
| `KeyringWindow.refresh_status()` | Start a non-unlocking status query on the worker thread. |

Use `get_venice_api_key()` or `require_venice_api_key()` within an operation,
especially on the worker thread for PySide6 applications. The unlock call may
block while the user enters a password. Background account queries can pass
`unlock=False` to avoid surprise prompts. Do not put keyring keys in window
fields, settings, durable worker parameters or project files. For a series of
Venice HTTP requests, install the adapter on a Venice-specific Requests session:

```python
import requests
from modules.venice_credentials import VeniceRequestAuth

with requests.Session() as session:
    session.auth = VeniceRequestAuth()
    response = session.get("https://api.venice.ai/api/v1/models", timeout=30)
    response.raise_for_status()
```

`venice-ai-keyring.py` accepts `store`, `store --from-environment`, `lock`,
`unlock`, `status`, `delete` and `use-environment`. Running it without arguments
opens the desktop manager. Mocked regression tests exercise dispatch, lock state,
authentication failures, Windows encryption and native API call shapes without
touching the user's saved credential. The Windows and macOS CI jobs also enable
`VENICE_NATIVE_KEYRING_TESTS=1` to exercise native providers using isolated test
record names and a disposable keychain file. These fixtures use programmatic
authentication. To exercise the actual interactive password prompts, run the
manager separately on the target platform using a test credential.

## 23. Text Colorizer

[modules/colorizer_project.py](../modules/colorizer_project.py) manages a
version 1 `venice-colorizer` project. Its `project.venice-colorizer-project.json`
manifest stores a dictionary UUID, the frequency option and an ordered list
of source paths, output filenames, statuses and errors. The `output_dir` field selects `html/` for new projects and defaults to `output/` for older projects. Internal source paths are relative and external
paths are absolute.

The optional `report_style` object stores `font_family`, `font_size` and
`background`. Older manifests without this object use `ReportStyle()`.
Text Colorizer and Text to Speech share [modules/report_style.py](../modules/report_style.py)
and [modules/report_style_gui.py](../modules/report_style_gui.py).
`ReportStyle.from_dict(data)` validates a manifest object and `colors` returns
the foreground and page colors. `ReportStyleControls(parent=None)` emits
`changed` on edits. `value()` returns the current style and `set_value(style)`
restores the controls without signaling an edit.

| API | Behavior |
| --- | --- |
| `ReportStyle(font_family=None, font_size=None, background="light")` | Immutable report settings. A null family or size uses the original CSS defaults. Sizes are integer points from 1 to 144. Background accepts `light` or `dark`. |
| `ColorizerProject(output_dir, dictionary_uuid=SAMPLE_UUID, include_frequencies=True, jobs=[], directories=[], source_root=None, style=ReportStyle())` | Hold the project options and independent lists of jobs and scan roots. |
| `ColorizerProject.create(parent, name, *, copy_sources=False)` | Create the named folder and return the project and manifest path. |
| `project.add_files(files)` / `project.add_directory(directory)` | Append distinct documents. A scan of the project root skips the output folder. An explicit selection within `html/` copies eligible HTML inputs to `html/sources/` and excludes reports. The directory method records the scan root. Both return the added count. |
| `project.rescan_directories()` | Apply the same rules to saved scan roots and return the number of newly queued documents. |
| `project.configure(dictionary_uuid, include_frequencies, *, rules_changed=False, style=None)` | Requeue jobs when the options, style or rules change. Omit `style` to retain the project style. |
| `project.save(filename, *, new=False)` / `ColorizerProject.load(filename)` | Atomically save or validate and restore the project. Interrupted jobs and missing completed outputs return to the queue. |
| `ColorizerJob(source, output, status="queued", error="", origin=None)` | Hold source and report paths, a status and a diagnostic string. |
| `job.requeue()` | Set the status to `queued` and clear the error. |
| `job.render(groups, *, include_frequencies=True, style=ReportStyle())` | Extract readable text and atomically write a standalone HTML report. Pass `project.style` to apply the project's choices. Raises on failure. The caller tracks job status. |
| `colorize_document(title, text, groups, *, markdown=False, include_frequencies=True, style=ReportStyle())` | Return an HTML string using the queue's highlighting and optional counts. With `markdown=True`, extract the visible body of the Markdown document before matching. An empty title omits the report heading. |
| `save_draft(path, text, *, overwrite=False)` | Write the original passage as UTF-8 to a `.txt` or `.md` file. Create a new file exclusively by default. With `overwrite=True`, write atomically using `QSaveFile`. |

[modules/document_queue.py](../modules/document_queue.py) provides shared
helpers for Text to Speech and Text Colorizer. `scan_directory(directory, *, exclude=None)`
returns sorted paths for `.txt`, `.md`, `.html` and `.htm` files, skipping
symlinks and the optional excluded tree. `stored_path(path, root)` and
`read_path(value, root)` convert between filesystem paths and manifest strings.
`create_project_root(parent, name)` validates the name and creates or reuses
a folder under an existing parent, returning its path. The queue factory
uses `project_creation` and calls `project.save(path, new=True)` for the
initial manifest. Subsequent saves use atomic replacement.
`create_project(project_class, parent, name, directory, filename, *, copy_sources=False)` creates a
project with its output folder and returns the project and manifest path. With
`copy_sources=True`, the queue imports external documents by format.
`document_folder(source, *, html_reports=False)` returns `markdown`, `text`
or `html`. Text Colorizer uses `html/sources` for copied HTML inputs so
reports can be written to `html/`.
`add_documents(project, files, extension, make_job, *, exclude_output=False, copy_shared_html=False)`
calls `make_job(source, output)` for each new document and returns the count.
Text Colorizer sets `copy_shared_html=True` for the shared `html/` folder after
filtering out reports and managed copies. It retains each original path in
`job.origin` for deduplication.

Both version 1 manifests store scan roots in `directories` using the same
path rules as source files. `read_directories(data, root)` returns a list of
paths and defaults to an empty list for older projects.
`add_directory(project, directory, add_files, *, exclude=None)` passes the
scan results to `add_files`, records the root and returns the added count.
`scan_directories(project, *, exclude=None)` returns new source paths in
folder order, omitting queued sources and duplicates across overlapping trees.
Text Colorizer uses this helper during conversion. Text to Speech retains
the saved directory list for compatibility and scans only on **Add Directory**.

This offline example creates a fresh project and renders its documents with
the sample dictionary.

```python
from pathlib import Path
from modules.colorizer import DEFAULT_DICTIONARY, load_config
from modules.colorizer_project import ColorizerProject

project, manifest = ColorizerProject.create(Path.cwd(), "Editorial review")
project.add_directory("documents")
groups = load_config(DEFAULT_DICTIONARY)
for job in project.jobs:
    try:
        job.render(groups, include_frequencies=project.include_frequencies, style=project.style)
    except (OSError, ValueError) as exc:
        job.status, job.error = "failed", str(exc)
    else:
        job.status = "done"
    project.save(manifest)
```

The desktop entry point is `python venice-ai-colorizer.py`.
[modules/colorizer_gui.py](../modules/colorizer_gui.py) provides
`ColorizerWindow()` for a running `QApplication`. Its `new_project()` and
`open_project()` methods show pickers. `choose_files()` and `choose_directory()`
append to the queue. `save_project()` returns a success flag.
`start_conversion(*, regenerate=False)` rescans saved folders and processes
queued and failed reports. With `regenerate=True`, it requeues every report.
It runs one `ColorizerWorker(job, groups, frequencies, parent, *, style=ReportStyle())` at a time
and saves the result after each worker finishes. The window holds
a project lock and uses the shared project directory.

`ColorizerWindow.colorize_input()` calls `colorize_document()` with the
current dictionary, frequency setting and report style and displays the result in the
**HTML** tab's `QTextBrowser`. This leaves the passage in the **Text** editor.
The window refreshes the typed preview as the user adjusts report settings.
`ColorizerWindow.save_text()` uses the input format to preselect a file filter,
adds the extension if omitted and confirms any replacement before saving.
`queue_menu(point)` targets the row at the table's viewport coordinates.
**Remove from queue** saves the updated queue. For completed reports,
**View colorized text** calls `view_report(path)` to read the existing UTF-8
HTML file into the same viewer.

See the [Text Colorizer manual](venice-ai-colorizer-user-manual.md).

## 24. Build a local catalog and video

This example uses the [Harbor Light illustration](../images/manuals/harbor-light.png)
from the creator manual. It runs without a desktop session, credentials or
network access. Install the Python dependencies in chapter 1 and use FFmpeg
with libx264 and libass for the render. Run the code from the repository root.
Each run creates a fresh working directory and prints its path.

### Catalog a copy

The application normally gets a suggestion from Venice. Here a local
description and the image's SHA-256 digest supply the same inputs. Use a
copy because `apply_catalog` can rename the source. The catalog stores the
approved name relative to its database.

```python
from hashlib import sha256
from pathlib import Path
from shutil import copy2
from tempfile import mkdtemp

from modules.image_catalog import CatalogSuggestion, apply_catalog, read_catalog

root = Path(mkdtemp(prefix="harbor-")).resolve()
print(root)
source = root / "draft.png"
copy2("images/manuals/harbor-light.png", source)
suggestion = CatalogSuggestion(
    source=source,
    filename="harbor-light.png",
    description="The **light** falls across a red boat.",
    sha256=sha256(source.read_bytes()).hexdigest(),
    model="local-example",
)
database = apply_catalog(root, [suggestion])
database, records = read_catalog(database)
record, = records
image = record.image_file(database.parent)
assert image.name == "harbor-light.png"
```

### Generate a report and render a timeline

Continue in the same interpreter. The colorizer accepts Markdown, whereas a
subtitle clip takes plain text. Use a small in-memory dictionary so the
example leaves the user's dictionary selection alone.

```python
from modules.colorizer import colorize_markdown, compile_config
from modules.video_editor import (
    Clip, VideoEditorProject, probe_asset, render_project, seconds_to_frames,
)

groups = compile_config({"groups": [{
    "name": "subject",
    "patterns": [r"\bboat\b"],
    "style": {"color": "#a03010", "bold": True},
}]})
report = colorize_markdown(record.description, groups)
assert report["frequency_rows"][0]["count"] == 1
(root / "description.html").write_text(report["html"], encoding="utf-8")

project = VideoEditorProject(width=1280, height=720)
still = next(track for track in project.tracks if track.kind == "still")
captions = next(track for track in project.tracks if track.kind == "subtitle")
asset = project.add_asset(probe_asset(image))
duration = seconds_to_frames(4)
project.put_clip(Clip(still.id, 0, duration, asset_id=asset.id))
project.put_clip(Clip(captions.id, seconds_to_frames(1), seconds_to_frames(2),
                      text="Who left the boat?"))
document = root / "harbor.nlve.json"
project.save(document)
restored = VideoEditorProject.load(document)
assert restored.duration == 120
render_project(restored, root / "harbor.mp4", progress=print)
```

### Inspect the results

The still covers frames 0 through 119. The caption occupies frames 30
through 89. The editor uses 30 frames per second and an exclusive end
position. Audio timeline edits use 44,100 samples per second instead.
Convert times at the boundary between the two representations.

![The rendered frame at two seconds shows the caption “Who left the boat?” over the harbor.](../images/manuals/harbor-caption.png)

Open `description.html` in a browser and look for the highlighted word
*boat*. Open the SQLite file in Image Browser and filter for *light*.
Pass `harbor.nlve.json` to `venice-ai-nlve` to adjust the cue. Play
`harbor.mp4` to verify the four-second picture, two-second caption and
silent audio. The editable timeline refers to the approved filename.
If the catalog later renames that image, relink the asset in NLVE.

For an interactive application, run the render on a worker and pass a
`threading.Event` as `cancel`. Forward progress to the main thread with
a Qt signal. Handle `OperationCancelled` from `modules.music_video`
separately from invalid input and external process errors. Keep the saved
timeline available for retry.

## 25. Story Writer projects

### Word lookup

[modules/word_lookup.py](../modules/word_lookup.py) provides synchronous reference lookups. `reference_key(name)` reads a named environment variable, then the suite's local environment files, and returns an empty string when missing. The dialog uses `MERRIAM_WEBSTER_DICTIONARY_KEY` and `MERRIAM_WEBSTER_THESAURUS_KEY`.

`lookup_reference(word, reference, key)` accepts `"collegiate"` or `"thesaurus"` and returns a `LookupResult` with tuples of `entries` and spelling `suggestions`, plus an `error` string. A missing key returns an error without a request. Each `WordEntry` has a headword `word`, part of speech `part`, optional homograph `number`, a tuple of short `definitions` and a tuple of `synonyms` groups. The [Merriam-Webster JSON guide](https://dictionaryapi.com/products/json) describes the source fields.

`lookup_free_dictionary(word)` sends a single keyless English request to [Free Dictionary API](https://dictionaryapi.dev/) and returns a `LookupResult` for both tabs. Each `WordEntry` represents one part of speech. Its `source_entry` is the one-based position of the original entry in the response. Several parts of speech can share that position. The `phonetic` string holds a pronunciation when supplied. The `synonyms` tuple aligns with `definitions`, including empty groups. The `part_synonyms` tuple holds broader alternatives after removing words already listed for individual definitions. The result's `source_urls`, `license_name` and `license_url` supply attribution links.

`homophones(word)` returns a sorted tuple of other spellings sharing a pronunciation, including stress, in the local `cmudict` data. The first call builds a process-wide index.

`StoryWriterWindow.open_word_lookup()` opens a modeless `WordLookupDialog(parent)` from [modules/word_lookup_dialog.py](../modules/word_lookup_dialog.py). Its `open_for(word)` method fills the search field. The `source` combo box defaults to `"webster"` and also accepts `"free"` as item data. `lookup()` runs the selected lookup and local match in a `RequestWorker`. Changing sources clears the results and retains the term and masked keys. The homograph display uses Merriam-Webster's `number` or compares distinct free source entries with the same spelling.

### Project storage

[modules/story_project.py](../modules/story_project.py) stores a version 1
`project.venice-story-writer-project.json` beside the project’s resource folders. `StoryProject.create(parent, name)` creates or reuses a named folder.
`StoryProject.load(directory)` reads the folder and validates the manifest.
Both return a `StoryProject`. The `root`, `file` and `output_dir` paths identify
the project, manifest and Markdown output folder. New projects store HTML replies in `html/`. Older projects retain `output/` for both formats.

The `draft` holds the request editor text. The `export_directory` is a
`Path` for manual saves. It defaults to `markdown/` in new projects. Paths inside the project
are relative in the manifest. `formats` is a tuple containing `"md"`,
`"html"` or both. New projects default to `("md", "html")`. Each completed `ChatEntry` retains its own formats and
response number. `entries` includes unanswered requests. `history` returns
completed turns from `context_start` onward for the next chat request.

The **History** tab reads `StoryWriterWindow.history_entries`, which references
`project.entries` for a project or holds the standalone session's submissions.
`conversation_history` contains only completed turns in the active conversation.
`send_prompt()` records a `ChatEntry` before starting the worker.
`generation_finished()` fills the same entry's response. A failed request
retains its prompt with `response=None`. The history list selects the latest
submission and renders the selected reply with `response_html()`. The
`show_prompt_checkbox` controls the visibility of the read-only plain-text
prompt. Selecting a row leaves `current_entry` and the request editor intact.

Save the prompt before sending it. On completion, set the response on the
same entry and pass a Markdown-to-HTML callback to `save`. The desktop app
uses `StoryWriterWindow.response_html`. The following example runs offline.

```python
from tempfile import TemporaryDirectory
from modules.story_project import ChatEntry, StoryProject
from markdown import markdown

with TemporaryDirectory() as parent:
    project = StoryProject.create(parent, "Harbor")
    assert project.formats == ("md", "html")
    project.draft = "Describe the harbor."
    entry = ChatEntry("10:00", project.draft)
    project.entries.append(entry)
    project.save()
    entry.response = "# Harbor\n\nThe bell rang."
    project.save(render_html=markdown)
    restored = StoryProject.load(project.root)
    assert restored.history[0].prompt == project.draft
    assert (restored.output_dir / "Harbor-1.md").read_text(encoding="utf-8") == entry.response
    assert (restored.root / "html/Harbor-1.html").is_file()
```

`save(filename=None, *, render_html=None, new=False)` commits the manifest and assigns numbers, skipping
occupied filenames. With `render_html` it also writes missing files in each
entry's original formats. `document_queue.write_new_file(path, data)` writes
bytes to a new file exclusively. A failed export can be retried from the
manifest. A stale writer raises `OSError` if another window changed the
project. Invalid records or format selections raise `ValueError`.

## 26. Illustrated Story

[IllustratedStoryProject](../modules/illustrated_story_project.py) manages
a named folder with `<name>.json`. When another app already owns that
filename, a new story uses `project.venice-illustrated-story-project.json`.
The version 3 manifest stores `name`, `draft`, `inputs` and `images`. File
references are relative to the project root.

- `IllustratedStoryProject.create(parent, name)` creates a new project
  with the six standard folders and an empty `markdown/<name>.md`.
  `IllustratedStoryProject.load(directory)` identifies the story by project
  type in a shared or renamed folder. It also opens version 1 projects
  with `project.venice-illustrated-story-project.json` and `input/`.
  The constructor accepts `version=3` by default. Older projects retain
  their layout on save. Version 2 uses `text/` for Markdown and `output/` for PDFs.
- `project.root`, `project.file` and `project.draft` give the folder,
  manifest and editable Markdown paths.
- `project.output_dir` gives the suggested PDF folder, `text/` for new
  projects and the draft folder for version 1.
- `project.import_markdown(source, text)` copies the source into `markdown/` for new projects
  and linked images into `images/`. It appends the imported text to the
  supplied editor text, saves the result and returns that string.
- `project.add_image(source, **layout)` copies a local file into `images/`,
  records it and returns the Markdown reference. Pass the layout keywords
  accepted by `image_markdown`. Insert the reference into the text and
  call `project.save(text)` to write the draft.
- Imports preserve original files. A failed import rolls back the new copies
  and restores the previous draft. Saving a stale project raises `OSError`.

### Standalone layout

[The layout module](../modules/illustrated_story.py) uses WeasyPrint and
Pango for pagination. Install the [native libraries](linux-installer-user-manual.md#install-from-a-source-checkout)
and the root Python requirements. The following example runs without Qt.

```python
from pathlib import Path
from modules.colorizer import DEFAULT_DICTIONARY, load_config
from modules.illustrated_story import image_markdown, render_story

source = Path("keeper.md")
image = image_markdown(source, "sources/harbor-light.png",
                       width="40%", align="right", wrap=True, page_size="A4")
draft = image + "\n\n" + source.read_text(encoding="utf-8-sig")
render_story(source, source.with_suffix(".pdf"), page_size="A4", markdown_text=draft,
             groups=load_config(DEFAULT_DICTIONARY))
```

`image_markdown(source, image, *, align="center", wrap=False, width=None, height=None, page_size="Letter")`
validates the image and layout and returns a Markdown image reference.
The image argument is a filesystem path. The returned reference uses a path
relative to the story when possible. The dialog inserts that string as a
single undoable edit.

`render_story(source, output, page_size="Letter", *, markdown_text=None, groups=None)`
accepts strings or paths and resolves local images relative to the source
file. Pass a draft string as `markdown_text` to preview unsaved edits.
With the default `None`, the function reads UTF-8 Markdown from the source.
Pass compiled `groups` from `modules.colorizer.load_config` or `compile_config`
to style visible text before pagination. The default `groups=None` leaves the
story uncolored. The renderer applies `find_matches` across inline formatting
within a block and adds spans after Markdown conversion. It skips code and
image attributes and always omits frequency tables. The desktop window uses
the shared `DictionaryMenu` and passes its groups only when **Colorize** is
checked. A dictionary change during rendering triggers a fresh preview with
the updated groups before export becomes available.
For heading levels 1 through 6, the renderer honors the Markdown Extra
attribute `align` with values `left`, `center` or `right`. For example,
`## The letter {align="right"}` aligns the heading to the right.
Missing and unrecognized values retain the default left alignment.
The renderer strips other heading attributes, including user-supplied styles.
`PAGE_SIZES` maps `Letter` and `A4` to page dimensions in points. The function
returns `None` and replaces the output only after successful rendering.
Invalid layout attributes, unsupported page sizes and unreadable images raise
`ValueError`. Source and destination file errors can raise `OSError`.
The [user manual](venice-ai-illustrated-story-user-manual.md) lists the image
attributes. The renderer embeds image data and limits URL fetching to data URLs.

`image_size(pixels, available, width=None, height=None)` accepts a pixel
size pair, a printable width and height in points, and optional Markdown
dimension strings. It returns a fitted width and height in points. The
desktop window runs `render_story` in a worker thread and loads the temporary
PDF into `QPdfView`. The completion handler waits for the preview thread
to exit before releasing the worker and enabling further edits. Before
closing the previous PDF, the window records the navigator's zero-based
page index. After rendering, it restores that index up to the last page
of the new PDF. Opening a story or project resets the index to zero.
Export copies the preview PDF to the chosen destination.

## 27. Reference to Image projects

[modules/reference_to_image.py](../modules/reference_to_image.py) provides a
project with an `images/` directory for generated images. The version 1 manifest is
`project.venice-reference-to-image-project.json` in the project folder.

- `ReferenceProject.create(parent, name)` creates or reuses a named directory and
  default `images/` folder. `ReferenceProject.load(directory)` reads the
  project without making a Venice request.
- The desktop window uses the suite project directory, copies external local
  references into `images/` and limits new output destinations to the project folder.
- `project.root` and `project.file` identify the project and its JSON.
  `project.prompt`, `model_id`, `output_dir`, `references` and `outputs`
  store the request and results. `project.save(filename=None, *, new=False)` writes the
  manifest atomically and detects stale saves. Internal paths are relative.
- `Reference("character", key)` stores a shared or `project:`-qualified
  selection key. `Reference("image", value)` stores a local path string or a
  MediaMan resource reference. `project.request_inputs(directory=None)`
  resolves current character definitions and returns the augmented prompt
  and ordered image paths. Supply a job-owned directory for MediaMan images
  or characters with remote views. `generate()` manages that directory and
  cleans it up after the request.
- `project.generate(model, *, api_key=None)` uses an `EditModel` or model
  ID, saves a new PNG without overwriting existing images and returns its
  path. The desktop app records that path in `project.outputs` and saves
  the manifest. Credentials are resolved separately.

```python
from modules.reference_to_image import Reference, ReferenceProject

project = ReferenceProject.load("projects/Harbor Light")
project.references = [Reference("character", "Mara")]
project.prompt = "Mara watches the harbor at dusk."
project.save()
```

See the [Reference to Image manual](venice-ai-reference-to-image-user-manual.md)
for the desktop workflow.
