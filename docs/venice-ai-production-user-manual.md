# Production Project user manual

Use a production project to write and narrate a story, create images and videos,
or take a downloaded Suno recording through Audio Post-Processing
and into the Non-linear Video Editor (NLVE). The production folder holds
the shared project file, app outputs and editable audio and video documents.

## Start a production

Follow the [suite installation guide](../README.md#installation), then open
**Venice AI Production Project** from the applications menu or run:

```bash
venice-ai-production
```

Choose **File → New Production…** and enter a name or select an existing folder. The app creates or reuses the named folder under the suite project directory. A folder can contain one production manifest alongside other apps’ projects. To return to it,
choose **File → Open Production…** and select `project.venice-suite.json` in
that folder. You can also pass the manifest as a command-line argument.
The [Project Browser](venice-ai-project-browser-user-manual.md) also opens saved cuts with their production context and lyrics.
Use **File → Quit** to close the production manager and **Help → About Venice
AI Production Project…** for its program description and author credit.
Use **View → Toggle Full Screen** (`F11`) to enter or leave full-screen mode.

![Production Project with an image selected for Video Project Builder, a Suno take and a published mix](../images/production-project/workspace.png)

The screenshot uses local sample artwork and a WAV from a sample Suno project.

## Write and narrate a story

1. Choose **Open Story Writer**. Write a response and use **File → Save Project**.
   Each response has its own Markdown or HTML file in `story/output/`.
2. Return to Production Project and choose **Refresh Resources**. Select one
   version of the response under **Resource** and choose **Add to Text to Speech**.
   If the document is already queued, the app selects its existing row.
3. Check the model and voice. Choose **Convert Queue** in Text to Speech when ready.
   The app saves completed MP3s in `tts/audio/`.
4. Choose **Refresh Resources** again. Select a completed MP3 and choose
   **Open Text to Speech** to find its queue entry. To open the whole queue,
   select **Open the project queue** under **Resource**.

Both apps save their own sections in `project.venice-suite.json`. You can open
the production folder directly in Story Writer, or open its JSON in Text to
Speech. If two windows edit the same section, reopen the project to see the
latest saved version. For independent projects, use **New Project…** in each app.

Use **Add Files** or **Add Directory** in Text to Speech to import documents
from outside the production. The queue reads its copies in `tts/documents/`.
It remembers the source folders to find new files. If a folder is unavailable
after a move, conversion continues with the saved copies. A story already in
the production stays in `story/output/`.

## Create, edit and describe images

1. Choose **Image Generator** under **Image tools** and select **Open**.
   Choose a filename prefix, set up a request and select **Generate Image**.
   The production fixes the output folder at `image-generator/images/`.
2. Choose **Refresh Resources** and select a generated image under **Resource**.
   For another generation, choose **Image Generator** and **Open with image**.
   The image is a reference for an **Image-to-image** model.
3. To revise the image, choose **Image Editor** and **Open with image**.
   You can also start with a local file using **Open Image…** in the editor.
   Select **Save Image** to store the selected revision and its ancestors.
   Refresh the list, then reopen a saved edit to continue from its history.
4. Choose **Image to Text** and **Open with image**. Select **Describe Image**
   to archive a copy and save the description. The original stays available.
   Select the resulting HTML under **Resource** to queue it in Text to Speech.
5. Choose **Image Browser** to search the production images and their latest
   descriptions locally. **Open with image** selects the current image.
   Use **Reload Catalog** to pick up changes.
6. To start a character with a selected image as the front view, choose
   **Character Editor** and **Open with image**. Name the character and select
   **Save Character**. Use **Add Character…** in Image Generator to select it.

Choose **Open the project queue** under **Resource** to start any image tool
without selecting an image. The browser reads the shared JSON. Use a separate
folder for Directory Catalog batch renaming.

## Build a video from production resources

1. Select an image under **Resource**. Choose **Video Generator** under
   **Video tools**, then **Open with image**. The generator uses the image as
   a starting frame or as a reference for a reference-only model. Use
   **Save** to keep the settings and manual scene plan. **Generate** or
   **Assemble Video** publishes a numbered MP4.
2. Return to Production Project and choose **Refresh Resources**. Select the
   MP4 from Video Generator, choose **Video Project Builder**, then **Add as
   scene**. The builder uses the clip in place of a blank first scene or
   appends it to the queue. Preview it before saving.
3. To use a narration, select an MP3 and choose **Open with soundtrack**.
   The builder plans the scene lengths from the audio. Save the project
   before switching tools. Rebuilding the scene plan replaces the clip
   assignments, so add the generator clips after choosing the soundtrack.
4. To start a sequence with an image, select it and choose **Open with image**
   in the builder. The builder selects Image-to-video and fills **Starting
   image**. Use **Refresh Models** to check the available render settings.
5. Use **File → Save Project** in the builder. Rendering a queue of linked
   clips with a local still title or no title uses FFmpeg locally. The
   builder checks the source duration and leaves the original file intact.
   A scene with a changed duration needs a new clip.

Both video apps save to `project.venice-suite.json`. Choose **Open** under
**Video tools** without an image, MP3 or generator render to reopen the saved
plan. Use **Refresh Resources** after rendering to see completed videos.
The apps share the production’s character library. Video Generator can use
MediaMan images as inputs. It keeps their resource IDs in the JSON and saves
the finished videos locally in `video-generator/output/`.

![Video Generator opened from a production image with the output folder fixed to video-generator/output](../images/production-project/video-generator.png)

## Import a Suno take and its lyrics

1. In [Suno Music Project](suno-ai-music-project-user-manual.md), download the
   chosen take as WAV or MP3.
2. In Production Project, choose **Import Suno Take…** and open the
   `*.suno-music-project.json` file. Select the generation and take by number.
   If both formats are downloaded, the importer uses WAV.
3. Review the lyrics in the production window. The importer uses the saved
   lyrics for that generation, or the lyrics from its original request if the
   export is missing. Instrumentals and takes without saved lyrics leave the
   pane empty.

Importing copies the recording and lyrics into the production. You can do it
offline after downloading the take, and the original Suno project stays usable
with its own files and generation history.

## Edit and publish a mix

1. Select the Suno take and choose **Open Audio Post-Processing**.
2. Make your edits and use **File → Save Project** in Audio
   Post-Processing. You can edit the complete recording or separate stems
   first. See the [Audio Post-Processing manual](venice-ai-audio-post-processing-user-manual.md).
3. In the production window, choose **Publish Saved Mix**. The app reads the
   saved mixer and timeline settings and renders a stereo WAV. Publish again
   after saving further edits to create another numbered mix.

Each publication creates a separate WAV. A timeline opened for an earlier mix
continues to use that mix.

## Edit and render in NLVE

1. In **Published mix**, select the revision you want to edit and choose
   **Open NLVE Timeline**. The first time you open it, NLVE gets an audio clip
   that starts at zero. Reopening that mix opens the same timeline.
2. Add stills, video, or title cards in the [Non-linear Video Editor](venice-ai-nlve-user-manual.md).
   Files imported from outside the production are copied into it. Use the
   NLVE Audio Mixer to balance the published mix against other timeline
   recordings, and set per-clip fades or reverb if needed. These edits apply
   to the timeline and video export; the published WAV revision is preserved.
3. Use **Clips → View Production Lyrics…** to read the imported lyrics.
   Create **Subtitle…** clips in NLVE or import a timed SRT from the **Clips**
   menu. Lyrics
   from Suno have no timecodes. Review the cues against your chosen mix after
   edits that change timing.
4. Choose **File → Save** to retain the editable timeline, then
   **Render MP4…**. The suggested destination is the production's `exports/`
   directory.

## Move or back up a production

Save your edits and close all windows using the production. Move the
entire production folder, including `work/`, `media/` and its `.nlve.json`
files. Open `project.venice-suite.json` in the new location, select the mix, and
open its timeline to continue editing or render again. No Suno account or
original download folder is needed to reopen or render the copied media.

| Location | Contents |
| --- | --- |
| `project.venice-suite.json` | Production name, story, speech queue, resource catalog, imported takes and published mix revisions. |
| `story/output/` | Markdown and HTML responses. |
| `tts/documents/` | Copies of external documents imported into the narration queue. |
| `tts/audio/` | Narrated MP3s. |
| `image-generator/images/` | Generated variants and the generation log. |
| `image-editor/images/` | Saved originals and edits. |
| `image-to-text/images/` and `image-to-text/descriptions/` | Archived copies and HTML descriptions. |
| `characters/characters.json` and `characters/images/` | Local character definitions and reference images. |
| `video-generator/output/` | Numbered MP4s, manual scene clips and retained parts. |
| `video-generator/images/` | Copies of external generator inputs. |
| `video-builder/` | Builder media, metadata and cached scenes. Final MP4s go in `video-builder/video/output/`. |
| `work/` | Native Audio Post-Processing projects, their source files, and copied lyrics. |
| `media/mixes/` | Published WAV revisions. |
| `media/imports/` | Media brought in from outside the production by NLVE. |
| `*.nlve.json` | Editable timeline for each mix opened in NLVE. |
| `exports/` | Suggested location for finished MP4s. |
