# Venice.ai Tools

## From creative idea to finished media

**Write stories. Compose songs. Create images. Direct videos. Bring them all together.**

Venice.ai Tools is a collection of Python desktop applications that puts the
creative capabilities of Venice AI and Suno to work in practical multimedia
production workflows. It gives writers, musicians, visual artists, independent
filmmakers, content creators, and prompt engineers a way to develop an idea,
experiment with its creative direction, and carry it through to finished media.

The suite handles much of the repetitive production work involved in requesting
generations, organizing assets, coordinating audio and video, and producing
usable files. Creators can devote more of their attention to the story, the
performance, the imagery, and the final presentation.

Each application can be used on its own, and its outputs can become the starting
point for other tools in the collection. A song can become a music video, a
story can become a narrated production, and a single image can become the
opening frame of a cinematic sequence.

Each graphical tool provides a File menu with Quit and a Help menu with an
About dialog describing the tool and crediting its author, Michael Uman. The
View menu toggles full-screen mode with `F11`. The
File menu also provides Light and Dark themes, with the selected appearance
remembered for each application. The project editors use the File menu to
create and open their native projects. **File → Storage Settings…** configures
one shared project directory. The **Projects** dropdown lists the five most
recently saved roots across the suite. Saving the setting creates no project folders.
Apps can share a named folder. Each app adds its own manifest and any
missing `video/`, `audio/`, `images/`, `markdown/`, `html/` and `text/`
folders. To resume work, open that app’s existing project. See the [storage guide](../README.md#project-storage).

**File → Recent Projects** lists up to five project documents in order of
most recent use. Each editor stores its own history in its local settings.
The list includes only the editor's own project format, even in a shared
folder. A production timeline stays within its production session.

**File → Project Browser…** lists the folders under **Projects**. Search for an
editor or project name, inspect recent outputs and check references before
moving a folder. The browser can reopen a saved production cut with its take’s
lyrics. Each editor uses its usual loading behavior when launched.
See the [Project Browser user manual](venice-ai-project-browser-user-manual.md).

**File → Project Budget…** shows Venice request history across editors in
one folder. It separates reported charges from estimates, displays DIEM
independently and identifies unpriced requests. The record travels with the
project in `metadata/venice-budget.sqlite3`. [Project Budget](../README.md#project-budget)

The tools can share one Venice API credential through a dedicated,
password-protected native credential store. The **Venice AI API Keyring** manager
handles storing, migration, replacement, locking and unlocking through GNOME
Keyring on Linux, encrypted credentials in Windows Credential Manager, and a
dedicated macOS Keychain. Applications can request unlock when they need Venice access.
Local production workflows can continue with the credential store locked. See the
[Keyring user manual](venice-ai-keyring-user-manual.md) for setup and automation.

## Turn a song idea into a complete music video

Music is one of the most powerful examples of how the tools work together. An
independent musician can develop an original song, explore different
performances, create custom visuals, synchronize the lyrics, and render a video
ready to review and share.

1. **Develop the song.** The Suno Music Project can turn a creative brief into
   editable lyrics and a coordinated musical style using a Venice text model.
   Refine the words, mood, genre, instrumentation, and arrangement to suit the
   intended performance, or supply lyrics and style of your own.
2. **Find the right performance.** Generate two takes through Suno, listen to
   them in the application, and retain the versions you like. MP3 and WAV
   downloads, where available under the connected account, stay organized with
   the project and its corresponding lyric files. **Song Draft** holds the
   writing and generation controls. **Takes** shows downloads and playback.
   Use **Suno Library…** on the main window to browse tracks before opening a
   project. Sort by date or duration, filter by download cost and import selected
   audio and lyrics into an open project.
3. **Enhance the soundtrack.** Import recorded demos or generated music in Audio Post-Processing. Position recordings, separate vocals and instruments, adjust the mix and effects independently, and export the refined soundtrack.
4. **Establish the visual identity.** In **Cover Art**, generate a Venice image
   for a selected take and embed it in the MP3. For WAV-only takes, the app
   creates a local MP3. Generate illustrations, locations,
   portraits, and title artwork with Venice. Use the Character Editor to
   generate front, side and back views of recurring subjects, save character
   descriptions, and refine the art through successive prompt-driven edits.
   Reference-based generation combines the available views into one image per
   character so the model can see the character from several angles.
5. **Build the visual production.** Import the chosen soundtrack into the Video
   Project Builder or Music Slideshow. Both can prepare a timeline that covers
   the song, giving the creator a framework for introducing scenes, characters,
   imagery, and visual changes as the music unfolds.
6. **Synchronize and finish.** Import the lyrics. Both video editors skip lines
   containing square-bracketed text. Isolate the vocals with Demucs and use
   faster-whisper to help establish timing. Review the resulting
   subtitle cues, design a title card, and render an MP4 with FFmpeg using the
   original soundtrack and optional on-screen lyrics.

The **Suno Music Project** can also generate drum accompaniment from a guitar WAV.
It imports the original recording, requests a Suno cover and drum stem, and aligns
the separate drum WAV to the guitar's timeline. The project saves intermediate
files so alignment can be revised without repeating generation. See the
[guitar-to-drums workflow](suno-ai-music-project-user-manual.md#generate-drums-from-a-guitar-recording).

![Suno Music Project showing two downloaded performances in the Takes tab](../images/suno-music-project/09-completed-project.png)

*The Suno Music Project keeps songwriting, alternate performances, and file
downloads together. Screenshot from the application's offline demonstration.*

## Keep a music video production together

The **Production Project** manager brings a downloaded Suno take and its
generation lyrics into one portable folder. Open the recording in Audio
Post-Processing and publish successive mixes, then build an editable
NLVE timeline from the mix you choose. The timeline keeps that WAV and
its imported visuals when the production folder moves. See the
[Production Project user manual](venice-ai-production-user-manual.md).

## Enhance a recorded or generated performance

The **Audio Post-Processing** app brings local stem separation, waveform
editing, mixing and audio enhancement into a portable project. Import and
position multiple recorded or generated audio files. Work with each complete
recording or split it independently into four or six Demucs stems, including vocals, drums, bass and other
instruments, with guitar and piano available in the six-stem model.

The timeline groups recordings and their stems on a common time axis with
independent left and right waveforms. Each recording and its stems can be moved
together to a different start time.
Audition and loop selected sections, silence unwanted content on an individual
stem, split segments, apply fades, or cut and trim time across all tracks.
Edits and undo/redo history are retained in the project.

Each track has independent gain, balance, mute and solo, noise reduction,
three-band EQ, frequency cutoffs and compression. The ten-band graphic equalizer
supports live adjustment, built-in and user presets, and bypass. Monitor the
playback spectrum while adjusting the graphic EQ. Preview the selected track,
compare a rendered mix against the original, and export a peak-protected WAV
or individual enhanced stems for further production. The application keeps the
original and extracted audio in the project, with edit history and mixer
settings stored separately. The File menu provides the new, open, save and
quit commands. Processing requires FFmpeg and the shared Python environment, and
Demucs may download weights at first use.

![Audio Post-Processing timeline with synchronized source and stem waveforms](../images/audio-post-processing/timeline.png)

*A four-stem recording and an independent backing track positioned at three seconds.*

## Two ways to bring music to the screen

### Cinematic music videos

The **Suno Library CLI** can search and export the completed-song catalog, display each song's duration, retrieve lyrics, and retain a local searchable SQLite catalog using the Music Project's existing OAuth authorization and browser preference. It distinguishes same-title versions, checks whether a song requires a download credit, saves named MP3 or WAV audio with optional credit approval, and plays locally saved tracks with FFmpeg's `ffplay` player.

The **Video Project Builder** gives creators scene-by-scene control over a
long-form visual production. Choose an overall visual style and recurring
characters. **Plan Scene Prompts…** uses timed lyrics and an optional brief
to replace every scene prompt. The current queue determines the cuts and
the length of each shot. **Preview** shows render settings, input thumbnails,
character contact sheets and saved frames. Writers can edit the cast for a
scene and check its reference-image limit. **Player** plays the selected scene's saved clip and
keeps its scene selector in sync with the queue.
Text-to-video, image-to-video, and reference-to-video models open up different
approaches to visual storytelling.
The **Project** tab's **Refresh Models** button updates the video and title
image catalogs.
The project can generate an opening still or video title with its own selected
Venice model.

Each scene can inherit the project model or choose its own. An image-to-video
continuation starts from the final frame of the preceding clip, including a
saved reference-to-video or text-to-video shot. Compatible reference models
can also use the preceding frame alongside the selected character images.
Wan 3.0 Reference uses that frame as a visual guide in its first image slot. Each new
reference-to-video scene requires an image from a selected character.
Individual scene files are retained so valid footage can
be reused when revisiting a production.

This workflow is ideal for ambitious music videos, cinematic trailers, and
narrative sequences that benefit from movement and carefully directed scenes.

### Illustrated music videos and lyric videos

The **Music Slideshow** offers a resource-efficient way to produce a compelling
visual companion for a song. Generate a series of illustrations or photographs,
use character references for a coherent cast, or import existing artwork and
MP4 clips from Video Generator. Each
slide has its own prompt and duration, and the application adjusts the final
slide to complete the soundtrack.

Generated scenes use numbered PNGs in `images/`. The editor keeps them with
their slides and archives replaced artwork in `images/archive/`.

**Soundtrack & Style** shows Venice's **[Uncensored]** model labels after a
catalog refresh. The project saves its **Safe mode** choice for generated
slides and title backgrounds.

**Build Slide Plan** sets the interval for each slide. If song-relative
subtitles are missing, the editor offers to open **Lyrics & Subtitles** or
build a timing-only plan. Scene prompts and local media are selected on **Slides**.

An opening title can be a still or a silent MP4. The song and timed lyrics
start after the title finishes. Adjustable FFmpeg transitions connect the
title and slides. Choose cuts, fades, crossfades, dissolves, wipes,
slides, and other effects with a project-wide duration. The transitions fit inside
the existing slide timeline, preserving soundtrack and lyric timing. By using still
imagery and local assembly, this workflow can reduce generation costs and make
visual storytelling accessible even for projects where generating every second
as motion video would be expensive. A
slideshow made entirely from existing images and clips can render locally without Venice
generation requests.

**Plan Image Prompts…** uses a Venice text model to write a scene for each
slide's full display time. The visual brief, style and overlapping lyrics
guide the composition. The slide durations determine when images change.

This makes it especially attractive for lyric videos, illustrated ballads,
concept albums, acoustic performances, and frequent music releases.

## Assemble and edit finished media

The **Non-linear Video Editor (NLVE)** brings existing video clips, still
images, voice recordings and music together on an editable multitrack
timeline. Its media bin keeps source files available for reuse. Place and
trim clips with timing dialogs or drag them to new positions on the timeline.
Create additional video, still, audio and subtitle tracks, add solid colors and
text title cards, and apply per-clip visual effects. Split clips at the
playhead or remove a time interval across all tracks with a ripple cut.

The editor mixes embedded video sound with independent mono or stereo audio
clips, supports SRT subtitle import and prepares a track-based playback preview
that loads silently until the user starts playback. On/Off and Solo controls
switch picture, audio and subtitle lanes live. Solo is a temporary audition,
while saved enable settings determine the export. The Audio Mixer adjusts each
video or audio lane’s gain and stereo balance during playback. Individual
clips can have audio fade-in, fade-out and convolution reverb, with all
settings retained in the editable project and applied to the export.
Save an editable JSON timeline and export an H.264/AAC MP4 at the chosen
dimensions. All processing takes place locally with FFmpeg.

![Non-linear Video Editor with a rendered preview and five timeline tracks](../images/nonlinear-video-editor/editor.png)

*A short test production with a video, still image, stereo recording, timed
subtitles and individual track controls.*

See the [Non-linear Video Editor user manual](venice-ai-nlve-user-manual.md).

## A creative toolkit for every stage of production

### Develop stories and narratives

The **Story Writer** provides a dedicated environment for long-form writing with
Venice chat models. Choose a model, define reusable genre instructions, and
develop material through a continuing conversation. Manuscripts, scripts,
treatments, narration, and visual concepts can all begin here.
The **Story** tab has a movable divider between the request and response.
The **History** tab lists each submitted request in order. Select a reply
and check **Show prompt** to read the original request above it. **Clear Response**
starts a fresh conversation while preserving the earlier turns for review.

**Tools → Dictionary & Thesaurus…** opens a separate window for the selected
word or a typed search. Choose Free Dictionary API for keyless English lookups
or Merriam-Webster for definitions, synonyms and numbered homographs.
Both sources show separate entries for the same spelling when available.
The Carnegie Mellon Pronouncing Dictionary supplies local homophone matches.
Writers can keep editing while a lookup runs.

Story projects keep submitted prompts, responses, the current draft and the
export directory. Reopen a project to continue the conversation. Each response
has a number and a Markdown file, an HTML file or both in the project's
`markdown/` and `html/` folders. Export writing in TXT, Markdown, or HTML, save an entire session for reference,
or turn the latest response into an MP3 narration. This is particularly useful
for creators who want to work in both written and spoken formats.

**Illustrated Story** opens a Markdown draft beside its page preview.
A project stores a JSON manifest, original Markdown inputs and the editable
`markdown/<projectname>.md` file. **Import Markdown…** copies sources into
`markdown/` and their illustrations into `images/`. **Add Image** inserts
an illustration at the cursor with the selected size, alignment and wrapping.
**Open Project…** restores the draft from the project folder.
Use `# Title {align="center"}` to center a heading. Each heading can align
left, center or right. Check **Colorize** to apply the shared dictionary to
the story text before pagination. The preview and PDF omit frequency tables.
WeasyPrint lays out Letter or A4 pages offline. Refreshing the preview keeps
the current page number or shows the last page if the draft is shorter.
Review the pages and export the preview as a PDF. See the
[Illustrated Story manual](venice-ai-illustrated-story-user-manual.md).

### Highlight documents in batches

**Text Colorizer** highlights typed plain text or Markdown on **Text** and
displays the result in **HTML** without a project. **Save Text…** saves the
original passage as a UTF-8 text or Markdown file. **Queue** scans a directory
tree or accepts individual text, Markdown and HTML documents. Pick a dictionary
from the same library used by Image to Text, Image Browser and Illustrated Story.
Each project saves its dictionary, font, point size, light or dark background
and queue. The preview and HTML exports use the same report settings.
Each document produces a standalone HTML report with highlighted terms and an
optional frequency table. The conversion runs locally and saves progress
after each document. Select the shared project's `html/` folder directly to
import existing HTML files. Text Colorizer keeps the originals and generates
separate reports. **Convert Queue** checks saved folders for new documents.
**Regenerate All** also rebuilds completed HTML reports. Right-click a row to
remove it from the queue or view a completed report in **HTML**.
[Text Colorizer manual](venice-ai-colorizer-user-manual.md)

### Build and refine a visual library

The **Image Generator** makes it easy to explore creative directions through
multiple image variations, different models, aspect ratios, styles, and seeds.
The model picker marks models that Venice lists as **[Uncensored]** and
identifies reference-image editors with **[Image-to-image]**.
The generator checks returned images for blank or unreadable results and
reports incomplete batches and any content policy flags from Venice.
Save complete prompt configurations and generation logs to capture the settings
behind successful results. Use the images for character references, storyboards,
cover art, backgrounds, title cards, or opening frames.

The **Image Editor** extends that process with natural-language revisions. View
each edit alongside the original or previous result, step back through the
history, and explore alternative directions from an earlier revision. **Safe mode**
controls Venice's blur setting. The editor keeps the previous revision selected
if the result has no visible detail. This is a
particularly valuable way to fine-tune an image's mood, lighting, composition,
and details before committing it to a larger production.

![Image Editor comparing an original photograph against a warmer revision](../images/image-editor/04-first-edit.png)

*The Image Editor provides visual comparison and a revision history for the
selected image. Screenshot from the application's offline demonstration.*

The **Character Editor** provides a dedicated workspace to establish a cast's
visual identity. Use **Single image** for a prop such as a chair, or generate
front, side and back views from text or a reference image. Refine individual
images using the Image Editor's revision workflow.
**Refresh Models** updates both image model lists and marks models Venice
identifies as uncensored with **[Uncensored]**. The editor estimates the cost
of each generation option. Choose the front resolution and use **Generate Front** to review a design before
creating the other views. Each image has a **Full Screen** preview. Press
**Esc** to return to the draft. The editor flags views with
no visible detail and stops generation when the front image is blank. Keep
widely reusable characters in the shared global library or save characters
within a particular project's own directory. The [MediaMan integration](venice-ai-character-editor-user-manual.md#use-mediaman-for-character-views)
keeps definitions local and stores selected or generated views by resource ID.
The video and slideshow tools
use the selected character's description and available views, combining multiple
views into one reference sheet for reference-based generation.

![Character Editor showing the front, side and back views of a character](../images/character-editor/01-turnaround.png)

*The Character Editor shows three reference views and the MediaMan destination
for saving them. Screenshot from an offline demonstration.*

**Reference to Image** lets artists combine shared or project-local characters
and optional local or MediaMan images in a single scene. Arrange the references,
describe the action in a prompt and choose a destination for numbered PNGs.
Reopen the project JSON to recover the prompt, model, reference order and
saved results. [Reference to Image manual](venice-ai-reference-to-image-user-manual.md)

### Turn images into text

**Image to Text** turns a local PNG, JPEG, or WebP image into a description,
caption, alt text, or transcription. Choose from available Venice vision
models, edit the instructions, and compare estimated costs before sending the
image. The tool starts with Venice Uncensored 1.2 and supports both desktop
and command-line use. The desktop app remembers the image source folder,
starts standalone exports in the shared Projects directory when available, preselects the current image in the file picker,
and lets you save and reuse named custom prompts. An optional project copies
successfully described images under numbered project filenames starting at
revision `r01` and records every generated description. New projects create a
named folder in the suite project directory. The desktop app remembers the
vision model and completion token limit. Save the project's current instructions
and generation settings, or copy the project with **Save Project As…**.
An open project also enables drag and drop onto the image preview.
Each successful project description is automatically saved as a numbered HTML file. Revisit images,
instructions, and results in **Project History**.
The Settings menu provides a persistent description font and size preference.
The app requests Markdown and displays it as colorized HTML in **Describe**
and **Project History**. Clear **Highlight words** in **Describe** to inspect
the Markdown. **Word frequency table** controls counts in previews and exports.
The **Dictionary** menu in Image to Text, Image Browser, Illustrated Story and Text Colorizer manages a shared
per-user library. Import JSON files or create dictionaries in the editor.
The active selection uses a UUID so renaming a dictionary preserves its identity.
The preview runs locally and the project stores the original response.

The **Directory Catalog** tab loads the folder's SQLite catalog before scanning
the folder and its subfolders. It shows saved descriptions first and queues new
relative paths for sequential vision requests in a background thread.
Optional additional instructions guide filenames and
descriptions within the catalog's JSON format. Queue rows and progress update
as results arrive, and the status shows elapsed time for the active request and
ready and failed counts. Users can browse image previews and completed suggestions
during analysis.
The row context menu opens the image in the system viewer and moves an individual
file to the system Trash when the queue is idle. The **Edit** menu can clear
**Include** for failed descriptions or move all images checked in **Delete**
to the system Trash after confirmation.
After analysis finishes or stops, users can edit suggestions and rename the
approved files in place. A SQLite catalog in the scanned directory
stores the descriptions, SHA-256 fingerprints, and directory-relative links to the renamed images.
For a **Saved** row, **Edit → Copy to Project** copies the approved image and
its description into the open project's numbered assets, saves the manifest,
and switches to **Describe**. The original image stays in the catalog.

### Browse a saved image catalog

The standalone **Image Browser** opens the SQLite catalog created by Image to
Text. Search by current relative path, original filename, or description, then
select an image to view its preview, saved text, model, timestamp, and
fingerprint. The browser reads the catalog and previews in background threads.
If an image has moved, its saved description is still available. The browser
works locally and requires no service credentials.
See the [Image Browser user manual](venice-ai-image-browser-user-manual.md).

### Give images motion

The standalone **Video Generator** saves a prompt, model, media paths,
character selections and output directory in a reusable JSON project.
The generator copies local input images into the open project's `images/` folder
when saving. Open dialogs start in the suite project directory.
**Uncensored models only** filters the current video catalog using Venice’s
model metadata. Select a model from the filtered list to use it for the render.
Characters from the shared or project library supply descriptions for all
clips and reference images for compatible models. Choose the output aspect ratio
when the selected model offers one. **Model Settings…** provides resolution and
other model-specific controls. Choose a supported clip length
and multiplier or let the app plan clips for a total duration. The generator
creates the clips in order and assembles one MP4 per render, using the
project name and render number for local exports. The project keeps each video's prompt and
clip plan for later comparison.

The optional [MediaMan integration](../README.md#use-mediaman) lets the generator
select image inputs and an MP4 destination with a PySide6 picker. Projects stay local.
MediaMan supplies previews and assigns unique filenames. The generator stages
images temporarily and retains a completed MP4 for retry if an upload fails.

**Manual scenes** lets you write each timed prompt and render one clip at a
time. You can review an earlier segment plan, reuse its completed clips and
assemble the finished video locally. For compatible reference models, **Use
previous frame** carries the last frame of each clip into the next scene
alongside the selected references, even when scene 1 starts from references alone.

It is well suited to concept films, short promos, atmospheric footage, and quick
experiments with video models. A Classic Video Generator also provides a
dedicated, fixed one-minute image-to-video workflow using four Wan 2.7 clips.

### Give written content a voice

The **Text-to-Speech** application converts typed passages and documents to
spoken audio. **Text** saves a standalone MP3 and matching UTF-8 text file
with the chosen model, voice, filename and destination. **Queue** accepts plain
text, Markdown and HTML. **Preview** renders the selected source with the
project's font, point size and light or dark background. Add individual files
or scan a directory tree, then assign
a Venice model and one of its voices to each document. Use **Apply Model to All**
to keep compatible voices or **Apply Model and Voice to All** for one narrator
across the queue. A project saves the
ordered queue, source paths, narration settings and MP3 destinations in JSON.
Select one or more rows and click **Remove** to take them out of the queue
while keeping the source documents and recordings. Right-click a row to remove
just that entry or confirm moving its source to the trash.
Open the project folder and select its JSON file to resume work.
The window opens at the size required by the queue and controls, with scrollbars
when the available screen space is smaller.

**Convert Queue** narrates pending documents already in the queue. Choose
**Add Directory** again to include files added to a folder since the last scan.
**Regenerate All** also narrates completed documents with their saved settings.
**Stop Queue** interrupts narration between requests and leaves unfinished
documents queued. **Clear Output and Regenerate** deletes the queue's MP3s
after confirmation and starts a fresh run.
The app splits long documents into manageable
requests and combines the results into one MP3 per document. FFmpeg converts
WAV responses locally. **Player** opens after a successful conversion and
supports seeking, play, pause and stop. Right-click a completed row to choose
**Play in app** or **Play MP3** in the default desktop audio application.
[Text to Speech workflow](../README.md#text-to-speech)

Use it to create narrated stories, audio articles, spoken educational material,
or voice tracks for illustrated videos. A written piece from the Story Writer
can also be narrated directly or passed into the dedicated speech workflow for
batch processing.

## Built for creative iteration and practical production

The value of Venice.ai Tools extends beyond the number of generation features.
The applications are designed to help creators manage the work that takes place
between the first prompt and the final export.

- **More creative control.** Choose models, composition, framing, genres,
  characters, musical styles, and other supported settings. Preview individual
  results, compare variations, and improve them before committing to a full
  production.
- **Better visibility into spending.** Supported tools retrieve live model
  information and pricing, display available cost estimates before generation,
  and quote pending video scenes. This helps creators consider their budget
  while experimenting with different models and approaches.
- **Less repeated generation work.** The video builder checks existing scene
  footage for reuse, and the slideshow reuses saved images until you replace
  them. Suno Music Projects retain song requests and support resuming
  interrupted generation and download operations. Keeping completed work
  available can save time and avoid unnecessary generation charges.
- **Projects you can return to.** Music, video, slideshow and narration projects
  record creative settings and track their files. Organized project directories
  make it easier to revisit a production, archive it, or bring its assets into
  another application.
- **Media you can take anywhere.** Export common formats including PNG, JPEG,
  WebP, MP3, WAV, MP4, Markdown, and SRT. Generated assets can be used with
  conventional image, audio, and video editing software as well.
- **A foundation for developers.** The repository contains readable Python
  implementations of Venice API integration, Suno's authenticated MCP service,
  live model discovery, background processing, cost estimation, and local
  media assembly. Shared Qt geometry handling keeps every desktop application
  usable across laptop screens, scaled desktops and changing monitor layouts.
  Command-line image editing and a model-metadata helper also provide useful
  starting points for custom scripts and integrations.

## What could you create?

| If you are making… | A useful workflow |
| --- | --- |
| An original song release | Draft lyrics and style, audition Suno takes, create cover artwork, and produce a captioned music video. |
| A fictional or illustrated story | Develop the narrative, generate recurring characters and settings, produce narration, and assemble an illustrated video. |
| A trailer or promotional clip | Develop the concept and visual style, generate key frames, and produce a multi-segment video. |
| An audio edition of written content | Queue articles or chapters for speech generation and export individual MP3s. |
| A library of reusable visual assets | Experiment with image models, save successful prompts, refine selected images, and reuse character references across productions. |

## Start creating

Follow the [Creator User Manual](Creator%20User%20Manual.md) to make a
narrated film from the sample artwork, or use the
[Programming User Manual](Programming%20User%20Manual.md) to build a local
catalog and render an editable timeline from Python. Both books are available
as Markdown and can be [exported to PDF and Word](../README.md#export-the-manuals).

Venice.ai Tools is available on GitHub. The repository includes the Python
applications, shared dependencies, illustrated user manuals, and a Linux
installer with a Tkinter front end and a terminal interface. The Debian
package installs all of the applications, system dependencies, Python packages,
and applications-menu launchers for every user in a single APT installation.
The independent source installer supports a custom per-user installation
directory. Open the tools from your applications menu or Bash, or use Desktop
shortcuts created by the per-user installer. Run the tools on a computer with
a supported graphical desktop, Python 3.10 or newer, and the required
dependencies. Video rendering also uses FFmpeg.
Online generation requires the appropriate Venice API access or Suno
account authorization, and service credits, available models, and download
options depend on the connected services.

The project's original software and documentation are available under the
[GNU Lesser General Public License, version 3 only](../LICENSE), incorporating
the [GPLv3 terms](../COPYING.GPL). See the [copyright notice](../NOTICE).

Explore the applications, choose the workflow that fits your next idea, and
build a collection of creative assets you can keep developing with each new
project.

**[Explore Venice.ai Tools on GitHub](https://github.com/muman613/venice.ai-tools)**

[Application guide](APPLICATIONS.md) ·
[Installation and tool guide](../README.md#installation) ·
[Linux installer manual](linux-installer-user-manual.md) ·
[Suno Music Project manual](suno-ai-music-project-user-manual.md) ·
[Suno Library CLI manual](suno-library-user-manual.md) ·
[Audio Post-Processing manual](venice-ai-audio-post-processing-user-manual.md) ·
[Video Project Builder manual](venice-ai-video-project-user-manual.md) ·
[Reference to Image manual](venice-ai-reference-to-image-user-manual.md) ·
[Image Editor manual](venice-ai-image-edit-user-manual.md) ·
[Image to Text manual](venice-ai-image-to-text-user-manual.md) ·
[Image Browser manual](venice-ai-image-browser-user-manual.md) ·
[Text Colorizer manual](venice-ai-colorizer-user-manual.md) ·
[Character Editor manual](venice-ai-character-editor-user-manual.md) ·
[Character system programmer’s guide](character-system-programmers-guide.md)
