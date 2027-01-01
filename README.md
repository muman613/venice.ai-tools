# Venice.ai Tools

<p align="center">
  <img src="images/logos/venice/venice-tile-32.png" alt="Venice AI logo" height="32">
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="images/logos/suno/suno-tile-32.png" alt="Suno logo" height="32">
</p>

Desktop tools and small Python utilities for creating text, images, video, and speech with the [Venice.ai API](https://venice.ai/).
The collection also includes music generation with [Suno](https://suno.com/).

The project is intended for prompt engineers who want a fast way to iterate on generations and for developers who want practical examples of Venice API integration, live model discovery, background requests, cost estimation, file export, and media post-processing.

The repository is available on GitHub at [muman613/venice.ai-tools](https://github.com/muman613/venice.ai-tools).

## License

The original software and documentation are licensed under the GNU Lesser
General Public License, version 3 only (`LGPL-3.0-only`). See the [license](LICENSE),
the [incorporated GPLv3 terms](COPYING.GPL), and the [copyright notice](NOTICE).
You may use, modify, and redistribute the software, including commercially,
subject to the license terms. Independent applications may use the shared
modules under other licenses if they satisfy the LGPL's conditions.
Third-party materials retain their respective licenses and rights.

## User manuals

- [Project Browser user manual](docs/venice-ai-project-browser-user-manual.md) explains how to find work, check linked media and open editors.
- [Creator User Manual](docs/Creator%20User%20Manual.md) walks through the
  desktop and command-line tools with screenshots, sample prompts, and
  [Harbor Light artwork](images/manuals/harbor-light.png) for an offline editing exercise.
- [Programming User Manual](docs/Programming%20User%20Manual.md) covers the
  shared Python modules, project formats, service clients, Qt integration and
  a runnable example that catalogs an image and renders a captioned MP4.

### Export the manuals

From a full source checkout, use Python 3.10 or later and Pandoc 2.9 or
later with Lua filters. For PDF, also install LibreOffice Writer. On Ubuntu
or Debian, install the export tools with `sudo apt install pandoc libreoffice-writer fonts-liberation`.
The scripts use the Markdown and PNGs in the checkout. They run independently
of the application environment and require no API credentials.

```bash
python3 docs/export_docx.py
python3 docs/export_pdf.py
```

Each command builds both books in `dist/manuals/` by default. The PDF script
creates its own temporary Word documents and uses an isolated LibreOffice
profile. Pass `creator` or `programming` to build one book and `--output-dir`
to choose a destination. For example, `python3 docs/export_pdf.py creator --output-dir ~/Documents`.
Rebuilding replaces the corresponding output. Chapter links stay inside the
book. Links to source files and companion guides point to the repository's
`main` branch, so follow the Markdown links for files in your local checkout.

## Included tools

See the [application guide](docs/APPLICATIONS.md) for GUI and CLI scripts,
short descriptions and links to each user manual.

| Tool | Installed command | Purpose |
| --- | --- | --- |
| Project Browser | `venice-ai-project-browser` | Find project documents, inspect outputs and references, and launch the appropriate editor offline. |
| Production Project | `venice-ai-production` | Import a Suno take and its lyrics, publish Audio Post-Processing mixes, and open portable NLVE timelines. |
| Story Writer | `venice-ai-story-writer` | Write and revise stories, review past replies and prompts, and look up definitions, synonyms and homonyms. |
| Illustrated Story | `venice-ai-illustrated-story` | Edit Markdown with wrapped illustrations, optionally colorize story text and export the reviewed pages as PDF. |
| Text Colorizer | `venice-ai-colorizer` | Highlight typed text or queued documents offline and view colorized HTML in the app. |
| Image Generator | `venice-ai-image` | Generate image variants with model-aware dimensions, styles, and parameters. |
| Reference to Image | `venice-ai-reference-to-image` | Generate PNGs from character views, local images and a prompt. Save the project and generate images in its output folder. |
| Image Editor | `venice-ai-image-edit` | Compare an original image with successive prompt-driven edits and export revisions. |
| Image to Text | `venice-ai-image-to-text` | Describe images with Venice vision models, highlight words in stories, organize projects, and review batch filenames and descriptions for a SQLite image catalog. |
| Image Browser | `venice-ai-image-browser` | Browse local Directory Catalog images and search their saved descriptions and filenames offline. |
| Character Editor | `venice-ai-character-editor` | Manage global and project-local characters, create a single reference image or matching front, side and back views, and refine each image. |
| Video Generator | `venice-ai-video` | Create a video with reusable characters, stitch sequential clips and keep numbered renders. |
| Video Project Builder | `venice-ai-video-project` | Plan scene prompts from timed lyrics, preview clips, isolate vocals, and render captioned music videos. |
| Music Slideshow | `venice-ai-slideshow-project` | Plan scenes from timed lyrics and combine WAV or MP3 soundtracks with stills, MP4 clips, transitions and titles. |
| Non-linear Video Editor (NLVE) | `venice-ai-nlve` | Assemble video, still images, mono and stereo audio, title cards and subtitles on a multitrack timeline, mix tracks with live volume and balance, apply clip fades and reverb, and render MP4. |
| Suno Music Project | `suno-ai-music-project` | Generate songs, import library tracks and lyrics, and embed Venice cover art in MP3s. |
| Suno Library CLI | `suno-library` | Search your songs, export metadata and lyrics, check download credits, download MP3/WAV files, and play saved tracks. |
| Audio Post-Processing | `venice-ai-audio-post-processing` | Import and position multiple recordings, isolate stems per recording, edit stereo waveforms, remix tracks and export audio. |
| Classic Video Generator | `venice-ai-video-classic` | Build a fixed one-minute video from four Wan 2.7 image-to-video clips. |
| Text to Speech | `venice-ai-tts` | Preview queued documents, convert text to MP3, choose voices and play recordings in the app. |
| Model Listing Helper | `list-models` | Print model metadata matching Wan 2.7 from the Venice models endpoint. |
| API Keyring | `venice-ai-keyring` | Store and manage a shared, password-protected Venice API key on Linux, Windows and macOS. See the [Keyring user manual](docs/venice-ai-keyring-user-manual.md). |

The [Character system programmer’s guide](docs/character-system-programmers-guide.md)
explains how to create, store and select global and project-local characters.

## Project storage

Open **File → Storage Settings…** in any desktop app. Set **Projects** to the
suite's shared project directory. The default is `~/Venice AI/Projects`.
Type a path, click **Browse…**, or choose one of the last five saved roots
from the **Projects** dropdown. Click **Save** to use that root across the
suite and move it to the top of the list. Saving creates no project folders.
The suite stores the selection and history in `venice-ai-tools/settings.ini`
in the platform configuration directory. On Linux
the file is normally `~/.config/venice-ai-tools/settings.ini` or
`$XDG_CONFIG_HOME/venice-ai-tools/settings.ini`.

![Storage Settings with the Projects dropdown and Browse button](images/storage-settings.png)

Choose **New Project…** and enter a name. The app creates or reuses the
named folder under **Projects** and adds any missing resource folders.
To share media between apps, select the existing folder from the name list.
New folders keep spaces in the name. For example, `River Walk/` and
`River-Walk/` are distinct folders. Some apps use a hyphenated prefix
for filenames inside the folder.
Each app saves its own JSON file. If that app already has a project in
the folder, use **Open Project** to resume it.

Choose **File → Recent Projects** to reopen one of the last five projects
you created or opened in that editor. Each editor keeps its own list across
restarts, newest first. Hover over an entry to see its full path. Reopening
a project moves it to the top. The menu checks the project format and drops
missing files or documents for another editor when it refreshes.
If you move a project, use **Open Project** once to record the new location.

![Music Slideshow showing five recent slideshow projects](images/slideshow-project/recent-projects.png)

For example, set **Projects** to `~/projects` and create `demo-1` in
Illustrated Story. Enter `demo-1` in Music Slideshow to add a slideshow
to the same folder.

```text
~/projects/
└── demo-1/
    ├── demo-1.json
    ├── demo-1.venice-slideshow-project.json
    ├── video/
    ├── audio/
    ├── images/
    ├── markdown/
    │   └── demo-1.md
    ├── html/
    └── text/
```

**Open Project** starts in **Projects**. Choose the shared folder in apps
that open directories. In apps that open files, select the JSON for that
app. For example, Music Slideshow opens `*.venice-slideshow-project.json`.
Each app can add working folders for its own tools.
Standalone file dialogs start in **Projects** when it exists. Older projects
retain their saved layout, and any existing `Standalone/` folders stay on disk.

Within a project, the JSON uses paths relative to its
folder, such as `markdown/keeper.md`. The app can show the full location on
screen. A queue can also remember the original source and scan folders by
their full paths so it can identify files on the next scan.

To reopen an older project, browse to its existing location. Changing **Projects**
affects future creations and open dialogs. To relocate a self-contained project,
close it and move the entire folder. Keep any external files referenced by older
manifests available. The [Creator User Manual](docs/Creator%20User%20Manual.md)
walks through a shared workspace.

## Requirements

- Python 3.10 or newer
- A Venice.ai API key for Venice tools and the optional Suno songwriting feature
- A Suno account for music generation and library downloads in the Suno Music Project
- FFmpeg and FFprobe on `PATH` for video and local audio processing (FFmpeg 4.4 or newer for the slideshow transition effects)
- Pango and PangoFT2 for Illustrated Story PDF layout
- A desktop environment capable of running PySide6 applications
- A supported native credential provider in an interactive desktop session for password-protected API key storage (GNOME Keyring on Linux, Windows Credential Manager, or macOS Keychain)

Install FFmpeg, Pango and Python's virtual environment support on Ubuntu or Debian.
Install Tkinter (`python3-tk`) if you plan to use the graphical installer.

```bash
sudo apt install ffmpeg python3-venv python3-tk libpango-1.0-0 libpangoft2-1.0-0
```

## Installation

### Install from a Debian package

On Ubuntu or Debian, install the `venice-ai-tools` package with APT.
To build the package from this repository, run the following commands.

```bash
python3 build-deb.py
sudo apt install ./dist/venice-ai-tools_0.1.0_all.deb
```

APT installs all applications, their system dependencies and the Python
packages in `requirements.txt` automatically. The Python packages are installed
into a private system-wide environment under `/var/lib/venice-ai-tools` during
package configuration. Allow an internet connection and several gigabytes of
disk space for downloading and installing the dependencies. When APT finishes,
all graphical tools are available from the applications menu and all commands
are available in `/usr/bin`. Every Linux user can launch the tools immediately.

See the [Linux installer user manual](docs/linux-installer-user-manual.md) for
package building, installation and upgrade instructions.

### Install for the current Linux user

```bash
git clone https://github.com/muman613/venice.ai-tools.git
cd venice.ai-tools
python3 install.py --gui
```

![Graphical Linux installer](images/installer/installation.png)

Choose an installation directory and select **Install / Update**. The installer
shows live progress and logs in the Tkinter window. You can also run
`python3 install.py` to enter a directory in the terminal or press Enter to
accept the default. Both modes default to `~/.local/share/venice-ai-tools`
(under `$XDG_DATA_HOME` when set). The installer
copies the applications and shared modules and installs `requirements.txt`
in a private Python environment. The license texts and copyright notice are
included in the installed `current/app` directory. Allow time and disk space
for the PyTorch and Qt downloads. The installer runs with your regular user account.

Open a new Bash terminal to use the commands listed above. For example, run
`venice-ai-video-project` or `suno-library --help` from any directory. To use the
commands in your existing terminal, run the shell command printed by the installer.
In the graphical installer this command appears in the installation log.

Find the graphical tools by name in your applications menu. Each entry has
a Venice or Suno icon. If your desktop has a configured Desktop folder, the
installer also places executable shortcuts there and marks them trusted when
the desktop supports GIO metadata, including Ubuntu's GNOME desktop. The
installer refreshes the application menu database when the utility is available.
If your desktop still requests approval, right-click a shortcut and select
**Allow Launching** before its first use.
Configure your Venice key or Suno authorization using the instructions below
or in the application.

To supply the destination directly, run
`python3 install.py --destination "$HOME/Applications/Venice AI Tools"`.
Add `--gui` to open the graphical installer with that directory pre-filled.
To update, update your checkout and rerun the installer with the same
destination. Open applications keep their existing Python environment during
the upgrade, and new launches use the updated release. The installer reclaims
unused older releases on a subsequent installation or upgrade.

### Run from a source checkout

For development, create and activate a virtual environment from the
repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

From the checkout, use `python <command>.py` for each command below. The keyring
manager and credential module support Windows and macOS from a source checkout
with the corresponding Python environment. See the [platform setup instructions](docs/venice-ai-keyring-user-manual.md#install-and-start-the-keyring-manager).
The shared
requirements include Suno's MCP client, Mutagen for MP3 cover tags, Demucs for vocal and
instrument separation, and faster-whisper for transcription.

## Automated tests

The [CI workflow](.github/workflows/ci.yml) runs the complete test suite on Ubuntu
with Python 3.10, FFmpeg and headless Qt when a pull request is opened, reopened,
or updated. It also runs credential-specific tests on Windows and macOS,
including temporary native credential fixtures. Results are available on the pull
request's Checks tab and in the repository's [Actions tab](https://github.com/muman613/venice.ai-tools/actions).

After installing the dependencies in your virtual environment, run the same test suite locally from the repository root:

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

## Desktop menus and window sizing

Every graphical suite application has a **File → Quit** command with the native
platform shortcut (`Ctrl+Q` on Linux and Windows, `Cmd+Q` on macOS) and a
**Help → About…** dialog with an application description and author credit for
Michael Uman. Use **View → Toggle Full Screen** (`F11`) to enter or leave
full-screen mode. Choose **File → Theme → Light** or **Dark** to switch the
appearance immediately. Each application remembers its selected theme for
future launches. Project editors include **New Project** and **Open Project**
commands in the File menu (or their production-specific equivalents). The
Character Editor opens an existing project's library and creates new characters.
For production-managed NLVE timelines, create or select timelines in the
Production Project window.

[See the File, View and Help menus of the desktop suite](images/suite-menus.png).

[Compare the Light and Dark themes across the suite](images/suite-themes.png).

![About dialog with the application description and Michael Uman author credit](images/suite-about.png)

Every desktop application bounds and centers its initial window within the
current display's available work area. If a saved window position came from a
larger or disconnected monitor, the application reduces and repositions it so
the title bar and controls remain reachable. Content-heavy editors expose
scrollbars on constrained displays while retaining their normal layout on
larger screens.

## API key configuration

### Native secure credential storage

Open **Venice AI API Keyring** from the applications menu or run
`venice-ai-keyring`. Enter your Venice API key and select **Store or Replace Key**,
or choose **Import Existing Key** to copy an existing environment or local-file
credential. Choose a separate password or passphrase when the system prompts.
The manager locks the credential and selects keyring mode after storing the key.

Linux uses a dedicated GNOME Keyring collection. Windows uses Windows Credential
Manager with a separately passphrase-encrypted API key and a session-only unlock
credential. macOS uses a dedicated password-protected Keychain. Each provider
allows the suite to share one authenticated session and supports explicit locking.

Reopen the Venice applications. The next Venice operation can prompt to unlock
the collection, and the tools share the stored credential while it is unlocked.
Use **Lock** in the manager to require unlock again. Canceling the system prompt
prevents the API operation. The manager also provides terminal commands for
setup and locking. See the [Keyring user manual](docs/venice-ai-keyring-user-manual.md)
for installation, migration and non-interactive operation.

### Environment credentials

In environment mode, set the API key in the shell before starting a tool. On
Linux and macOS:

```bash
export VENICE_API_KEY="your-api-key"
```

On Windows PowerShell:

```powershell
$env:VENICE_API_KEY = 'your-api-key'
```

This method works with every Venice API tool and the Suno Music Project's songwriting and cover art features. Image Browser and Text Colorizer work offline without credentials. The Venice API tools can also read `VENICE_API_KEY` from a local `.env` or `venice.env` file:

```dotenv
VENICE_API_KEY="your-api-key"
```

In environment mode, applications with a masked key prompt accept a key for the
current run when no configured value is available. For deliberate headless
automation, prefix a command with `VENICE_CREDENTIAL_SOURCE=environment` to
override the saved source for that process. Keep local key files out of version
control and never commit an API key.

## Project Browser

Choose **File → Project Browser…** in a desktop tool or run
`venice-ai-project-browser`. From a source checkout, run
`python venice-ai-project-browser.py` in the suite environment.

Search by folder or editor name. Select a project and double-click an entry
in **Editors** to open it. **Outputs** shows recent exports and **References**
identifies missing and external files. Press **F5** after saving or moving
files. Discovery runs offline and reads the existing project files.

![A shared project with five editors in Project Browser](images/project-browser/workspace.png)

See the [Project Browser user manual](docs/venice-ai-project-browser-user-manual.md).

## Project Budget

With a project open, choose **File → Project Budget…**. You can also select
a folder in **Project Browser** and open the same menu. Select **Refresh**
to see requests completed in other apps. The history shows the app, model,
timestamp, reported tokens and cost for each request.

Project editors share `metadata/venice-budget.sqlite3` in the project folder.
The record covers Story Writer, Text to Speech, Image Generator, Image Editor,
Image to Text, Reference to Image, Character Editor, Video Generator, Video
Project Builder, Music Slideshow and the Venice features of Suno Music Project.
Image Editor uses the nearest project containing the opened image. Character
Editor records requests for the project library.

The record starts with the first successful Venice inference response after
the update. Keep the database with the folder when moving the project.
The app records no prompts, media, API keys or account balances.

**Reported** shows USD amounts returned by Venice. **Estimated** uses model
prices or matching video quotes when a response lacks a charge. **Combined**
adds those USD amounts. DIEM is shown separately. Requests with no available
price appear as **Unknown** and count toward **unpriced**. Standalone requests,
Suno charges, cached media, quotes and status checks stay outside the record.

![Project Budget showing five requests from four applications](images/project-browser/project-budget.png)

## Production Project

Start the production manager with `venice-ai-production`. Choose
**File → New Production…** and **Import Suno Take…** to copy a downloaded
Suno take and its generation lyrics into a portable folder. Open Audio
Post-Processing, save your edits, and select **Publish Saved Mix** in the
production window. Choose a published mix with **Open NLVE Timeline** to add
visuals and subtitles and render an MP4.

Open `project.venice-suite.json` to return to the production after moving its
whole folder. Each published WAV keeps its own editable timeline. This
workflow uses local files and requires FFmpeg and FFprobe. See the
[Production Project user manual](docs/venice-ai-production-user-manual.md).

## Story Writer

<p align="center">
  <img src="images/story-writer.png" alt="Venice AI Story Writer" width="75%">
</p>

Start the application:

```bash
venice-ai-story-writer
```

The **Story** tab contains the writing and export controls. On smaller displays, scroll to reach the remaining controls. Drag the divider between **Request** and **Response** to adjust their heights.

Select a word in **Request**, **Response** or **History** and press **Ctrl+Shift+D**, or choose **Tools → Dictionary & Thesaurus…**. Under **Source**, choose **Free Dictionary API** for English lookups without a key, or **Merriam-Webster** with either reference key or both. Type or confirm the word and select **Look up**. Open **Homonyms** to compare same-spelling entries and find words that sound alike. See the [lookup guide](docs/Creator%20User%20Manual.md#look-up-a-word).

To keep a story across sessions, choose **New Project…** and enter a project name. New projects start with both **.md** and **.html** checked under **Project output**. For a project named `Harbor`, the first reply goes to `Harbor/markdown/Harbor-1.md` and `Harbor/html/Harbor-1.html`. Each file contains just that reply. Uncheck either format to save future replies in the other format alone. Each reply advances the number once.

The project saves each submitted prompt, the response, the current draft and export settings in `project.venice-story-writer-project.json`. Use **Open Project…** and select the project folder to resume. **File → Save Project** saves the draft and retries missing response files. **File → Close Project** saves and returns to a blank session. You can also write without a project.

**Export Directory…** sets the project's starting folder for manual saves and exports. It defaults to `markdown/` and updates when you save to another folder. Automatic replies use `markdown/` and `html/` according to the selected formats.

1. Choose a chat model. Select **Refresh Models** to retrieve the current uncensored text models and their pricing metadata from Venice.
2. Set **Max tokens** to limit the size of the response.
3. Choose a genre. Select **None** to send your prompt and any prior turns without the app's system prompt. Select **Edit Genres** to add, change, or delete reusable genre instructions.
4. Enter a request and select **Send**, or press `Ctrl+Enter`. You can drop UTF-8 `.txt` and `.md` files into **Request** to append their contents. Markdown files are converted to plain text.
5. Revise the request and send it again to continue the conversation.
6. Save the latest response as TXT, Markdown, or HTML, or export all session prompts and responses as Markdown.
7. To create an MP3 narration of the latest response, choose a speech model and voice, then select **Save Audio** and choose an output file.

The cost line estimates the next request's maximum USD cost from live model pricing. Input tokens are approximated locally and output cost is calculated from the selected maximum token count, so the actual cost may be lower.

Open **History** and select an iteration to read its reply. Check **Show prompt** to see the submitted request above it. The latest iteration is selected by default. Return to **Story** to continue writing with the same draft and conversation.

**Clear Prompt** clears the editor and keeps the conversation. **Clear Response** starts a fresh conversation and keeps past iterations in **History**. Reopening a project restores its full history. Without a project, history lasts until you switch projects or quit.

Custom genres are stored in a JSON file beside the application's platform settings file. Standalone exports start in the shared Projects directory when available. Projects remember their manual export directory.

Story audio uses the same chunked Venice text-to-speech implementation as the standalone TTS tool. Markdown formatting is removed before narration, and conversion runs in the background so the window remains responsive. The selected speech model and voice are remembered between runs.

## Illustrated Story

Run `venice-ai-illustrated-story` or `python venice-ai-illustrated-story.py`
from a source checkout. Choose **New Project…** and name the project. **Import Markdown…** copies source files into `markdown/` and
linked images into `images/`. **Add Image** copies an illustration into the
project and inserts its reference at the cursor. **Save Markdown** writes
`markdown/<projectname>.md`. Use **Open Project…** to reopen the folder or
**Open Markdown…** to work with a standalone file. Use **Refresh Preview**
after typing or replacing an image. Refresh keeps your page number or shows
the last page if the story is shorter. Review the **Letter** or **A4** pages
before choosing **Export PDF…**. The suggested PDF destination is `text/`.
Layout runs locally with WeasyPrint.

Choose **Dictionary → Use Dictionary** and check **Colorize** to apply
dictionary styles to the preview and PDF. The Markdown stays plain and
Illustrated Story always omits word frequency tables.

```markdown
# The river {align="center"}

![A fox by the river](images/fox.png){width="40%" align="right" wrap="true"}

The fox stopped at the water’s edge. Across the river, a lantern
flickered between the trees.
```

See the [Illustrated Story user manual](docs/venice-ai-illustrated-story-user-manual.md)
for project folders, heading alignment, image sizing, wrapping, page breaks and a sample story.

## Image Generator

<p align="center">
  <img src="images/image-generator.png" alt="Venice AI Image Generator with an uncensored model selected" width="75%">
</p>

Start the application:

```bash
venice-ai-image
```

New Image Generator projects use `<name>.venice-image-project.json` so
they can share a folder with Illustrated Story. **Open Project…** also
accepts older Image Generator `<name>.json` files.

The application loads current image models and Venice style presets when an environment-mode API key is available. In keyring mode, use the model refresh control to unlock when needed and load the catalog. To generate an image:

1. Select a model or enter a model ID. Use **Refresh** to reload models, pricing, and style presets.
   Look for **[Uncensored]** at the start of the model name. The picker lists
   models with this Venice flag first within each group. **[Image-to-image]**
   identifies models that use a reference image. An unmarked model has no
   positive uncensored flag in the current listing.
2. Choose an output directory and filename prefix.
3. Enter the main prompt and, if needed, a negative prompt.
4. Select the sizing mode required by the model:
   - **Size** sends explicit width and height values.
   - **Aspect ratio** sends an aspect ratio such as `16:9` or `9:16`.
   - **Res + aspect** sends a resolution tier (`1K`, `2K`, or `4K`) and an aspect ratio.
5. Configure the output format, quality, number of variants, inference steps, CFG scale, and seed.
6. Optionally enable watermark hiding, prompt enhancement, EXIF metadata, or a PNG description.
   **Safe mode** requests blurring of images classified as adult content.
   [Venice image generation settings](https://docs.venice.ai/api-reference/endpoint/image/generate)
7. Select **Generate Image**.

The generated-file list can contain up to four variants. Select a file to preview it and inspect embedded metadata, or double-click it to open it with the system image viewer.

The generator checks each returned image before saving it. It skips unreadable,
entirely black, and fully transparent results. A partial response saves the
usable variants and shows a warning. If every variant fails, the app reports
the failure. When Venice flags a content policy violation or reports rejected
variants, the message includes that information. A blank image alone does not
identify the cause. [Venice response fields](https://docs.venice.ai/api-reference/endpoint/image/generate)

When pricing metadata is available, the tool estimates the total request cost for the selected model, size, quality, and variant count. Each completed request is appended to `venice-image-gen.log` in the output directory with its parameters, estimated cost, generated paths, and any enhanced prompt returned by Venice.

Use the **Prompt** menu to save a complete prompt configuration as JSON, save the prompt text as TXT, or load either format. Window layout, generation controls, and recently used directories are persisted between runs.

Choose **File → New Project…** and enter a name. The app saves a JSON manifest and uses the project's `images/` folder for generation. **Save Project As…** saves the current prefix in a new or shared folder. **Open Project…** applies saved settings and **Close Project** restores the standalone destination.

To edit an image, select a model labeled **Image-to-image**. Use **Add Images…** to attach local files and **Add Character…** to pick from the global character library. Character descriptions are included in the edit prompt, and characters with an image contribute a reference. The request needs at least one image. Drag entries to reorder them so the first image is the base image. The model determines how many images the request can include.

## Reference to Image

Run `venice-ai-reference-to-image` or `python venice-ai-reference-to-image.py`
from a source checkout. Choose **New Project…** and name the project. Use **Add Character…** for shared or project-local
characters, **Add Image…** for local files or **MediaMan…** for remote images.
The app downloads MediaMan character views during generation. Enter a prompt, select
a model and choose a **Destination**. **Generate** saves the request, sends
it with Venice safe mode disabled and writes a new PNG.
**Open Project…** restores the prompt, ordered references
and results from `project.venice-reference-to-image-project.json`.

See the [Reference to Image user manual](docs/venice-ai-reference-to-image-user-manual.md)
for character selection, image order and project storage.

## Image Editor

For the illustrated walkthrough, including iterative edits, revision history,
saving images and command-line operation, see the [Image Editor user manual](docs/venice-ai-image-edit-user-manual.md).

Start the standalone editor:

```bash
venice-ai-image-edit
```

1. Select **Open Image** and choose a PNG, JPEG, or WebP file.
2. Choose a Venice editing model. **Refresh Models** loads the current image-editing models, output constraints and base prices. The selector marks models Venice identifies as uncensored with **[Uncensored]**. FireRed is the initial default.
3. Choose a supported resolution and aspect ratio. **Safe mode** controls Venice's blur setting and starts off. Describe an edit in the prompt field and select **Apply Edit** (or press `Ctrl+Enter`).
4. View the result beside the original. The **Compare with** selector can instead show the previous revision for a closer comparison of the last edit.
5. Enter another prompt and apply it. The selected revision is the source for the next request.
6. Use **Undo**, **Redo**, **Reset to Original**, or the edit history to revisit earlier images. Editing an earlier revision creates another history entry, preserving the other revisions.
7. Use **Save Image As** to export the selected revision as PNG, JPEG, or WebP.

The editor flags results Venice reports as blurred. If an edit has no visible detail, the previous revision stays selected. The original and generated revisions are held in memory for the current session. Save the revisions you want to keep before opening another image or closing the editor. The displayed base price excludes any input-image or prompt-enhancement charges.

### Command-line image editing

The same editing module works independently of the GUI:

```bash
venice-ai-image-edit --list-models

venice-ai-image-edit --input original.jpg --output edited.png \
    --model firered-image-edit \
    --prompt "Replace the gray sky with a warm sunset" \
    --prompt "Remove the telephone wires"
```

Repeating `--prompt` applies each instruction to the previous result. The output is saved after each successful edit, so a later request failure leaves the last completed image available. Use `--help` to see the other options. Python applications can also import `edit_image`, `fetch_edit_models`, `EditImage`, and `EditSession` from `modules.image_edit` without importing Qt.

## Image to Text

Open an image, choose a Venice vision model, and review the estimated USD cost
before sending it. The default model is **Venice Uncensored 1.2**. Edit the
instructions to request a caption, alt text, or a transcription of visible
text. The app asks for Markdown, displays a colorized preview, and saves
standalone HTML stories. **Copy Text** copies the original Markdown. Save frequently used
instructions as named custom prompts in the desktop app. Create a project by
entering a project name. The app copies successfully
described images into `images/` with numbered project filenames
starting at revision `r01` and saves numbered stories in
`html/`. Browse prior images and results in
**Project History**. Drag and drop images onto the preview while a project is
open. Save project-specific model, prompt and token settings, or
use **Save Project As…** to create an independently named copy. The desktop app also remembers
your last model, token limit and image source directory across restarts, and
preselects the loaded image when you reopen the file picker.
Choose the description display font and size from **Settings → Description Font…**.
**Highlight words** is on by default in **Describe**. Clear it to see the
original Markdown. Clear **Word frequency table** to skip counting matches.
Use **Dictionary → Import Dictionary…** to copy a JSON dictionary into
your library. Choose **Dictionary → Use Dictionary** to select it in Image
to Text, Image Browser and Illustrated Story. The project manifest keeps the original response.

Use **Directory Catalog** or **File → Scan Directory…** to open a folder and
its subfolders. The app loads an existing `image-descriptions.sqlite3` first,
shows saved descriptions, and queues images with new relative paths. Enter optional
**Additional instructions** to customize the suggestions within the catalog's
JSON format. Directory scanning and analysis run in background threads, with
live queue, progress, and current-request elapsed time updates. Preview images and completed suggestions
during analysis. Right-click a row to open the file in your default image viewer
or move it to the system Trash when the queue is idle. After generation finishes
or stops, use **Edit → Unselect failed items** to clear **Include** for failed
rows. To move several files to Trash, check **Delete** on each row, choose
**Edit → Delete selected items**, and confirm. Edit the suggestions and choose
**Approve & Apply…** to rename the included images in their own folders and
store their descriptions,
SHA-256 fingerprints, and relative image paths in
`image-descriptions.sqlite3` in the scanned directory.
With a project open, select a **Saved** row and choose **Edit → Copy to Project**.
The app copies the approved image and description, saves the project, and opens
the new entry in **Describe**.

```bash
venice-ai-image-to-text
```

See the [Image to Text user manual](docs/venice-ai-image-to-text-user-manual.md)
for the desktop workflow, model listing, and CLI estimates without uploading
an image.

## Image Browser

Open **Venice AI Image Browser** from the applications menu or run
`venice-ai-image-browser`. Choose **Open Catalog…** and select the
`image-descriptions.sqlite3` file created by **Approve & Apply…** in Image to
Text. You can also pass the folder containing the catalog at launch.

```bash
venice-ai-image-browser ~/Pictures/Photos
```

Search filenames and saved descriptions, then select an image to view its
colorized HTML description. Use **Reload** after applying new suggestions.
The browser reads the database
and linked files locally. See the [Image Browser user manual](docs/venice-ai-image-browser-user-manual.md).

## Character Editor

Launch the standalone character generator and library manager.

```bash
venice-ai-character-editor
```

You can also pass an existing video, slideshow, Suno music or Reference to Image project JSON file on the command line, or choose **Open Project…** in the editor. Use **Global Library** for reusable characters and the project library for characters specific to that production. Use **Character Editor…** in the Video Generator, Video Project Builder, Music Slideshow or Reference to Image to open the current project’s library.

For an object such as a chair or table, choose **New Character**, enter a name and check **Single image**. Use **Import…** for an existing image, **Generate Image** for a text prompt or **Generate from Image…** for a reference. Review the result and choose **Save Character**. [Single-image workflow](docs/venice-ai-character-editor-user-manual.md#use-a-single-image-for-an-object)

For a three-view design, follow these steps.

1. Select a character or choose **New Character**. Enter its name, description and generation prompt.
2. Select **Refresh Models** beside the API key to update both model lists and the USD estimates for the front, all three views and missing views. Look for **[Uncensored]** on models Venice identifies as uncensored. Choose the models, aspect ratio and front resolution. **Safe mode** controls Venice's blur setting. Use **Generate Front** to review a design or try a revised prompt. Select **Use front prompt as written** to send only the text in **Generation prompt** for the front. Select **Generate Missing Views** to complete the character from the reviewed front, or **Generate All 3 Views** to create a new turnaround in one operation.
3. Choose **Generate from Image…** for any view to create that angle from an existing character view or a local image file. Select **Full Screen** under any image to inspect it and press **Esc** to return to the draft. Replace a view marked **no visible detail** with **Import…** or regenerate it. The editor stops a turnaround if the front image is blank. Choose **Edit…** to refine an image with the Image Editor's comparison, prompt and revision-history features. Choose **Use This View** to return the selected revision.
4. To use [MediaMan](#use-mediaman), select **MediaMan…** in any view to choose an existing image. Choose **Save views to MediaMan…** to set the folder and PNG base name for generated, imported or edited views. **Save Character** uploads the new images and saves their IDs locally. If a transfer fails, select **Save Character** again to retry the remaining views.
5. Global definitions stay under `~/.local/share/venice-ai-video/` and project definitions under `<project>/characters/`. Existing local libraries still use the adjacent `images/` directory. Reference-based video, slideshow, Reference to Image and Image Generator requests combine available views into one reference sheet per character. A single view is sent directly.

![Character Editor showing three character views](images/character-editor/01-turnaround.png)

Choose **File → Theme → Light** or **Dark** to change the appearance. The selected theme is remembered and also applies to the integrated view editor.

See the [Character Editor user manual](docs/venice-ai-character-editor-user-manual.md) for the illustrated workflow, scoped storage and compatibility with older characters.

## Video Generator

<p align="center">
  <img src="images/video-generator.png" alt="Venice AI Video Generator" width="75%">
</p>

Start the application:

```bash
venice-ai-video
```

1. Select **New…** and enter a name. *Harbor Light* creates `Harbor Light/Harbor Light.venice-render.json` in **Projects**. Edit **Project name** to change the filename of future renders. **Open…** reloads the project. **Save** stores the current form, and **Generate** saves it automatically.
2. Choose **Image-to-video** or **Text-to-video**. Use **Refresh Models** to fetch the current catalog. Check **Uncensored models only** to limit the list to models Venice marks as uncensored. If the filter hides your current model, choose a listed model before generating or clear the filter to restore your selection. [Venice applies content rules by video model](https://docs.venice.ai/guides/media/video-generation#adult-content).
   Choose **Aspect ratio** from the model’s supported values. The generator sends that value for each clip and its price quote. If the model determines framing from the source, the selector shows **Model default**. Use **Model Settings…** for resolution and other model-specific options. For image-to-video, choose a starting image. Reference-to-video models can also accept ordered **Reference images** within the displayed limit.
3. Under **Characters**, select **Choose…** to check one or more shared or project characters. Use **Character Editor…** to create or edit them. The generator reads the latest descriptions for each render. Models that support flat references receive one image per character with views, after any manually selected references. These images count toward the model limit.
4. Choose a **Clip length** and set **Multiplier**. A 5-second clip at ×3 requests three generations for one 15-second video. The total and clip count update as you edit. If the model has no published durations, the tool marks its suggested lengths as estimated. Choose **Automatic** to enter an exact total and let the tool combine supported lengths.
5. Use the default `video/` folder or select another folder under **Output destination**. Check **Next render** and describe the complete video in the prompt editor. Select **Generate**.

The generator uses a Venice chat model to divide the prompt into timed segments. It requests quotes when available, generates the clips in order and stitches them with FFmpeg. When you supply a starting image, the last decoded frame of each clip starts the next one. With references alone, each clip uses those references and its own prompt.

### Use MediaMan

On Linux, install the [MediaMan picker](https://github.com/muman613/mediaman) with `python -m pip install -e '.[picker]'` from the MediaMan checkout. Make the `mediaman` command available on your PATH or in `~/.local/bin`. Use a server with thumbnail support and unique upload filenames. Set `MEDIAMAN_URL` to its origin and, for a private CA, set `MEDIAMAN_CA_FILE` to the local certificate path before launching Venice.

Choose **MediaMan…** alongside **Starting image**, **Reference images**, or the final clip end image in **Model Settings…**. Use **Unlock & connect** for a saved MediaMan token, or enter your user token and choose **Connect and save**. Select a file to preview it, check the inputs in order and choose **Use selected**.

Choose **MediaMan…** beside **Output destination** to pick a writable container, folder and MP4 filename. **Generate** downloads the inputs and uploads the finished MP4 with a progress bar for each transfer. **Assemble Video** uploads the combined manual scenes. If a name is taken, MediaMan returns the assigned name, such as `scene (2).mp4`. If an upload fails, choose **File → Retry MediaMan Upload** to send the saved MP4 again.

Projects stay local. They store the server and resource IDs for remote media. MediaMan retrieves the token from GNOME Keyring. Manual scenes, retained intermediate files and pending uploads stay beside the project.

### Manual scenes

Check **Manual scenes** to write each clip's prompt yourself. Select a time range, enter the scene text and choose **Render Scene**. The editor sends only that text as the prompt, with selected image references supplied separately. It advances to the next scene for review and waits for another click. **Save** retains the scene drafts and the project keeps the clips in a separate scene folder. **Assemble Video** joins the matching clips locally.

For models that accept both inputs, choose a **Starting image** alongside **Reference images** or **Characters**. To start scene 1 from references alone, leave **Starting image** empty and check **Use previous frame**. Each later scene receives the preceding clip's last frame and the same references. You can enable this after rendering scene 1 and reuse that clip. Grok reference-to-video accepts references only.

To review an earlier plan, select **Load Scene Plan…** and choose its `*-segments.json` file. Match the model, mode and clip lengths first. The editor reconstructs the prompts using the current character and reference settings. If matching clips are beside the plan, you can choose to reuse them. Only reuse clips from the same inputs. Changing a scene's text requires a new clip for it and for any later scenes that depend on its last frame.

Venice evaluates each clip separately. **Preferred** indicates a local catalog preference. Only an explicit **uncensored** label indicates the catalog designation. The status log identifies the failed clip, the queue or retrieval step and the error Venice returned. A final job error stops polling. [Venice video errors](https://docs.venice.ai/guides/media/video-generation#errors)

Local videos use the project name and render number, starting with `Harbor Light-1.mp4`. The next render is `Harbor Light-2.mp4`, even after reopening the project or changing the output directory. The generator skips existing files. A failed generation leaves the index available for retry.

The project JSON stores the mode, model, model settings, image paths, character selections, output directory, duration choices and current prompt. Keep the project’s `characters/` directory beside its JSON when moving the project. The `renders` array records each completed video’s index, path, prompt, selected characters, clip lengths and individual segment prompts. **Save** and **Generate** copy external starting, reference and end images into `images/` beside the open JSON. This also works after changing **Projects** or moving the project folder. Use **Load Prompt** and **Save Prompt** to exchange TXT or Markdown files. Enable **Retain intermediate files** to keep the segment MP4s, continuation frames and segment plan in a separate folder beside the finished video.

For a worked example, see [Animate a scene](docs/Creator%20User%20Manual.md#7-animate-a-scene).

Some Seedance requests require explicit face-processing consent. If Venice returns that requirement, the application displays the provider's explanation and asks before resubmitting the request with consent.

## Video Project Builder

Start the scene-queue workflow with:

```bash
venice-ai-video-project
```

Open an existing project directly by passing its JSON path:

```bash
venice-ai-video-project "/path/to/my-video.venice-video-project.json"
```

For complete setup, authoring, generation, file-management, and troubleshooting
instructions, see the [Video Project Builder user manual](docs/venice-ai-video-project-user-manual.md).

Vocal isolation and local speech-to-text use Demucs and faster-whisper, which are
included in the shared `requirements.txt`. Manual SRT import, editing, and
export are also available.

On the **Project** tab, select **Refresh Models** beside **Video model** to update
the available scene and title models. **Tools → Refresh Models** runs the same refresh.

This application is intended for longer videos authored scene by scene:

1. Open an existing project or choose **New Project**. The wizard displays the suite project directory. Type a name or select an existing folder.
2. Describe the overall video style, then choose your video model, resolution, aspect ratio, and maximum segment length. For **Image-to-video**, choose a starting image or generate it from the first scene at render time. Each later scene starts from the previous scene's final frame.
3. Optionally choose an MP3 or WAV soundtrack and a title card with a caption. Supply a still image, leave it blank and choose a **Title image model** to generate a still from the overall style, or choose a text-to-video model to generate a video title. A soundtrack creates a scene queue sized to cover its duration.
4. Select **Create Project** to save the project JSON and open the editor. On **Music & Subtitles**, import an SRT or enter lyrics, extract vocals and align the subtitles.
5. On **Scenes & Characters**, select any recurring characters. **Reference-to-video** needs a selected character with an image for each new clip. Choose **Plan Scene Prompts…** and add an optional **Planning brief**. Select **Plan Prompts**. The Venice text model uses the style and lyrics overlapping each scene to draft a moving shot. Review the saved prompts before rendering. [Scene planning guide](docs/venice-ai-video-project-user-manual.md#plan-scene-prompts-from-lyrics)
6. Open **Preview** to check the scene's input thumbnails and reference limit. Use **Add Character…** or **Remove Character…** to edit the cast. Double-click a thumbnail to open it in the default viewer. Choose **Render Settings…** to review the planned prompt and output. [Preview scene inputs](docs/venice-ai-video-project-user-manual.md#preview-scene-inputs)
7. Select **Estimate Cost** for a live Venice quote. **Start Generation** saves and renders the project. Reusable scenes are stored in `video/scenes`, final videos in `video/output`, and lyrics and subtitles in `metadata`.
8. Select a scene and open **Player** to play its saved MP4. Choose another scene from the list or use **Preview Selected Scene** in **Scenes & Characters**. [Scene playback controls](docs/venice-ai-video-project-user-manual.md#preview-a-scene)

To keep character references and carry motion across a cut, select a compatible **Reference-to-video** model for the next scene, check **Use previous frame** and select the characters. **Preview** shows the starting frame and the character inputs together. [Combine character references with the previous frame](docs/venice-ai-video-project-user-manual.md#combine-character-references-with-the-previous-frame)

For **Wan 3.0 Reference**, check **Use previous frame as reference** to send the preceding frame as `@Image1` alongside character images. For a fixed opening image, choose **Wan 3.0 Image-to-video**. [Wan 3.0 workflow](docs/venice-ai-video-project-user-manual.md#continue-with-wan-30)

To extend a rendered clip, choose **Add Scene** and select an **Image-to-video** model under **Scene model** for the new scene. Write its prompt and check **Start frame · Previous scene** in **Preview**. The builder reuses the saved clip and sends its final frame to the new model. [Continue a rendered scene](docs/venice-ai-video-project-user-manual.md#continue-a-rendered-scene-with-another-model)

To change the full soundtrack plan, use **Rebuild from Audio**, then **Plan Scene Prompts…**. Planning replaces every video scene prompt using the current timing, including prompts for scenes with cached clips.

Video Project Builder and Music Slideshow skip any line containing square-bracketed text when importing `.txt`, `.md` or `.markdown` lyrics. This includes inline directions and Markdown links. Keep sung lines on separate lines from directions.

Imported media keeps its original name when available. The builder reuses identical files and adds a numeric suffix to conflicting filenames. Each render or vocal extraction uses its own temporary subfolder.

When an existing project has misplaced files or missing resource folders, the
organizer offers a destination dropdown for each recognized file. You can also
open it from **File → Organize Project Files…**.

Loading a project immediately scans its expected scene files and marks valid,
correctly timed clips with checkmarks. Cost estimates exclude those reusable
clips and quote only scenes that are missing or invalid.

## Music Slideshow

Launch the soundtrack-driven slideshow editor with:

```bash
venice-ai-slideshow-project
```

To reopen a saved project directly, pass its JSON file:

```bash
venice-ai-slideshow-project "/path/to/song.venice-slideshow-project.json"
```

Choose **File → Theme → Light** or **Dark** to change the appearance. The application remembers your choice.

1. Create a project, choose the WAV or MP3 soundtrack, and set your preferred seconds per slide. The editor builds a slide plan covering the song. Choose the aspect ratio, overall visual style, and Venice text-to-image and reference image models. **Refresh Venice Models…** retrieves the currently available selections.
2. On **Slides**, enter each scene's prompt, adjust its duration, and select recurring characters from the global or project-local library. Use **Character Editor…** to create or refine them, then **Reload Character Library** to refresh the selections. Automatic mode uses the selected characters' reference images when available. You can also specify text-to-image, reference-to-image, or use **Choose Image or Video…** for a local still or MP4.
3. Use **Generate / Regenerate Selected** to create or replace a scene, or **Generate Missing Images** to fill empty slides. The final slide automatically adjusts to cover the rest of the song.
4. On **Lyrics & Subtitles**, import the lyrics file from Suno or paste the lyrics. Extract the vocal stem using Demucs, then generate timed subtitles with Whisper and review the editable SRT. You may also import a vocal stem or an existing SRT file.
5. On **Title & Render**, check **Include an opening title card**. Use **Choose Image or Video…** for a local image or MP4, or generate a still background from a prompt. Add a caption and set its placement, font and size. Choose a transition, output resolution and whether to burn in subtitles.
6. Select **Generate Missing Images & Render Video**. Venice generates missing stills and FFmpeg assembles the slideshow with the original soundtrack. **Open Rendered Video** opens the finished MP4.

<p align="center">
  <img src="images/slideshow-project/title-render.png" alt="Music Slideshow showing a five-second MP4 title with a caption and a quarter-second fade" width="85%">
</p>

### Choose image models and safe mode

On **Soundtrack & Style**, select **Refresh Venice Models…**. Both lists
show models Venice marks **[Uncensored]** first. Choose a **Text-to-image
model** for stills and title backgrounds and a **Reference image model**
for scenes that use character images.

**Safe mode** controls blurring for images Venice classifies as adult content.
Choose **Off** to request unblurred images, **On** to request blurring, or
**Use API key setting** to inherit your key's preference. This is the default
for new projects and projects saved before the setting was added.

Select **Save Project** to keep your choice. **Safe mode** applies to new
requests. Select **Generate / Regenerate Selected** to replace a saved scene
using the new setting.

![Soundtrack and Style with both uncensored model labels and Safe mode set to Off](images/slideshow-project/image-settings.png)

### Build a slide plan without timed lyrics

**Build Slide Plan** divides the soundtrack into intervals using **Seconds per
slide**. With no song-relative SRT, choose **Open Lyrics & Subtitles** to
generate or import captions, **Build Timing Only** to create the intervals
immediately, or **Cancel** to keep the current plan. Opening the subtitle
editor also preserves the existing slides.

![Missing SRT alert with options to open the subtitle editor, build intervals or cancel](images/slideshow-project/missing-srt.png)

An SRT supplies caption timing. On **Slides**, enter an image prompt or select
media for each interval. The app combines the scene prompt with **Overall visual
style** when requesting a still.

### Play a title video before the music

On **Title & Render**, select the MP4 with **Choose Image or Video…**.
The preview shows the first frame with your caption. The title plays
silently for the full clip duration. **Title duration (before music)**
shows the length automatically. For a still title, you can set the duration.

The soundtrack starts at the first slide, after the title ends. Song
subtitles shift by the same interval. For a short fade through black,
choose **Fade in / fade out** and set **Transition duration** to **0.25 s**.
The title fades out over its last quarter second and the first slide
fades in over its first quarter second. This setting also applies to
the other slides.

### Plan image prompts from timed lyrics

1. Set the slide durations on **Slides**. For a vocal song, use **Lyrics &
   Subtitles** to generate or import the song-relative SRT. For an instrumental,
   use an overall visual style or a planning brief.
2. On **Slides**, choose **Plan Image Prompts…**. Enter a **Planning brief**
   describing the story and recurring subjects. The app also uses **Overall
   visual style**, the title prompt, existing slide directions and selected
   character descriptions.
3. Choose **Plan Prompts**. The number on the button shows how many prompts
   the planner will write. Venice's default text model uses credits for this
   step. By default the app fills blank prompts. Choose **Replace existing
   prompts** to revise them. Slides with a local image or MP4 keep their media.
4. Review and edit the saved prompts before generating images.

![Plan Image Prompts dialog with a brief for 29 slides](images/slideshow-project/plan-image-prompts.png)

Each slide gets one scene for its entire display window. For example, a slide
from 10 to 20 seconds uses all lyrics overlapping that interval. A line that
spans 20 seconds gives context to both adjacent slides. The slide change stays
at 20 seconds. During instrumental gaps the model uses the surrounding scenes.
The opening title plays before the song and adds no offset to the planning times.

### Save and replace generated scenes

The app saves each completed scene immediately. For example, the first slide
in Harbor Light uses `images/Harbor-Light-slide-1.png`. The project remembers
that image when you reopen it or change the prompt, style or model. Moving
slides renumbers the generated files when you save. Opening an older project
recovers matching images from the previous cache when available.

**Generate / Regenerate Selected** archives the previous scene in
`images/archive/` after the replacement passes validation. A failed request
or blank image leaves the current scene in place. **Generate Missing Images**
and rendering reuse saved scenes.

![Slides showing the saved numbered scene and its preview](images/slideshow-project/slides.png)

### Use a Video Generator clip in a slideshow

1. If your project is `~/Music/The-Remnants-Of-Amalek`, set **File → Storage Settings… → Projects** to `~/Music`.
2. In Music Slideshow, choose **New Project** and enter `The-Remnants-Of-Amalek`. The app creates `The-Remnants-Of-Amalek.venice-slideshow-project.json` beside the existing `.venice-render.json`. If a slideshow already exists, choose **Open Project** and select the slideshow JSON.
3. On **Soundtrack & Style**, choose a WAV or MP3. On **Slides**, select a row, choose **Choose Image or Video…** and select `video/The-Remnants-Of-Amalek-1.mp4`. The app references the existing clip in place and previews its first frame.
4. Set **Duration** and choose **Save Project**. During rendering, a longer clip ends at the slide boundary. A shorter clip holds its last frame. The selected soundtrack supplies the audio. The final slide fills the remaining soundtrack time.

Choose **Crossfade**, **Dissolve**, fades through black or white, directional wipes and slides, circle and radial effects, horizontal or vertical opening effects, **Pixelize**, or **Horizontal blur** for transitions between slides. **Fade in / fade out** applies the effect at both ends of each slide, and **Cut (no transition)** switches directly between slides. The effect is saved with the project and also applies from the opening title to the first slide.

For transitions such as crossfades and wipes, FFmpeg blends the next slide into the end of the outgoing slide, limiting the transition to half the duration of either neighbor. For an incoming MP4, the first frame appears during the transition and motion starts at the slide boundary. A zero-second duration produces cuts. The planned slide boundaries, soundtrack length and title-related subtitle offset are preserved. Existing projects default to their previous fade behavior. Render again to try a different effect using the cached images.

Projects retain imported media, generated stills, settings and slide prompts. Local characters live under `characters/`. New slideshows save the final MP4 as `video/output/<prefix>-slideshow.mp4`. Older slideshows retain their original output filename. The app stores lyrics in `metadata/slideshow-lyrics.txt`, song-relative subtitles in `metadata/slideshow-song.srt`, and video-relative subtitles in `metadata/<project-name>-rendered.srt`.

Image generation uses the [configured Venice credential](#api-key-configuration). Projects using only local stills and MP4 clips can render with FFmpeg alone. The shared `requirements.txt` includes the packages for optional vocal isolation and lyric alignment.

## Non-linear Video Editor

![Non-linear Video Editor with a media bin, rendered preview, and multitrack timeline](images/nonlinear-video-editor/editor.png)

Start the standalone editor:

```bash
venice-ai-nlve
# Optional: open an existing timeline
venice-ai-nlve path/to/film.nlve.json
```

1. Select **Import media…** to populate the media bin with local videos, still images, and audio recordings.
2. Double-click an asset or choose **Place selected asset…**. Select a compatible track, timeline start, duration, and source-in point where applicable. Use **Playhead** or **Append** for quick placement.
3. Drag clips on the timeline to reposition them. Double-click a clip to edit its trim, effect, or audio gain. Click the ruler to set the playhead, then select **Split at playhead** to split the selected clip.
4. Add lanes with **Add track…**, create a **Color screen…**, **Title card…**, or **Subtitle…**, or import an SRT from the **Clips** menu. Use **Ripple cut…** to remove time across all tracks while maintaining synchronization.
5. Double-click an audio or video clip with sound to set **Audio gain**, **Fade in**, **Fade out**, **Reverb mix** and **Reverb decay**. Select **Build preview** to prepare the edited tracks silently. During playback, use **Audio Mixer** to adjust each video or audio track’s volume and stereo balance, or click a lane’s **On/Off** or **Solo** button. Mixer and enable settings are saved and affect export. Solo is a temporary playback audition.
6. Save the editable project as `.nlve.json`. New timelines store imported media in `video/`, `audio/` and `images/` inside the project. Choose **Render MP4…** to export an H.264 video with AAC stereo sound. Set the frame dimensions in **File → Output size…**.

Local editing and rendering require FFmpeg, FFprobe and the shared Python
environment, including PyAV for interactive preview. No Venice API key is needed. See the
[Non-linear Video Editor user manual](docs/venice-ai-nlve-user-manual.md)
for track ordering, source-file references, clip placement and export details.

## Suno Music Project

<p align="center">
  <img src="images/suno-music-project/09-completed-project.png" alt="Suno Music Project Takes tab with two downloaded performances and playback controls" width="85%">
</p>

See the [Suno AI Music Project User Manual](docs/suno-ai-music-project-user-manual.md)
for the complete workflow with screenshots, API setup, project organization and recovery.
For account sign-in, remote authorization, and credential management, see the
[Suno OAuth setup guide](docs/suno-oauth-setup.md).

The music project application uses [Suno's official MCP service](https://suno.com/mcp)
and OAuth authorization through your existing Suno account. Start the GUI:

```bash
suno-ai-music-project
```

Select **Connect / Refresh Models** to sign in to Suno and load the models available
on your account. In **Settings → Suno Authorization Browser…**, select a Google
Chrome profile to use for future logins or choose the system default browser.
Use **Cancel Connection** to stop a pending browser sign-in. OAuth credentials are stored privately in the user's local data
directory, outside the projects. For terminal setup, run `suno-library login`.
If the browser is on another computer, run `suno-library --no-browser login`
and paste the callback address into the terminal after completing sign-in.

Choose **New Project…** and name the project. In **Song Draft**, enter a description
in Simple mode or lyrics and style in Custom mode. Choose MP3, WAV, or both,
and select **Generate Songs (2 takes)**. The app opens **Takes** to show progress,
downloads and playback controls.
Download availability and credits depend on your Suno plan, and the application
asks for permission if Suno requires a download credit.

Choose **Suno Library…** on the top row or **File → Suno Library…** to browse
your account. Open or create a project before downloading tracks. Choose
MP3 or WAV, filter by **Free to download** or **Requires credit**, and click
**Created** or **Duration** to sort. Select one or more tracks and choose
**Download Selected**. The app asks before spending a credit and saves audio
in `audio/` and available lyrics in `text/`. Imported tracks appear in **Takes**.
See the [library import workflow](docs/suno-ai-music-project-user-manual.md#import-tracks-from-your-suno-library).

To prepare a song with Venice AI, enter the song idea in **Song prompt**. Select
**Refresh Models** beside **Venice text model**, choose a text model, and select
**Generate Lyrics and Style**. The application uses the shared [Venice credential](#api-key-configuration) and can prompt to unlock the keyring when needed.
The lyrics and music style are filled in together and the editor switches to
Custom mode. Review and edit either field before selecting **Generate Songs (2 takes)**.
For an instrumental song, select **Instrumental** and use **Generate Music Style**.
The project remembers the Venice model and original song prompt along with the
editable draft and the resulting Suno generation history.

Select a downloaded take and open **Cover Art**. Edit the suggested prompt and
choose **Generate Cover** to create artwork with Venice. The app saves the JPEG
under `images/` and embeds it in the MP3. For a WAV-only take, FFmpeg creates a
local MP3 from the WAV. Use **Embed Saved Cover** to repeat the tagging offline.
See the [cover art workflow](docs/suno-ai-music-project-user-manual.md#generate-cover-art).

Each project has a portable `<name>.suno-music-project.json` manifest which records
the draft, requests, clip IDs, statuses, and relative audio and cover paths. Audio files are
stored under `audio/`. Saving a vocal draft exports `metadata/lyrics.txt`, and each
generation with custom lyrics saves a numbered lyrics file (for example
`metadata/Northern-Lights-001-lyrics.txt`). These UTF-8 files contain the sung lines
and can be selected with **Import Lyrics** in the Venice AI Video Project.
Use the numbered file that matches the chosen soundtrack. Use
**Resume / Download** to continue a saved request after an interruption, or to
repeat a missing download. The application retains the original generation's
idempotency key so a retry within Suno's 24-hour window reuses the same request.
Select a saved take to play it in the GUI or open the project folder.

For drum accompaniment, open **File → Guitar to Drums…**, select **Import Guitar WAV…**,
then **Generate Drums**. Suno creates a cover and splits out the drums. The app
aligns the drum stem to the original guitar and exports a separate WAV that starts
at the same timeline position. The workflow uses FFmpeg and Suno credits. See the
[guitar-to-drums workflow](docs/suno-ai-music-project-user-manual.md#generate-drums-from-a-guitar-recording)
for manual alignment when the cover changes the bar structure.

## Audio Post-Processing

<p align="center">
  <img src="images/audio-post-processing/timeline.png" alt="Audio Post-Processing timeline with stereo source and stem waveforms and a second positioned recording" width="85%">
</p>

Start the application:

```bash
venice-ai-audio-post-processing
```

1. Select **File → New Project…** or **New from audio…**, and choose one or more recordings. The app creates a unique folder in **Projects**. Use **Import audio tracks…** to add more files.
2. Choose a recording, use **Position…** or **Move to playhead** to arrange it, then choose a four- or six-stem Demucs model and **Extract stems** to separate that recording if desired.
3. In **Timeline**, click to seek or drag to select a time range on the synchronized left and right waveforms. Choose the playback target and **Play selection**, with optional looping.
4. Select an edit scope and use **Split**, **Silence**, **Ripple cut**, **Trim**, or fades. Undo and redo timeline edits, and export just the selected audio if desired.
5. In **Mixer**, adjust gain, balance, mute and solo for each track, and apply noise reduction, bass/presence/treble EQ, frequency filters, and compression.
6. Open **Graphic Equalizer** and choose a track to adjust ten frequency bands from 31.5 Hz to 16 kHz. Choose a built-in **Preset** for vocals, drums, bass, guitar, piano, spoken voice or the full mix, and use **Save preset…** to keep a custom curve for other projects. Use **Bypass graphic EQ** for comparison and **Reset to flat** to zero the band gains.
7. Select **Render & play mix** or **Preview selected track**. Watch the live playback spectrum and adjust graphic EQ while listening. Use **Play recording source** to hear and analyze the selected source reference.
8. Use **File → Save Project**, **Export mix WAV…** and **Export processed stems…** to retain the editable project and resulting audio. The File menu also provides **Open Project…** and **Quit**.

Select **Help → About Audio Post-Processing…** for the application information and author credit.

All audio processing is local. The shared requirements include PyQtGraph for waveforms and spectrum graphics and PyAV for live EQ filtering. A first separation may download model weights. The six-stem model adds guitar and piano to vocals, drums, bass and other, and separation quality varies with the recording. Timeline edits are non-destructive and saved with their undo and redo history. Outputs are stereo 44.1 kHz, 24-bit WAV with peak protection. See the [Audio Post-Processing user manual](docs/venice-ai-audio-post-processing-user-manual.md) for control details, project storage and troubleshooting.

## Suno Library CLI

Use the same Suno account and saved Chrome profile configured in the Music
Project GUI to browse your complete finished-song library from a terminal.
The list and search results show each song's ID, creation date, duration
(`MM:SS`), and title.

```bash
suno-library login
suno-library list
suno-library list --downloaded
suno-library search "A Perfect World"
suno-library export --format csv -o songs.csv
suno-library sync --with-lyrics
suno-library list --offline
suno-library versions "A Perfect World"
suno-library check-download "A Perfect World" --version 1 --format both
suno-library download "A Perfect World" --version 1 --format both --free-only
suno-library play TRACK_UUID
```

Downloads support MP3 and WAV according to your Suno account. Use `--free-only`
to skip credit-required downloads, or approve a credit in the terminal when
prompted. Use `versions` to see numbered title matches and `--version` to choose
one. The numbers describe library matches ordered by creation time and UUID.
Audio is stored under the local Suno library's `audio/` directory with the song
title and track UUID in the filename, plus a version label when requested.
Use `--directory` to choose a different destination. Playback uses `ffplay`
from FFmpeg and works offline with saved audio. See the
[Suno Library CLI manual](docs/suno-library-user-manual.md) for account
switching, exports, download eligibility, and local playback.

## Classic one-minute video generator

<p align="center">
  <img src="images/video-classic.png" alt="Venice AI Classic One-Minute Video Generator" width="75%">
</p>

Start the classic workflow:

```bash
venice-ai-video-classic
```

This legacy, model-specific workflow always creates a one-minute video as four sequential 15-second, 1080p Wan 2.7 image-to-video clips:

1. Select the starting reference image.
2. Choose the final MP4 path.
3. Describe the complete one-minute video.
4. Select **Generate**.

The prompt is divided into four segments. After each clip, FFmpeg extracts its final frame and uses it to start the next clip. The four results are then concatenated into the final MP4. Segment MP4s, continuation frames, and the generated segment JSON are written beside the selected output.

Use `venice-ai-video` for new projects that need live model selection, text-to-video support, variable duration, reference images, cost quotes, or optional intermediate-file cleanup. The classic tool remains useful for a predictable Wan 2.7 one-minute workflow.

## Text Colorizer

Run `venice-ai-colorizer` or start `python venice-ai-colorizer.py` from the
source checkout. On **Text**, select **Plain text** or **Markdown (.md)**,
enter a passage and click **Colorize Text** to see the result in **HTML**.
This works without a project. Use **Save Text…** on **Text** to save the
original passage as a UTF-8 `.txt` or `.md` file.

Choose **Font**, **Size** and a **Light** or **Dark** background above the
tabs. The preview and exported HTML use these settings. Each project remembers
its choices. New projects use the default font and size on a light background.

For a batch, choose **File → New Project…**, then use **Add Files…** or
**Add Directory…** to queue `.md`, `.txt`, `.html` and `.htm` documents.
Select a **Dictionary** and click **Convert Queue**. Each report goes into the
project's `html/` folder. The app saves progress automatically so you can
resume with **File → Open Project…**. Right-click a **Queue** row to choose
**Remove from queue** or, for a completed report, **View colorized text**.

**Convert Queue** rescans saved folders and processes new, queued and failed
documents. **Regenerate All** also rebuilds completed HTML reports using the
current dictionary and word frequency setting. To colorize HTML already in a
shared project, select its `html/` folder directly with **Add Directory…**.
The app copies those inputs to `html/sources/` and reserves separate report
names. Scanning the project root skips `html/`.

See the [Text Colorizer user manual](docs/venice-ai-colorizer-user-manual.md)
for dictionary management, report options and retries.

## Text to Speech

Start the application:

```bash
venice-ai-tts
```

### Convert a passage without a project

1. Open **Text** and type or paste a passage. Choose a **Model** and **Voice**.
2. Enter a **Filename** such as `harbor` or `harbor.mp3` and choose an existing **Destination directory** with **Browse…**.
3. Click **Convert Text**. The app saves `harbor.mp3` and the original passage as UTF-8 in `harbor.txt`, then opens **Player** and starts playback. If either name is in use, choose a different name. **Cancel** stops after the current request and discards unfinished output.

The **Text** tab works independently of an open project and its queue settings.

<p align="center">
  <img src="images/text-to-speech-text.png" alt="Text tab with a passage, model, voice, filename and destination directory" width="75%">
</p>

### Narrate a queue

<p align="center">
  <img src="images/text-to-speech.png" alt="Queue tab with two nonadjacent documents selected and the MP3 destination inside the project" width="75%">
</p>

1. Open **Queue** for a standalone batch or choose **File → New Project…** and enter a name. The app creates or reuses the named folder and adds `project.venice-tts-project.json` and an `audio/` directory.
2. Use **Add Files** to select individual documents or **Add Directory** to scan a folder and its subfolders. Both accept `.txt`, `.md`, `.html` and `.htm`. Each file appears once. You can add more files or directories before converting.
3. Select a row and choose its **Model** and **Voice**. New files start with the displayed settings. Selecting another row restores its own choices. For HTML, enable **Review extracted HTML text** to edit the extracted text before narration.
   - **Apply Model to All** sets the displayed model for every document. Each document keeps its voice if the model supports it. Otherwise, it uses the displayed voice.
   - **Apply Model and Voice to All** gives every document the displayed model and voice. Both actions queue changed documents for conversion and preserve each document’s HTML review setting.
4. Check **Output MP3** for the selected file. If two files share a name, the app assigns distinct filenames such as `chapter.mp3` and `chapter-2.mp3`. Projects write to their own `audio/` folder. For standalone queues, **Choose Output Directory** changes the destination and requeues the documents.
5. Select **Convert Queue** to start. Unlock the shared keyring if prompted. The app converts queued files and retries failed files already in the list. At the end of the batch, **Player** opens the last MP3 successfully generated in that run.
6. Select **Regenerate All** and confirm to narrate every document in the queue again, including completed ones. Each document keeps its model, voice, HTML review setting and MP3 filename. Venice may charge for each new request.

**Stop Queue** stops conversion after the current request returns. If an HTML review editor is open, close it to finish stopping. The app discards unfinished audio and queues the interrupted document. Use **Convert Queue** to resume from the start of that document.

To start with an empty set of recordings, wait for the queue to stop and click **Clear Output and Regenerate** beside **Output directory**. Confirm to permanently delete the queue's assigned MP3s, including recordings from earlier attempts, before sending new requests. Other files in the directory stay in place. If conversion fails, the deleted MP3 is gone. If a deletion fails, conversion stops and the documents stay queued.

Text to Speech scans a folder only when you select it through **Add Directory**.
To narrate only the HTML originals in a shared project, choose `html/original/`
directly. To pick up later additions, choose the directory again. Removed rows
stay out of the queue until you add those files or their folder again.

Right-click a row to act on that document. **Remove item from queue** keeps the source and MP3 on disk. **Delete source** asks you to confirm the exact path before moving the queued source to the trash. The row and any completed MP3 remain available. For a copied document the path points to the project copy. For a directly linked document it points to the original. Restore the file before regenerating it.

To remove several entries, Ctrl-click each row (Command-click on macOS) or Shift-click to select a range. Click **Remove** while the queue is idle. The source files and MP3s stay on disk.

Projects save automatically as you edit the queue and as conversions finish. **File → Save Project** also saves a standalone queue. **Save Project As…** copies the queue, documents and available recordings to the named folder.

To resume, select **File → Open Project…**. The picker starts in the shared project directory. Open the project's subfolder and select its JSON file. The app restores the queue without sending speech requests. Files inside the project use relative paths. New projects copy external documents into `markdown/`, `html/` or `text/` and keep the originals. Older queues can still reference external documents. A missing input stays visible as **Missing file**.

The app fetches Venice's speech catalog on startup. Use **Refresh Models** to update both tabs. The voice picker lists the selected model's voices and accepts custom IDs for models that support them. **Uncensored** on **Queue** shows the reported status or **Unknown** when Venice supplies no answer. If discovery fails, **Retry Models** keeps the last list available. The initial list includes Kokoro and ElevenLabs Turbo v2.5.

The app extracts readable text from UTF-8 Markdown and HTML, splits long documents into chunks and joins the results into one MP3 per document. It prefers native MP3 and uses FFmpeg to convert WAV responses locally. **Convert Queue** and **Regenerate All** preserve the previous MP3 if a conversion fails.

### Preview a queued document

Select a row in **Queue** and open **Preview**, the fourth tab. The app renders
`.md`, `.html` and `.htm` and displays `.txt` as plain text. For multiple
selections, the current row determines the preview. The path above the document
identifies the source used for narration, including the project copy when present.
Return to **Preview** after an external edit to reread the file.

Choose **Font**, **Size** in points and a **Light** or **Dark** background.
The default uses the document's font and size on a light page. Each project
remembers its choices. The preview is read-only and runs locally. Use
**Review extracted HTML text** on **Queue** to edit what the voice will read.

<p align="center">
  <img src="images/text-to-speech-preview.png" alt="The selected HTML file in Preview with DejaVu Serif at 16 pt and a dark background" width="75%">
</p>

### Listen to a recording

Select a completed queue row and click **Play in app**, or right-click it and choose **Play in app**. Choose **Play MP3** from the same menu to open the system's default audio player.

In **Player**, drag the slider to choose a starting position. Use **Pause** to hold the position, **Play** to resume and **Stop** to return to the beginning. Leaving the tab pauses playback.

<p align="center">
  <img src="images/text-to-speech-player.png" alt="Player tab showing an MP3, the playback position slider and Play, Pause and Stop controls" width="75%">
</p>

For a Debian package installation, diagnostics are written to
`~/.local/state/venice-ai-tools/venice-ai-tts.log` (under `$XDG_STATE_HOME` when
set). For a writable source checkout or per-user installation the log remains
in its installation directory. The app remembers the input location and voice preferences between runs. Standalone output starts in the shared Projects directory when available.

## Model listing helper

Run the command-line helper after configuring a Venice credential:

```bash
list-models
```

Despite its general name, this script currently filters the models response and prints formatted JSON only for entries whose metadata matches Wan 2.7. It is useful for inspecting the live fields, constraints, and identifiers returned for those models.

To save the output for inspection:

```bash
list-models > wan-2.7-models.json
```

## Optional environment variables

The defaults are suitable for most use, but long-running media jobs can be tuned through environment variables:

| Variable | Default | Used by |
| --- | ---: | --- |
| `VENICE_SEGMENT_MODEL` | `venice-uncensored-1-2` | Both video tools |
| `VENICE_IMAGE_VIDEO_MODEL` | `wan-2-7-image-to-video` | Main video tool |
| `VENICE_TEXT_VIDEO_MODEL` | `wan-2.5-preview-text-to-video` | Main video tool |
| `VENICE_VIDEO_TIMEOUT` | `1800` seconds | Both video tools |
| `VENICE_VIDEO_POLL_INTERVAL` | `5` seconds | Both video tools |
| `VENICE_VIDEO_MAX_HTTP_500_RETRIES` | `3` | Both video tools |
| `VENICE_FFMPEG_FRAME_TIMEOUT` | `120` seconds | Main video tool |
| `VENICE_FFMPEG_STITCH_TIMEOUT` | `900` seconds | Main video tool |
| `VENICE_SEEDANCE_CONSENT_TIMEOUT` | `900` seconds | Main video tool |
| `VENICE_TTS_TIMEOUT` | `180` seconds | Text to Speech |
| `VENICE_TTS_CHUNK_SIZE` | `1800` characters | Text to Speech |
| `VENICE_TTS_EDITOR` | system editor | HTML review editor |

Set overrides before launching an application, for example:

```bash
export VENICE_VIDEO_TIMEOUT=2400
export VENICE_TTS_CHUNK_SIZE=1500
venice-ai-video
```

## Troubleshooting

- **The application cannot find the API key:** Open **Venice AI API Keyring** to store or unlock the shared key. In environment mode, export `VENICE_API_KEY` in the terminal or provide it in a supported local credential file.
- **Video generation reports that FFmpeg is missing:** Install FFmpeg and confirm that `ffmpeg -version` succeeds in the active terminal.
- **A requested video duration is rejected:** Refresh the model list and choose a supported clip length. In **Automatic** mode, enter a total that can be composed from the listed lengths.
- **Model or pricing data is unavailable:** Confirm network access and API credentials, then use the relevant **Refresh** button. The applications retain fallback model IDs where possible.
- **A long TTS request times out:** Increase `VENICE_TTS_TIMEOUT` or reduce `VENICE_TTS_CHUNK_SIZE` before starting the application.
- **A generated response ends early:** Increase **Max tokens** in the Story Writer or ask the model to continue.

API calls can incur Venice usage charges. Review the displayed estimates and current Venice pricing before starting large image batches or multi-segment video jobs.
