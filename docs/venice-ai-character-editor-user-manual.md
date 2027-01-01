# Venice AI Character Editor

The Character Editor is a standalone workspace for reusable character designs.
Create one image for an object or a matching set of front, side and back
views for a character. Generate from text or reference images and refine
the results using the existing
[Image Editor](venice-ai-image-edit-user-manual.md).

![Character Editor showing a project-local character with front, side and back views](../images/character-editor/01-turnaround.png)

*Offline demonstration using synthetic character illustrations and sample model metadata.*

## 1. Installation and startup

Follow the [suite installation guide](../README.md#installation), then open
**Venice AI Character Editor** from the applications menu or run:

```bash
venice-ai-character-editor
```

Use the File menu to create a character, open a project library, save the
character, or quit. Create the project itself in its corresponding video,
slideshow, Suno music or Reference to Image application. The Help menu provides an About
dialog for the Character Editor.
Use **View → Toggle Full Screen** (`F11`) to enter or leave full-screen mode.

To open a particular project's character library directly, supply its project JSON.

```bash
venice-ai-character-editor "/path/to/project/project.venice-reference-to-image-project.json"
venice-ai-character-editor "/path/to/project/Harbor Light.venice-render.json"
venice-ai-character-editor "/path/to/project/song.venice-video-project.json"
venice-ai-character-editor "/path/to/project/song.venice-slideshow-project.json"
```

Suno music project JSON files can also be opened to prepare character assets
within the music project. Video Generator, Video Project Builder, Music Slideshow and Reference to Image provide a
**Character Editor…** button that opens the editor with the current project.

The editor supports the shared [Venice AI API Keyring](venice-ai-keyring-user-manual.md).
In keyring mode, Venice operations request unlock when needed. In environment
mode, the editor accepts `VENICE_API_KEY` from the environment, the supported local
`.env` or `venice.env` files, or the masked **API key** field. An API key is
required for model refresh, generation and prompt-driven editing. Local library management,
image imports and previews work without one. Choose **File → Theme → Light**
or **Dark** to change the appearance. Your preference is remembered and also
applies to the integrated Image Editor window.

The window fits itself to the current display. On a compact or highly scaled
screen, scroll the editing workspace to reach model, preview and save controls;
the character-library pane remains independently usable.

![Character Editor in Dark theme](../images/character-editor/03-dark-theme.png)

## 2. Choose a character library

The **Character library** dropdown initially offers **Global Library**. Select
**Open Project…** and choose an existing video, slideshow, Suno or Reference to Image project JSON
to add that project's library to the dropdown. Switch between the two libraries
as needed.

- Global characters are available to all video and slideshow projects and the
  Image Generator and Reference to Image apps.
- Characters in a project library are available in that particular project.
  The same name may exist in both libraries. The project builders display
  private characters with a `(Project)` suffix and store their selections
  independently of global selections.
- **Copy to Other Library** creates a draft copy of the selected saved
  character in the other library. Review the name and save the copy there.

Select **New Character**, or select an existing character in the list. Enter the
unique name, appearance and distinctive details in **Description**, and visual
style or other generation instructions in **Generation prompt**. Select
**Save Character** to persist the definition. **Reload** refreshes the active
library from disk.

Renaming or deleting a character can affect projects that reference its name.
When using the standalone editor, update affected scene or slide selections
in those projects after renaming. In Video Generator, use **Characters → Choose…** to replace the missing name. Deleting a library entry retains its image
files. A concurrent change to the selected character is reported at save time.
Reload to review the newer version before editing it again.

### Use a single image for an object

1. Choose **New Character**. Enter a name such as *Oak chair* and check
   **Single image** beside **Name**. The editor shows one preview.
2. Choose **Import…** to use an existing PNG, JPEG or WebP file. You can
   also choose **MediaMan…** to select a stored image. For a new design,
   enter a description such as *Honey oak chair with a slatted back, tapered
   legs and brass studs*. Add the desired angle and style to **Generation
   prompt**.
3. For text generation, choose **Refresh Models**, select a text-to-image
   model and check the **Image** estimate. **Generate Image** makes one
   request with instructions to show the entire subject. Check **Use prompt
   as written** to send just the generation prompt. **Generate from Image…**
   uses the image-to-image model to create a version from a reference.
4. Inspect the result with **Full Screen** or refine it with **Edit…**.
   Choose **Save Character**. The library remembers the layout and the
   reference apps use the single image directly.

![Oak chair in Single image mode with one preview and a single generation estimate](../images/character-editor/04-single-image.png)

If you check **Single image** on an existing turnaround, the front becomes
the active image. The editor retains the side and back images so you can
restore them by clearing the checkbox. Only the active image is used for
reference requests. Older entries open in the three-view layout so you can
still complete their missing angles.

## 3. Generate the turnaround

1. Select **Refresh Models** beside the API key to update both model lists.
   The editor keeps each selected model if its ID is still available. The
   initial model IDs are `venice-sd35` and `firered-image-edit`.
   **[Uncensored]** appears only when Venice explicitly marks a model as
   uncensored. A missing flag leaves the model ID unmarked.
2. Choose the **Text-to-image model**, the **Image-to-image model**, and an
   **Aspect ratio** supported by the front model. A tall aspect ratio suits
   full-body character designs. **Front resolution** lists available tiers.
   **Model default** uses the advertised default or the first available tier.
   **Safe mode** asks Venice to blur images it classifies as adult content.
   It starts off, matching the Image Generator. The editor remembers the
   resolution and Safe mode settings.
3. Review **Estimated cost (USD)**. **Front** covers one text-to-image request.
   **All 3** adds two edits. **Missing** covers only the views that still
   need images, including those marked **no visible detail**. Estimates use
   base prices from **Refresh Models** and exclude retries and extra input
   charges. An unavailable price means the editor cannot calculate that estimate.
4. Select **Generate Front** to review one image. To try another design, change
   the **Description** or **Generation prompt** and select **Generate Front**
   again. Each attempt uses the current text and replaces only the front in
   the draft when successful. You can save just the front at this point.
   To compare a prompt with the Image Generator, select **Use front prompt
   as written**. The front request then uses only the text in **Generation
   prompt**. Side and back requests still use the character description and
   angle instructions. Match the model, resolution and aspect ratio in both apps.
5. Select **Generate Missing Views** to use the reviewed front for the remaining
   angles. To replace an existing side or back view, use **Clear** on that
   view first. Alternatively, select **Generate All 3 Views** to start a new
   turnaround with a new front and both edits in one operation.
6. Check the pose, clothing and proportions across the views. Select
   **Save Character** to publish the draft to the selected library.

A complete new turnaround uses one text-to-image request and two image-editing
requests. If a subsequent request fails, the completed views are retained in
the draft. Select **Generate Missing Views** to complete the set using the
available front image. When a front image is already available, the missing
side and back views require only the image-to-image model and API key. You can
also use this feature on an older character with an existing single reference.
Model availability and charges depend on
Venice's current offerings and your account.

If a view shows **no visible detail**, the image looks like a solid color or
smooth gradient. The editor displays the saved image and flags its pane.
Use **Import…** to replace it, or choose another model and generate a new view.
The editor rejects a blank generated view before replacing the draft. If a
new front is blank, generation stops before the side and back requests.

With the three-view layout, an existing lone image appears in the **Front view** pane. When
multiple views are available, the video, slideshow, Reference to Image and Image Generator
applications combine them into one reference sheet for reference-based generation.

## 4. Generate, import and edit individual views

Use **Generate from Image…** in any of the front, side or back panes to generate
that angle from a reference image.

1. Select a character or start a new one. Enter an optional description and
   generation prompt to guide the reference-based generation.
2. Choose the **Image-to-image model** and **Aspect ratio**. The selected ratio
   is used when the model supports it.
3. Select **Generate from Image…** beneath the view you want to create. Choose
   any available view of the current character or **Image file…** to select a
   PNG, JPEG or WebP reference. If the character has no images yet, the file
   chooser opens directly.
4. The editor sends the selected source image, character instructions and the
   requested angle to Venice in one image-to-image request. The request runs in
   the background. A successful result replaces the target view in the draft.
   The other views remain available, and a failed request retains the target's
   previous image.
5. Review the result and select **Save Character** once the character has a name.

For a completely image-based turnaround, generate the **Front view** from a
reference file and then select **Generate Missing Views**. The front image
serves as the reference for the two remaining angles.

Select **Full Screen** beneath the front, side or back image to inspect that
view. The preview covers the whole display, including the desktop panel area,
and fits the image without cropping. Press **Esc** to return to the same draft. The button is available
whenever the view has a readable image, including an unsaved one.

Each view has its own **Import…**, **Edit…** and **Clear** buttons. Import PNG,
JPEG or WebP images to fill or replace the selected view. **Clear** removes the
view from the draft. Save the character to commit library changes.

### Use MediaMan for character views

Reference to Image reads the saved character's MediaMan views when generating
an image. See the [Reference to Image guide](venice-ai-reference-to-image-user-manual.md#use-mediaman-character-views).

Install the [MediaMan picker](../README.md#use-mediaman) on Linux and connect with
your MediaMan user token. The picker uses GNOME Keyring. Choose **MediaMan…**
in the front, side or back pane, select a file to preview it, check it and
choose **Use selected**. The editor downloads the image for the draft and keeps
its server and resource ID in the local character definition.

In **Single image** mode, choose **Save image to MediaMan…** and specify a
PNG filename such as `Oak-chair.png`. **Save Character** uploads only that
image using the chosen name.

To store generated views, select **Save views to MediaMan…** and choose a
writable folder and a PNG base name. For example, `Mara.png` requests
`Mara-front.png`, `Mara-side.png` and `Mara-back.png`. You can choose the
destination before generating or after reviewing the images. Select
**Save Character** to upload the local views and save the definition. This
also works for an existing local character. The editor remembers the chosen
destination for future edits. Existing MediaMan selections keep their IDs.

When you replace a view, MediaMan assigns a new ID and a unique filename.
If a transfer fails, keep the draft open and select **Save Character** again.
The editor reuses completed uploads and retries the remaining images. If an
existing remote image cannot be read, select **Reload** after restoring access.
The editor disables **Generate Missing Views** while a remote view is unavailable.

Select **Edit…** to open the chosen view in an integrated Image Editor session.
The session uses the Character Editor's **Safe mode** setting. Changing the
switch in the session also updates the character workspace.
The edit model can be changed within the session. **Refresh Models** here
updates the editing models and their **[Uncensored]** labels. Enter a prompt and select
**Apply Edit**. Use the comparison panes, **Undo**, **Redo**, **Reset to
Original** and revision history to refine the result.

![Integrated Image Editor showing the selected character front view and edit prompt](../images/character-editor/02-edit-view.png)

Select **Use This View** to return the selected revision to the character draft.
The other two views remain available in the character editor. Review the full
turnaround after editing and use **Save Character** to publish the chosen image.
The revision history is kept for the current editing session. If you close the
session without choosing a revision, its unaccepted edits are discarded after
confirmation.

## 5. Character storage and portability

The shared library is kept at the existing location.

```text
~/.local/share/venice-ai-video/
  characters.json
  images/
```

Each project has its own character directory next to its other resources.

```text
project/
  project.venice-video-project.json
  audio/
  images/
  characters/
    characters.json
    images/
  metadata/
  video/
```

Video Generator stores its project library in `characters/` beside the
`*.venice-render.json` file, even when the output directory is elsewhere.
Use a separate folder for each project to keep the libraries independent.
The first character save creates the library and image directory.

New Video Project Builder, slideshow and Suno projects create `characters/images/` as part of
their directory layout. The `characters.json` file is created on the first
save to that library. The project organizer preserves the character directory
and its contents. Existing projects can save private characters without
changing their project JSON format.

Character records store names, descriptions, generation prompts, the single-image setting and up to three
image references. Local images are copied into the corresponding library and
stored using relative references. MediaMan views use the server and resource
ID. Copying a character to another library preserves those references. Existing
global records with one image continue to load.
To move or back up a project with local characters, copy the whole project
folder. To back up the global library, copy its JSON and adjacent images
directory. A backup of the local library preserves MediaMan references. To use
those images, the receiving computer also needs access to the MediaMan server.

In Video Generator, select **Choose…** beside **Characters**. The list reloads
each time it opens. Check the names to include in all clips and select **OK**.
The generator reads the latest descriptions and views for each render.
Text-to-video and models without flat reference support use the descriptions.
Reference-to-video models receive one image per character with views, after
any manually selected images.

In Video Project Builder or Music Slideshow, open the project's **Scenes & Characters** or **Slides** page and
select **Reload** or **Reload Character Library**, respectively. Check the
characters that should appear in the scene or slide. Reference-based generation
automatically arranges each character's available front, side and back views
from left to right on one image. The prompt identifies the sheet as views of the
same character. Each character uses one reference-image slot, even with all
three views. Single-view characters use their original image.

The combined JPEG is generated locally in `images/.reference-sheets/` and reused
until a source view changes. Edits to individual views therefore affect the next
generation request. The separate images remain editable in the Character Editor.
