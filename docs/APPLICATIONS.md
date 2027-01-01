# Venice.ai Tools and Suno application guide

For a complete illustrated walkthrough, read the [Creator User Manual](Creator%20User%20Manual.md).
For Python examples, see the [Programming User Manual](Programming%20User%20Manual.md).
The [export instructions](../README.md#export-the-manuals) cover PDF and Word.

From a [source checkout](../README.md#run-from-a-source-checkout), activate the
virtual environment and run `python` followed by the script name. For example,
`python venice-ai-image-browser.py` opens the Image Browser. After
[installation](../README.md#installation), use the command without the `.py`
extension, such as `venice-ai-image-browser`.

## Graphical applications (GUI)

Launch these scripts without arguments to open their windows. Image Editor and
Image to Text also accept [command-line options](#command-line-applications-cli).

| Application | Script | What it does | User manual |
| --- | --- | --- | --- |
| Audio Post-Processing | `venice-ai-audio-post-processing.py` | Arrange recordings, isolate instruments and vocals, edit waveforms and export a WAV mix or individual stems. | [Audio Post-Processing](venice-ai-audio-post-processing-user-manual.md) |
| Character Editor | `venice-ai-character-editor.py` | Create a single reference for an object or a three-view character design and save it for one project or across projects. | [Character Editor](venice-ai-character-editor-user-manual.md) |
| Classic Video Generator | `venice-ai-video-classic.py` | Turn a starting image into a one-minute video by joining four 15-second Wan 2.7 clips. | [Classic video workflow](../README.md#classic-one-minute-video-generator) |
| Illustrated Story | `venice-ai-illustrated-story.py` | Import Markdown and images, preview wrapped text with optional dictionary colors and export a PDF offline. | [Illustrated Story](venice-ai-illustrated-story-user-manual.md) |
| Image Browser | `venice-ai-image-browser.py` | Search a local image catalog offline and view colorized HTML descriptions. | [Image Browser](venice-ai-image-browser-user-manual.md) |
| Image Editor | `venice-ai-image-edit.py` | Apply successive edits with text prompts, compare revisions with the original and export a selected version. | [Image Editor](venice-ai-image-edit-user-manual.md) |
| Image Generator | `venice-ai-image.py` | Generate image variants from a prompt or reference image with a chosen model, style and size. | [Image Generator](../README.md#image-generator) |
| Image to Text | `venice-ai-image-to-text.py` | Describe images in Markdown and save colorized HTML stories. Review suggested filenames and descriptions for a folder of images. | [Image to Text](venice-ai-image-to-text-user-manual.md) |
| Music Slideshow | `venice-ai-slideshow-project.py` | Plan still-image prompts from timed lyrics and combine WAV or MP3 soundtracks with stills, MP4 clips and transitions. | [Music Slideshow](../README.md#music-slideshow) |
| Non-linear Video Editor (NLVE) | `venice-ai-nlve.py` | Arrange video, stills, audio and subtitles on a multitrack timeline, mix the audio and export an MP4. | [Non-linear Video Editor](venice-ai-nlve-user-manual.md) |
| Project Browser | `venice-ai-project-browser.py` | Inspect saved projects, Venice usage, outputs and file references offline and launch the editors. | [Project Browser](venice-ai-project-browser-user-manual.md) |
| Production Project | `venice-ai-production.py` | Keep a Suno take, its lyrics and saved mixes together. Open a separate editable video timeline for each published mix. | [Production Project](venice-ai-production-user-manual.md) |
| Reference to Image | `venice-ai-reference-to-image.py` | Generate PNGs using character views, local images and a prompt. Save the request and output paths in a project. | [Reference to Image](venice-ai-reference-to-image-user-manual.md) |
| Story Writer | `venice-ai-story-writer.py` | Write stories, review earlier prompts and replies, look up words, save Markdown and HTML responses, or create an MP3 narration. | [Story Writer](../README.md#story-writer) |
| Suno AI Music Project | `suno-ai-music-project.py` | Browse your Suno library, import tracks and lyrics, generate takes and embed Venice artwork in MP3s. | [Suno AI Music Project](suno-ai-music-project-user-manual.md) |
| Text Colorizer | `venice-ai-colorizer.py` | Save typed passages as text or Markdown, highlight documents and view HTML reports offline. | [Text Colorizer](venice-ai-colorizer-user-manual.md) |
| Text to Speech | `venice-ai-tts.py` | Preview Markdown and HTML, narrate typed text or queued documents and play the resulting MP3s. | [Text to Speech](../README.md#text-to-speech) |
| Video Generator | `venice-ai-video.py` | Generate clips with reusable characters from text or an image and join them into numbered MP4 renders. | [Video Generator](../README.md#video-generator) |
| Video Project Builder | `venice-ai-video-project.py` | Plan scenes from timed lyrics, choose a model per scene, combine a previous frame with character references on supported models, preview inputs and render a captioned video. | [Video Project Builder](venice-ai-video-project-user-manual.md) |

## Command-line applications (CLI)

| Application | Script | What it does | User manual |
| --- | --- | --- | --- |
| Image Editor | `venice-ai-image-edit.py` | List editing models or apply one or more prompts to an image and save the result to a file. | [Command-line editing](venice-ai-image-edit-user-manual.md#8-command-line-operation) |
| Image to Text | `venice-ai-image-to-text.py` | List vision models, estimate the cost of a request or print an image description for use in a script. | [Command-line descriptions](venice-ai-image-to-text-user-manual.md#command-line) |
| Model Listing Helper | `list-models.py` | Print JSON metadata for Venice models matching Wan 2.7. | [Model listing helper](../README.md#model-listing-helper) |
| Suno Library CLI | `suno-library.py` | Search your Suno library, export metadata and lyrics, check download costs and download or play tracks. | [Suno Library CLI](suno-library-user-manual.md) |

## Installation and packaging

Run these tools from the source checkout.

| Tool | Script | What it does | User manual |
| --- | --- | --- | --- |
| Linux installer | `install.py` | Install the suite for the current user. Run `python3 install.py --gui` for the graphical installer or `python3 install.py` for the terminal prompt. | [Linux installer](linux-installer-user-manual.md#install-from-a-source-checkout) |
| Debian package builder | `build-deb.py` | Build a Debian package for system-wide installation. | [Build the Debian package](linux-installer-user-manual.md#build-the-debian-package) |
