# Venice AI Video Project Builder — User Manual

`venice-ai-video-project.py` is a desktop application for making a multi-scene
music video whose length follows a soundtrack. It can isolate vocals, transcribe
or align user-supplied lyrics, export SRT subtitles, prepend a still or generated title card,
generate or reuse Venice scenes, and optionally burn styled subtitles into a
1920×1080 final render while retaining the original song mix.

The tool supports music videos, narrated visual sequences, and trailers.
Image-to-video starts from a still image and carries the final frame of each
scene into the next. Text-to-video generates independent shots. Compatible
Reference-to-video models can use the last frame alongside character images.

## 1. Requirements

Before starting, you need:

- Python 3.10 or newer.
- The packages in the repository's `requirements.txt`.
- `ffmpeg` and `ffprobe` available on `PATH`.
- A Venice API key with access to video generation.
- A graphical desktop environment supported by PySide6.
- Enough Venice balance for every scene in the project.
- Demucs and faster-whisper, included in `requirements.txt`, for optional vocal
  isolation and automatic subtitle timing.

Follow the [suite installation guide](../README.md#installation), then configure
the shared [Venice AI API Keyring](venice-ai-keyring-user-manual.md). A locked
keyring can be unlocked when you explicitly request a Venice operation. The
periodic balance and render estimate checks defer access while it is locked.
For an environment-mode terminal workflow, export the key there:

```bash
export VENICE_API_KEY="your-api-key"
```

Do not put an API key in a project file or commit one to source control. If
environment mode is selected and no key is configured, the application asks for the key when it first
needs to contact Venice. A key entered in that dialog is retained only for the
current run.

## 2. Start the application

Open **Venice AI Video Project Builder** from the applications menu or run:

```bash
venice-ai-video-project
```

After opening the editor, use the File menu to create, open or save a project,
or quit. The Help menu contains the program's About dialog.
Use **View → Toggle Full Screen** (`F11`) to enter or leave full-screen mode.

To open a saved project directly, pass its JSON filename to the application:

```bash
venice-ai-video-project "/path/to/my-video.venice-video-project.json"
```

When you launch without a filename, choose **New Project** or **Open Project…**. The new-project wizard
shows the shared **Projects directory** and asks for a project name. It creates a subfolder named after the project. Describe the overall
video style, choose a renderer and its settings, then add media on the final page. **Create Project** saves
the project and opens it in the editor.

With a configured environment-mode API key, the renderer page loads models and
their advertised settings from Venice automatically. In keyring mode, choose
**Refresh Models…** in the wizard or **Refresh Models** beside **Video model**
on the **Project** tab to request the catalog and unlock if necessary. You can set up
a project offline with the built-in default and refresh before rendering.

The window has seven tabs. Use **Project**, **Scenes & Characters**, **Preview**, **Player**,
**Music & Subtitles**, **Render** and **Status** to move between tasks.
Use the **New Project** button or **File → New Project…** to reopen the wizard.
The app asks before discarding unsaved edits when you start or open a project.
The application fits the window to the active display; scroll the tab workspace
when a compact screen cannot show an entire editor page at once.

## 3. Quick-start workflow

1. Choose **New Project**, enter a project name.
2. Describe the overall visual style, then choose a video model, resolution,
   aspect ratio, and maximum segment length.
   **Image-to-video** continues scenes from the preceding final frame.
   **Reference-to-video** uses character images, and **Text-to-video** uses
   character descriptions.
3. For Image-to-video, select a starting image or choose to generate one from
   the first scene at render time. Optionally add a title card, choose its image
   or video generation model, enter a title caption,
   and an MP3 or WAV soundtrack. Set whether to remove audio from generated clips
   and select **Create Project**.
4. Create any recurring characters in the character library.
5. In **Music & Subtitles**, import an SRT or enter the sung lyrics, select
   **Extract Vocals**, then **Transcribe / Align SRT**. Review the editable SRT.
6. In **Scenes & Characters**, select the characters for each shot and choose
   **Plan Scene Prompts…** or write each prompt by hand.
7. In **Render**, choose subtitle font, size, and whether to burn song captions.
8. Select **Estimate Cost** to quote pending scenes without generating video.
9. Select **File → Save Project**, then select **Start Generation**.
10. Watch the status log. When generation finishes, the application reports the
   path of the completed MP4.

Generation can take a long time because scenes are submitted and completed one
at a time. The application must remain open until the project finishes.

## 4. Project settings

### Project name and output directory

Change the shared parent in **File → Storage Settings…** before starting the wizard. Type the folder name or select an existing folder. The folder keeps spaces,
while the filename prefix uses hyphens for spaces and punctuation. If the folder
already exists, the wizard asks before organizing recognizable loose images,
audio, video, subtitle, and JSON metadata files. Files with the same name get a
numeric suffix. Use **Open Project…** if the folder already has a Video Project Builder
manifest. A Video Generator or Music Slideshow manifest can share that folder.
Leave media used by other apps in its current location to preserve their paths.

When importing a soundtrack, title image, starting image or extracted vocal
stem, the builder reuses an identical copy. If a different file already
occupies the destination, the builder assigns a numbered filename such as
`images/title-2.png` and records that path in the project.

For a project whose resulting prefix is `tides-of-hate`, the project directory
contains:

```text
tides-of-hate.venice-video-project.json
audio/song.mp3
audio/song-vocals.wav
images/starting-image.png
images/title.png
characters/characters.json       # when local characters are saved
characters/images/
markdown/
html/
text/
video/scenes/tides-of-hate-scene-1.mp4
video/scenes/tides-of-hate-scene-2.mp4
video/scenes/image-to-video/
video/output/tides-of-hate.mp4
video/output/tides-of-hate-captioned.mp4
metadata/lyrics.txt
metadata/tides-of-hate.srt
tmp/                                  # separate working directory per job
```

Scene MP4s are retained after a successful build. New projects keep generated
independent scenes in subfolders based on model and framing. If any of these video files
already exist, the application checks them with FFprobe before requesting that
scene again. A file that contains a video stream and is within one second of
the scene's planned duration is reused; an unreadable or incorrectly timed file
is replaced by a new generation. The application asks before replacing an
existing final project MP4. The editable JSON project is automatically saved
immediately before generation.

Image-to-video clips and reference continuations are stored in `video/scenes/image-to-video`. The app checks
the model, framing, duration, prompt and input frame for each clip. Replacing
an earlier clip invalidates its Image-to-video continuations up to the next
independent shot. Appending a scene leaves earlier cache keys intact.
Generated starting images are saved under `images/` and reused when the opening
image request matches. The starting-image field stays blank in automatic mode.

### Soundtrack and automatic scene planning

The soundtrack is optional. Use an MP3 or WAV file that FFprobe can read.
Click the play icon beside the soundtrack path on the **Project** tab to listen
to the selected audio file. Click the stop icon to stop playback.

Scene planning uses the model's supported clip lengths up to the chosen maximum.
For a model offering 10, 15, and 30 seconds with a maximum of 30 seconds:

| Soundtrack duration | Planned scenes |
| --- | --- |
| 5 seconds | 10 seconds |
| 12 seconds | 15 seconds |
| 29 seconds | 30 seconds |
| 44 seconds | 30 + 15 seconds |
| 61 seconds | 30 + 30 + 10 seconds |

The generated visual track may therefore be slightly longer than the soundtrack. The
final mux trims it to the exact soundtrack duration.

Selecting another soundtrack or **Rebuild from Audio** rebuilds the scene durations.
Existing prompts and character selections are preserved by scene position when
possible. Extra old scenes are discarded; newly required scenes start empty.
After changing clip lengths, choose **Plan Scene Prompts…** to write a fresh
prompt for every scene at the new timing.

If you switch models or change the maximum segment length after selecting a
soundtrack, choose **Rebuild from Audio** or
adjust the durations under **Scenes & Characters**. Manual changes should leave
enough visual footage to cover the soundtrack.

### Video model, resolution, and aspect ratio

On the **Project** tab, select **Refresh Models** beside **Video model** to
reload the scene video, title video and title image choices. **Tools → Refresh Models**
starts the same request. Both controls are unavailable while the refresh runs.
Check **Status** for the model counts or an error message.

![Refresh Models beside the Video model selector in the Project tab](../images/video-project/refresh-models.png)

- **Image-to-video** uses a supplied still or generates one from scene 1, the
  overall style, and character descriptions. Each later scene starts from the
  previous scene's final frame.
- **Reference-to-video** requires a checked character with an image in each
  scene that needs a new clip. Compatible models offer **Use previous frame**
  or **Use previous frame as reference**.
- **Text-to-video** receives the written scene prompt and character
  descriptions.

Choose **Generation resolution**, **Aspect ratio**, and **Maximum segment
length** in the wizard or **Project** tab. The defaults are `1080p` and `16:9`
when supported, along with the longest advertised clip length. New projects
keep the generated frame dimensions in the final export, including title cards.

The default model name shown before a successful refresh is only a placeholder.
Refresh the catalog to select a live model for each new clip.

### Combine character references with the previous frame

For a continuous shot, use the last frame to carry the composition and motion
into the next scene. Keep the same characters selected to guide their appearance.

1. On **Project**, choose **Refresh Models**. In **Scenes & Characters**, select
   scene 2 or a later scene. Choose a compatible **Reference-to-video** model
   under **Scene model**, such as Kling O3 Standard or Pro.
2. Check **Use previous frame** and select the characters in this shot. For
   Kling, each character needs a front view. Side and back views are optional.
   Describe what happens next in **Scene prompt**.

![Scene 2 with Kling O3 Standard, Use previous frame checked and Mara Vale selected](../images/video-project/reference-continuation.png)

3. Open **Preview**. **Start frame · Previous scene** shows the preceding
   clip's final frame. The numbered character thumbnails follow it. Select
   **Render Settings…** to review the prompt and its character tags.

![Preview showing the previous frame, the first character element and its three views](../images/video-project/reference-continuation-preview.png)

4. Choose **Start Generation**. The builder reuses the preceding clip if
   available or generates it first. It sends the last decoded frame and the
   selected character views in the same request. After rendering, compare
   the start input with **First frame of saved clip** to check the handoff.

**Use previous frame** is saved per scene and starts unchecked. It appears
after scene 1 for supported reference models. Grok Imagine R2V takes character
references alone. If you change the previous clip, the continuation prompt
or a selected reference image, the builder checks for a matching cached
continuation before requesting a new clip. [Venice reference inputs](https://docs.venice.ai/guides/media/reference-to-video)

### Continue with Wan 3.0

Choose the Wan 3.0 variant that fits the cut. Both appear in the model list
after **Refresh Models**. The catalog marks both as uncensored.

- **Wan 3.0 Reference** (`wan-3-0-reference-to-video`) uses the preceding
  frame as a visual guide alongside the characters. The model can change the
  composition of the first frame.
- **Wan 3.0 Image-to-video** (`wan-3-0-image-to-video`) takes the preceding
  frame as the opening image. It receives the selected character descriptions
  in the prompt. Use this when the opening composition needs to match.

For a short reference test, keep the existing clip and select **Add Scene**
in **Scenes & Characters**. Choose **Wan 3.0 Reference** under **Scene model**,
set **Selected scene duration** to **5 seconds** and check **Use previous frame
as reference**. Select the characters and describe the next action. The same
control works with the Wan 3.0 Prime, Pro and Prime Pro reference variants.

![Wan 3.0 Reference selected for a five-second continuation with Use previous frame as reference checked](../images/video-project/wan-frame.png)

In **Preview**, check **@Image1 · Previous frame**. Character images start
at `@Image2`. A character's multi-view sheet occupies one image slot. The
previous frame takes one of Wan's ten slots, leaving up to nine characters
with images. **Render Settings…** shows the prompt with these tags.

![Wan 3.0 Preview showing the preceding frame and Mara Vale's contact sheet as two of ten references](../images/video-project/wan-frame-preview.png)

Choose **Estimate Cost** to check the price for the new clip, then **Start
Generation**. For a saved, valid opening clip, the builder quotes and submits
only the continuation. Compare the new clip's first frame with the input in
**Preview**. If the cut needs a closer match, switch that scene to the
Image-to-video variant and check the estimate again before rendering.
[Wan 3.0 inputs and limits](https://docs.venice.ai/guides/media/wan-3-0)

### Continue a rendered scene with another model

Suppose scene 1 is a finished 30-second Reference-to-video shot. You can
keep it and extend the action with a shorter Image-to-video clip.

1. Open the project and choose **Refresh Models** on **Project**. Keep the
   existing project model and the saved scene MP4 in `video/scenes/`.
2. On **Scenes & Characters**, choose **Add Scene**. Select the new scene
   and choose an **Image-to-video** model under **Scene model**. The first
   scene keeps its original settings.
3. Choose **Selected scene duration** and describe the next action in
   **Scene prompt**. For example, *Continue toward the lighthouse. The beam
   sweeps across the waves as the boat drifts into the harbor.*

![Scene 1 has a saved 30-second clip. Scene 2 uses a 10-second Image-to-video model.](../images/video-project/scene-model.png)

4. In **Preview**, check that scene 1 says **Saved clip will be reused**.
   Select scene 2 and check **Start frame · Previous scene**. This is the
   final decoded frame of scene 1. You can inspect it before rendering scene 2.
5. Choose **Estimate Cost**, then **Start Generation**. Confirm replacement of
   the assembled MP4 if prompted. With both the opening and title already
   available, only the new clip needs generation. The builder sends the last
   frame of scene 1 as the image input for scene 2, then joins the clips.

**Project default** inherits the model and limits from **Project**. An
explicit **Scene model** choice is saved with that scene. The builder uses the
project resolution and aspect ratio where supported and picks compatible
values otherwise. If the current duration is unsupported, the selector
starts at the new model’s longest duration. Check the resulting settings in
**Preview**. When models produce different sizes, the assembled video fits
both clips to the first clip’s frame size, adding padding where needed.

For an extension, write only the new prompt. **Plan Scene Prompts…** replaces
the whole plan and can cause earlier scenes to render again. If a preceding
clip is missing, the builder must render it before the continuation can start.
The model controls the motion after the handoff, so compare the actual first
frame of the new clip with the supplied start frame in **Preview**.

## 5. Write the overall style and scene prompts

### Overall video style

The overall style is prepended to every generated scene prompt. Put global
decisions here rather than repeating them in each scene, for example:

```text
Cinematic neo-noir photographed on anamorphic lenses. Rainy night exteriors,
deep blue shadows, warm practical lights, restrained handheld movement, subtle
film grain, realistic anatomy, and consistent wardrobe throughout.
```

Useful global details include visual medium, period, palette, lighting, lens,
camera language, pacing, wardrobe rules, and recurring locations.

### Plan scene prompts from lyrics

1. Set the video style on **Project** and check the scene durations in
   **Scenes & Characters**. Use **Rebuild from Audio** before planning if the
   queue needs to cover a different soundtrack. Select recurring characters
   in the scenes where they appear.
2. Review **Editable SRT** on **Music & Subtitles**. The planner reads the
   current text, including edits. If you entered lyrics without an SRT, the
   editor directs you here to import or align them. For instrumentals, use
   the overall style or a planning brief.
3. Above **Scene queue**, select **Plan Scene Prompts…**. With an opening
   title, choose **Song time** for subtitles starting at the song or **Video
   time** for an SRT that includes the title delay. The builder's automatic
   alignment includes that delay. This choice affects planning only. Check the
   subtitle timing separately before burning captions into the final MP4.
4. Optionally describe the story, recurring imagery, camera movement or ending
   in **Planning brief**. Choose **Plan Prompts**. The count shows how many
   scenes will receive a prompt. Planning replaces every scene prompt,
   including edited prompts and prompts for scenes with cached clips. The
   new request uses the current timing, style, brief, characters and lyrics.
5. Review the saved prompts in **Scenes & Characters**. The Venice text model
   uses credits for planning. Check **File → Project Budget…** for usage.
   **Start Generation** is a separate step.

![Plan Scene Prompts with an opening title, a directing brief and 22 scenes](../images/video-project/plan-scene-prompts.png)

Each scene gets one moving shot for its full display window. For example,
a lyric from 7 to 18 seconds informs both the 0–10 and 10–20 second scenes.
The cut stays at 10 seconds. During instrumental gaps the model uses the
surrounding scenes. The final window ends with the song, even if the clip
length rounds up to a supported duration. Image-to-video planning continues
the action from the prior frame. Independent scenes include their own opening
composition. Cancellation or an incomplete response preserves the existing plan.
Planning leaves previous clips on disk. A new plan uses a separate cache for
independent shots. Image-to-video reuses a clip only when its inputs, including
the prompt and preceding frame, still match.

### Scene prompts

Select a scene in the queue and describe what should happen during that clip.
An empty scene has a circle, and a scene with a completed prompt has a bullet.
During generation, a scene changes to a check mark after its generated or
reused MP4 passes validation. Only scenes that still require generation need a
non-empty prompt and model-supported duration; reusable scenes are not submitted
again.

A strong scene prompt usually identifies:

- The location and starting composition.
- The characters present and their actions.
- Camera position and movement.
- Lighting, weather, and important props specific to the scene.
- The desired final composition or pose.

Example:

```text
Wide street-level view outside the flooded theater. Mara steps from beneath
the marquee, crosses toward camera through ankle-deep water, and looks over her
shoulder as a tram passes behind her. Slow dolly backward, natural body motion,
reflections rippling in the foreground. End on a medium close-up with Mara
facing frame right.
```

The application adds the scene number and duration, character-continuity
details, and an instruction not to render captions, logos, watermarks, or other
visible text. These instructions improve consistency but cannot guarantee a
particular model's output.

For independent scenes that need to cut naturally together, describe the
ending state in the first prompt and repeat it as the starting state in the
next prompt. In Image-to-video, describe the action that continues from the
frame the application supplies.

### Preview a scene

Select a scene in **Scenes & Characters** and choose **Preview Selected Scene**
or open **Player**. The selected scene's local MP4 plays automatically. Choose
another scene from the **Scene** list to play it and update the queue selection.

![The Player tab playing scene 2 with the scene selector, playback controls and timeline](../images/video-project/player.png)

Choose **Pause** to hold the current frame and **Play** to resume. Drag the
slider to seek or choose **Stop** to return to the beginning. **Mute** silences
the clip. Leaving **Player** stops playback.

The player uses the audio embedded in the scene file. To hear the project
soundtrack, use the play button on **Project**. The final soundtrack mix,
title and subtitles appear in the assembled video.

If a clip is missing, **Player** shows a message. You can choose another scene
without starting generation. For Image-to-video, the builder checks the saved
opening image and the sequence of clips leading up to the selected scene.
Playback is available after the current background job finishes.

### Preview scene inputs

Open **Preview** and choose a scene from the **Scene** list. This also selects
the scene in **Scenes & Characters** and **Player**. Check the model, duration,
resolution, aspect ratio and cast above the images. If the builder can reuse
the saved clip, the summary says **Saved clip will be reused**. Changes to a
scene's cast affect new generation. To render a replacement, move the saved
clip out of the scene cache first.

![Preview showing the reference count, tagged thumbnail, saved frames and Mara Vale's contact sheet and views](../images/video-project/inputs.png)

Select **Render Settings…** to review the output filename, audio, title,
subtitle settings and the prompt for a new clip. This includes the overall
style, character descriptions and automatic continuity instructions. The
dialog uses the current editor settings. Refresh models on **Project** to
check the selected model's current capabilities.

![Render Settings showing the output path, soundtrack choice and full scene prompt](../images/video-project/render-settings.png)

Use **Add Character…** to choose a character from the shared or project
library. **Remove Character…** removes the selection from this scene alone.
Both controls update the same checkboxes in **Scenes & Characters**.
Save the project to keep your changes.

For **Reference-to-video**, the summary shows how many image slots the scene
uses and the selected model's limit. A character with several views uses one
slot. A character with a description alone uses none. At the limit, the picker
offers only characters without images. If you switch to a model with a lower
limit, the builder keeps the cast. For a new clip, the summary flags any
excess. Remove characters with images or choose a model with more slots.

The thumbnail strip shows the scene inputs in upload order. Click a thumbnail
to find its larger preview. Double-click it or choose **Open in Viewer** below
an image to open it in your desktop's default app. For a long cast, scroll
horizontally through the strip. Scroll down to inspect other images and frames.

- **Start frame** and **Last frame** show the first and last decoded frames of
  an independent scene's saved clip.
- For **Image-to-video**, **Start frame** shows the opening image in scene 1.
  For later scenes it shows the preceding clip's final frame. Compare it with
  **First frame of saved clip** to check the transition. You can inspect the
  input before generating the new clip.
  The opening frame is the single input thumbnail for this mode.
- For a reference scene with **Use previous frame**, the start frame appears
  before the character thumbnails and uses no character slot.
- With **Use previous frame as reference**, Wan counts the preceding frame
  as the first reference image and numbers characters from `@Image2`.
- For each selected character, check the available front, side and back
  images. Flat reference models use a **Contact sheet** for multiple views.
  Kling elements use the individual views.

Missing files appear as messages in their image panels. Reopen **Preview** to
refresh the images after editing a file. MediaMan views download to temporary
storage for the preview. The viewer opens local source files directly and
uses temporary PNG copies for extracted frames, remote images and contact
sheets. Opening this tab starts no Venice generation.

## 6. Use the character library

The global character library is shared across projects and application runs. On Linux
it is stored at:

```text
~/.local/share/venice-ai-video/
  characters.json
  images/
```

The library's `images/` directory is dedicated to character reference images.
Each project also has its own library at `characters/characters.json`, with
reference images in `characters/images/`. Project-local characters are available
only in that project and appear with a `(Project)` suffix in character selections.
Global and private characters may have the same name and can be selected separately.

Select **Character Editor…** to create single-image objects or three-view character designs and refine
individual images. See the [Character Editor user manual](venice-ai-character-editor-user-manual.md).
When you return, choose **Reload** to load its saved changes. You can also use
the built-in **New** dialog and provide:

- **Library** chooses Global or Project storage.
- **Name** must be unique within the selected library without regard to letter case.
- **Description**: appearance, age, wardrobe, distinguishing features, and
  other identity details that should remain stable.
- **Reference image**: an optional PNG, JPEG, or WebP file.

Use **Inspect / Edit** or double-click a character to revise it. Renaming a
character updates its selections in the current project. **Delete** removes the
character from the shared library and from the current scene selections after
confirmation. It does not delete the referenced image file.

For each scene, check only the characters that appear in it. With a reference
model, their images are uploaded in the displayed character order and prompt
tags such as `<Image 1>` or `@Image1` are generated automatically. A model's
reference-image limit applies separately to each scene. The builder checks
pending scenes before estimating cost or generating clips. It lists scenes
without images and blocks generation when a scene exceeds the limit or a
selected file is missing. Reusable clips need no new images.

![The Project tab shows the reference requirement below the model settings](../images/video-project/reference-requirement.png)

Flat reference models receive one reference sheet per character, or the
single image when only one view exists. Kling element models receive the
front view and any side and back views separately, grouped under one tag
such as `@Element1`. Each character uses one slot. The standalone Character
Editor retains the editable source views.
Reference images work best when each file clearly shows one character, matches
the description, and uses a readable pose and lighting. The application copies
character reference images into the library's `images/` directory and stores
their relative paths in `characters.json`. Existing available reference images
are imported when the library is opened. If a reference is missing, update it
in the character editor. To move or back up the character library, copy the
JSON file and its images directory together.

## 7. Choose the final audio behavior

**Remove audio from generated clips** is enabled by default.

- With a soundtrack and removal enabled, the soundtrack becomes a stereo
  AAC track. The final video is trimmed to the soundtrack duration plus any title card.
- With a soundtrack and removal disabled, clip audio and the soundtrack are mixed at their existing
  levels into stereo AAC. The tool does not provide volume controls or ducking.
- Without a soundtrack and with removal enabled, the final video is silent.
- Without a soundtrack and with removal disabled, the video retains any clip audio.

When a title card is selected, retained scene audio starts after the card.

### Title cards

In **Project media**, enable **Add an opening title card** and choose **Still
image** or **Generate a video**. For a still, provide an image or leave the
field blank and choose a **Title image model** to generate a still from the
**Overall video style**. **Refresh Models** retrieves the current Venice
text-to-image catalog. The default is `venice-sd35`, including for older projects.
For a video title, choose a Text-to-video model and a supported duration. It
also uses the overall style as its prompt.

When you open a saved project with an enabled title, the app reuses its title
file or prepares the missing media in the background. **Render** shows an inline
preview of a selected or generated still image, preserving its aspect ratio.
**Preview Title Card** opens the title still or video in your default viewer.
After choosing **Generated still image** in **Render**, select a **Title image model** and use
**Generate Title Image** to prepare and preview it before the full render.
The selected model and its output framing and default resolution determine the
image request. The model selection is saved with the project. Changing the model
clears the displayed generated title and uses a separate cached image for that model.

![Render tab showing the selected title image model and title preview](../images/video-project/title-image-model.png)

*Title image generation settings with a local demonstration image.*

**Start Generation** also prepares the title if needed.
**Estimate Cost** includes an uncached title video and flags a generated still
as a separate image charge. The title caption appears over the title, and the
soundtrack and generated song subtitles start after it. You can change the title
settings in **Render** after project creation.

The current generator deliberately does not request audio in the Venice scene
payload because audio support varies by model. Consequently, mixing has an
effect only when the returned clips actually contain audio.

### Vocal isolation and subtitle timing

In **Music & Subtitles**, enter the actual sung lyrics with one intended cue per
line, or leave the editor empty to use speech-to-text wording as a draft.
Choose a `.txt`, `.md` or `.markdown` lyrics file on the wizard's **Project media**
page or use **Import Lyrics...** in the editor. Both skip entire lines containing
square-bracketed text, including `[Chorus]`, `Sing [softly] here` and Markdown links.
Put directions on their own lines to keep the sung words. Markdown imports also
remove formatting, headings, metadata lines such as `**Style:**` and trailing
backslashes.

**Extract Vocals** runs Demucs locally and retains `audio/<song>-vocals.wav`.
Select **Open in Audacity** beside **Vocal stem** to edit that WAV. Silence
unwanted passages to preserve timing, then export the edited WAV over the same
file before running **Transcribe / Align SRT**.
**Transcribe / Align SRT** runs faster-whisper on that stem. It makes a second
pass over audible gaps in the vocal transcript with the voice activity filter
disabled. It saves the SRT and records its path in the project as soon as it
finishes. When lyrics were entered, their text remains authoritative and only
the word timestamps are used for timing. Review every cue, especially repeated
choruses and instrumental breaks. Use **Import SRT** or **Export Edited SRT**
for a fully manual workflow.

The isolated vocal is never used as final program audio. Rendering always uses
the original imported song. When a title card is selected, automatic SRT cues
are offset by its duration because the title precedes the song.

In **Render**, select an installed font and size. A title caption is displayed
for the title-card duration. Press Enter in the title caption field, or type
`\n`, to add another line. Choose **Title text position** to place the caption at
the top left, top center, top right, center, bottom left, bottom center, or
bottom right. The default is bottom center. For a still title, the local preview
updates as you edit the caption, font, size, or position. Each line follows the
selected horizontal alignment, and the position is saved with the project.
Multiline song subtitle cues remain centered at the bottom. Title captions and song subtitle burn-in require
an FFmpeg build with the libass `subtitles` filter. The base MP4 and sidecar
song SRT remain available when a version with song subtitles is produced.

## 8. Save and load editable projects

The wizard writes `<project>.venice-video-project.json` in the named project folder.
**File → Save Project** and **Start Generation** save to the active project file.

The project file records the project name, project directory, soundtrack path
and measured duration, audio choice,
default model and renderer settings, scene model overrides, starting image, overall style, planning brief, all scene data, lyrics and
processing paths, title-card settings, and subtitle font/size. Version-2
resource paths inside the project are saved relative to the project root.
Existing version-1 JSON files continue to load and are upgraded when next saved.

Select **File → Open Project…** or choose a document in **File → Recent Projects**
to restore those fields. Loaded scenes resolve
character selections against the global library and the project-local library
in `characters/`. Move the whole project directory to retain its local characters.
Keep the global library available as well for scenes that use global characters.

If the project has missing resource folders or recognized files outside their
expected folders, the **Organize Project Files** dialog opens. Review the
destination dropdown for each file, or select **Leave in place**. Audio belongs
in `audio/`, images in `images/`, scene clips in `video/scenes/`, other videos in
`video/output/`, and lyrics, subtitles, text, and JSON sidecars in `metadata/`.
The organizer creates missing folders, preserves existing filenames with numeric
suffixes when necessary, and updates the active project document's asset paths.
It skips temporary files, hidden files, symbolic links, nested projects, and the
project-local character library.
Choose **Skip** to open without organizing, or use **File → Organize Project Files…**
at any time while editing. Each render or vocal extraction creates a private working folder under `tmp/` and removes that subfolder on completion or cancellation. Other jobs can continue using their own folders.

Immediately after loading a project, the application checks the expected scene
MP4s in its saved output directory. Valid, correctly timed clips receive check
marks, and the status log reports how many scenes are reusable, missing, or
invalid. This inventory determines which scenes are included in a cost estimate.

After loading, use **Refresh Models** on the **Project** tab if necessary. The saved model is selected
only if its ID exists in the current live list. Also verify that the soundtrack
still exists: loading displays the saved duration but does not probe the file
again until you rebuild the scene plan or generate.

Project JSON is human-readable, but editing it by hand is not recommended.
There is no autosave while you edit. Save explicitly if you want to preserve
work before generation.

## 9. Generate the project

### Estimate cost before generation

The bottom status bar shows the current render estimate in USD and the
account's reported USD, DIEM, and bundled credit balances. The balances refresh
in the background and after generation. Use **Tools → Refresh Balance** for a
fresh lookup.

The render estimate refreshes after relevant edits. Select **Estimate Cost**
for the quote details. Pricing uses the selected model, clip duration,
resolution, and aspect ratio for media that still needs to be generated.
Reusable files are excluded. The estimate requests quotes and model pricing
without queueing video jobs.

An estimate requires a live model and supported scene durations. Image-to-video
models with automatic aspect ratio can use a supplied or cached starting image
in the quote. Still images are included when Venice publishes their model
price. The estimate flags any pending images with unavailable pricing.
Quotes are informational and the amount ultimately charged by Venice may differ.
The scene quote logged when generation starts is also reported in USD.

Before selecting **Start Generation**, confirm that:

- The project has a valid name and output directory.
- Each new scene has a prompt and a live model supporting its duration.
- Referenced audio and image files still exist. Leave **Starting image** blank
  to generate the opening frame automatically.
- Each new Reference-to-video scene has at least one character image and stays
  within the model's image limit.
- You are willing to replace the final project video if prompted.

At the start of a build, the application opens **Status**, checks existing
scene MP4s in the background, and saves the project JSON. It asks Venice for a
cost quote only for scenes that still require generation. The total is displayed
in the status log. If the
quote service is unavailable, generation continues and the log says that the
estimate is unavailable.

The application then processes each scene in order:

1. Reuse an existing scene file if it has a video stream and its duration is
   within one second of the planned duration.
2. Otherwise, compose the full prompt from the overall style, selected characters, and
   scene prompt.
3. For Image-to-video, use the opening image for scene 1 or extract the
   preceding clip's last frame. For Reference-to-video, upload the selected
   character references and include the preceding frame if enabled.
4. Queue the scene with Venice and poll until it completes.
5. Download and validate the scene MP4 in `video/scenes`.
6. Join all scene files with FFmpeg.
7. Prepend the selected still or generated title card and delay the original
   soundtrack by the configured title duration.
8. Replace, mix, retain, or remove audio according to the selected audio mode.
9. Optionally burn the approved SRT with the selected font and size.
10. Validate and save outputs in `video/output`.

The progress bar counts completed scenes. The status log stays interactive while
the project renders, and shows the model, duration plan, estimate, queue
progress, and paths of completed files. Project editing is paused during the
render. Use **Cancel Generation** to stop the run.
Cancellation stops remaining work and removes `tmp`. If a billed Venice request
has already been queued, the confirmation dialog warns that stopping locally
may not prevent that request from being billed. Successfully downloaded scene
files remain reusable after cancellation or failure.

The shared video worker stops polling when Venice reports a final job error,
including a response with a refund status. The status log retains Venice's
diagnostic for that scene.

### Face-media consent

Some Seedance requests involving faces require explicit provider consent. If
Venice returns that requirement, the application displays the explanation and
links supplied by the service. Read them and choose whether to continue. If you
decline, the project stops; if you accept, only the affected request is
resubmitted with the required consent record.

## 10. Prompting and production tips

- Decide character descriptions and the global look before writing individual
  scenes.
- Keep names spelled exactly the same in prose and in the character library.
- Use the character checkboxes as the authoritative list for each scene.
- Give each clip one clear dramatic beat rather than many rapid events.
- State camera movement explicitly and keep it achievable within the duration.
- Describe both the opening and ending composition when continuity matters.
- Avoid asking the model to draw readable titles; add titles in an editor after
  generation.
- Test a short one-scene project before committing to an expensive long build.
- If you mix model sound with music, normalize or adjust the soundtrack in an
  audio editor first because this tool mixes without level balancing controls.
- Keep the project JSON, soundtrack, reference images, scene MP4s, and final MP4
  together when archiving a production.

## 11. Troubleshooting

### No models appear

Check the keyring or environment credential and network connection, then select **Refresh Models** on the **Project** tab. The
tool accepts Text-to-video, Reference-to-video, and single-starting-frame
Image-to-video models with advertised clip lengths.

### “Refresh and select a current video model”

The text initially visible in the model box is not a loaded model record. Use
**Refresh Models** beside **Video model**, wait for the completion message, and choose an entry.

### A scene duration is unsupported

Choose a different **Scene model** or change **Selected scene duration** to a
supported value. **Rebuild from Audio** uses the project default for the timing
plan. Check the duration of each scene with a model override afterward.

### FFmpeg or FFprobe is missing

Install FFmpeg and restart the application from an environment where both
`ffmpeg` and `ffprobe` are on `PATH`. FFprobe is used to measure soundtracks and
inspect audio streams; FFmpeg joins clips and creates the final audio mix.

### A reference image is missing

For **Reference-to-video**, open **Scenes & Characters** and check a character
with an image in each listed scene. Use **Inspect / Edit** to restore a missing
image path.

For a continuous sequence without characters, select an **Image-to-video**
model in **Project** and leave **Starting image (optional)** blank. The builder
generates an opening still from scene 1 and the overall style, then uses the
last frame of each clip to start the next. Check that the new model supports
the saved scene lengths before rendering.

### A video prompt exceeds the model's character limit

The request combines the overall video style, character descriptions, scene
prompt and automatic continuity guidance. The project uses the model's
advertised character limit when available and a 2,500-character fallback for
the LongCat model family. The application shortens its automatic continuity
guidance when necessary to fit the saved scene text. If Venice rejects a scene
prompt with an explicit maximum length, the application applies that limit and
retries with shorter automatic guidance when possible. If the combined project
prompt itself still exceeds the limit, the editor identifies the scene and
character count. Shorten the overall video style, character descriptions or that
scene's prompt and retry.

### The final video is shorter than the scene plan

With a soundtrack, the final file runs for the soundtrack duration plus any
title card. If the scene plan is shorter than the soundtrack because of manual
edits, FFmpeg's shortest-input behavior can instead end the result with the
available video.

### The final video is silent

If no soundtrack was selected and the remove-audio checkbox was enabled, silence is
expected. If mixing was selected, the chosen model may simply have returned
clips without audio.

### Generation stops partway through

Read the final error in the status log. Common causes include a Venice API
error, insufficient balance, a missing local file, an unsupported model
constraint, a network timeout, or rejected face-media consent. Completed scene
MP4s remain in the scene directory and are reused when you select **Start
Generation** again. If a provider returns extra footage beyond the scene's
duration tolerance, the application trims the clip locally with FFmpeg. A
completed download is retained if trimming fails or is cancelled, allowing a
later render to retry the local trim without another generation request.

### The window will not close

The application prevents closing while models are loading or a generation is
active, to avoid abandoning a worker in progress. Wait for the operation to
finish. If the process is forcibly terminated, the current API job may continue
remotely and the local project may be incomplete.

## 12. Files and privacy

Scene planning sends the brief, style, scene timings, overlapping lyric text,
existing directions and selected character descriptions to a Venice text model.
The application sends scene prompts and, for reference models, selected
character images to Venice. For a continuation, it also sends the previous
clip's last frame as an image. The soundtrack is processed locally and is not
included in the video-generation request. The final stitching and audio work
also happen locally through FFmpeg.

Project JSON files contain local paths, prompts, and character names. The shared
character JSON contains descriptions and image paths. Treat these files as
production data when sharing or archiving them.
