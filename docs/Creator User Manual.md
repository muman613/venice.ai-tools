# Creator User Manual

Venice.ai Tools and Suno Music Project

*From a first draft to a finished film*

![Harbor Light. A lighthouse shines across an indigo sea toward a red boat on the shore.](../images/manuals/harbor-light.png)

## Contents

1. [Start here](#1-start-here) · Install, connect and choose a workflow
2. [Write and narrate a story](#2-write-and-narrate-a-story) · Story Writer, Illustrated Story, Text Colorizer and Text to Speech
3. [Create and revise artwork](#3-create-and-revise-artwork) · Image Generator, Image Editor, Character Editor and Reference to Image
4. [Describe and find images](#4-describe-and-find-images) · Image to Text and Image Browser
5. [Make a song](#5-make-a-song) · Suno Music Project and Suno Library
6. [Edit a recording](#6-edit-a-recording) · Audio Post-Processing
7. [Animate a scene](#7-animate-a-scene) · Video Generator and Classic Video Generator
8. [Build a music video](#8-build-a-music-video) · Music Slideshow and Video Project Builder
9. [Cut and export a film](#9-cut-and-export-a-film) · Non-linear Video Editor
10. [Keep a production together](#10-keep-a-production-together) · Production Project
11. [Recover and deliver](#11-recover-and-deliver) · Troubleshooting, backup and delivery

## 1. Start here

A lighthouse keeper spots an empty boat at dusk. Who brought it ashore? In *Harbor Light*, you'll tell that story in words, pictures and sound. The chapters work independently. For a first project without an account, take the cover image and a recording you own straight to chapter 9.

| What you want to make | Where to start | What to keep |
| --- | --- | --- |
| An illustrated story | Illustrated Story | Project folder and PDF |
| A narrated story | Story Writer → Text to Speech | Markdown and MP3 |
| A searchable image collection | Image to Text → Image Browser | Image tree and SQLite database |
| A song with a lyric video | Suno Music Project → Music Slideshow | Take, matching lyrics, project and MP4 |
| A film with precise cuts | Audio Post-Processing → NLVE | WAV, media, timeline and MP4 |
| Several edits of the same song | Production Project | Whole production folder |

### Set up your workspace

Make a folder called `Harbor Light` with subfolders `sources`, `projects` and `exports`. Save a copy of the [cover artwork](../images/manuals/harbor-light.png) as `sources/harbor-light.png`. It was created for this manual with OpenAI image generation. The screenshots show separate sample projects, so expect different names, files and model choices.

Open **File → Storage Settings…** in any desktop app. Use **Browse…** to select the `Harbor Light/projects` folder or choose its path from the **Projects** dropdown if you saved it recently. Click **Save**. The suite remembers the last five parent paths.

The app creates resource folders when you name a project. Select the existing folder from the project name list to share media across apps. Spaces are preserved in folder names. Each app creates its own JSON file. To continue an existing project in that app, choose **Open Project**. Use **sources** for originals and choose **exports** when saving deliverables. Keep a working copy of any image you plan to archive or rename. When an app creates its own project folder, keep its files together.

Use **File → Recent Projects** to return to one of the last five projects you opened or created in the current app. Each app remembers its own list after you close it. Hover over a name to check the full path.

### Install and launch

On Ubuntu or Debian, open a terminal in the [source checkout](https://github.com/muman613/venice.ai-tools) and run the following. Use Python 3.10 or later. Allow several gigabytes for the runtime and media libraries.

```bash
sudo apt install ffmpeg python3-venv python3-tk libpango-1.0-0 libpangoft2-1.0-0
python3 install.py --gui
```

![The graphical installer shows the destination and installation log.](../images/installer/installation.png)

Choose a destination and select **Install / Update**. Open a new terminal when installation finishes. Start a tool from the applications menu or use the command printed at the start of each section. For a terminal-only installation run `python3 install.py`. The [Linux installation guide](linux-installer-user-manual.md) covers Debian packages and updates.

From a source checkout, activate your environment and substitute `python venice-ai-image.py` for `venice-ai-image`, for example. The [source setup](../README.md#run-from-a-source-checkout) explains how to create that environment. Use **View → Toggle Full Screen** or F11 to make room for a timeline.

### Connect only the services you need

Open **Venice AI API Keyring** with `venice-ai-keyring`. Enter your Venice key and select **Store or Replace Key**. To migrate an existing environment credential, use **Import Existing Key**. Follow the native password prompts and reopen your apps. The next Venice request can ask you to unlock the keyring. Choose **Lock** when you finish.

![The keyring manager shows the credential source and lock status.](../images/keyring-manager.png)

The [keyring guide](venice-ai-keyring-user-manual.md) covers GNOME Keyring, Windows Credential Manager and macOS Keychain. Suno uses a separate account sign-in in chapter 5. Local editing, catalog browsing, colorizing and rendering existing media work without a generation account. Local vocal isolation and transcription may download model weights on first use.

Before a paid request, check the model, number of outputs, duration and displayed estimate. Try one image or a short passage first. A quote can change with the model and settings. Check download charges separately in Suno.

## 2. Write and narrate a story

### Story Writer

Run `venice-ai-story-writer`. On the **Story** tab, choose **New Project…** and name the project *Harbor story*. Leave both **.md** and **.html** checked under **Project output** to save each reply in both formats. Select **Refresh Models**, choose a chat model, and set **Max tokens** for the response. Start with genre **General** as shown below, or choose **None** for direct instructions. Use **Edit Genres** to save a style you want to reuse.

![The Harbor Light project with both output formats selected and the first response saved.](../images/story-writer.png)

Drag the divider above **Response** to give the story more room. On a smaller screen, scroll down to reach the save and export controls.

Enter this in **Request** and select **Send** or press Ctrl+Enter.

> Write a 90-word first-person story for a lighthouse keeper. Begin with a sound. The keeper sees an empty red boat at dusk. End with a question. Use short sentences suitable for reading aloud.

Look for `Harbor story/markdown/Harbor story-1.md` and `Harbor story/html/Harbor story-1.html`. Read the result aloud. If the ending gives away too much, replace the request with *Keep the opening. Rewrite the final two sentences so the keeper recognizes the oar.* Send the revision to create the second pair of files. The conversation supplies the earlier draft.

Open **History** to compare the two versions. The list shows each iteration in submission order, with its time and the opening line of the reply. Select the first entry to reread the original ending, then select the second to see the revision. Check **Show prompt** to read the request above each reply. Drag the dividers to resize the list and the prompt. A request without a reply appears as **No reply**.

![History shows the second reply with the revision prompt visible above it.](../images/story-writer-history.png)

Return to **Story** to continue editing. Reviewing an earlier reply leaves the current draft and conversation intact. **Clear Prompt** keeps the conversation. **Clear Response** starts a fresh conversation and keeps every iteration in **History**.

To resume later, choose *Harbor story* in **File → Recent Projects** or select its folder with **Open Project…**. The project restores the request editor, active conversation and full history. Without a project, the history lasts until you open or create a project or quit.

Choose **Export Directory…** to set the folder for manual exports. Select **MD** under **Save as** and use **Save Story** to save the latest response as `keeper.md`. Use **Export Session** for the active conversation or select a speech model and voice and use **Save Audio** to write an MP3.

#### Look up a word

You can use the lookup window without a Venice key or an open project. Story Writer sends the search term to the source you choose.

1. Select *light* in **Response** or place the cursor inside a word in **Request**. Press **Ctrl+Shift+D** or choose **Tools → Dictionary & Thesaurus…**. You can type a different word or phrase in the search box.
2. Choose **Free Dictionary API** under **Source** for English lookups without a key. Select **Look up** or press **Enter**. The links below the results open the Wiktionary source and license when available.
3. Read **Definitions** and open **Synonyms** to compare alternatives. The free service sometimes supplies a list for a whole part of speech. Story Writer labels these separately from synonyms for a specific definition. Select a linked word to look it up with the same source.
4. Search for *lead* and open **Homonyms**. Under **Homographs**, compare separate entries with the same spelling and check their pronunciations. Each entry can include several parts of speech. Search for *sea* to find *see* under **Homophones**. Both sources use the local Carnegie Mellon Pronouncing Dictionary for American English sound matches.

![Free Dictionary API shows two entries for lead with different pronunciations and links to homophones.](../images/story-writer-free-dictionary.png)

To use **Merriam-Webster**, register for [Merriam-Webster's Collegiate® Dictionary and Collegiate Thesaurus](https://dictionaryapi.com/). Choose **Merriam-Webster** under **Source** and enter either key or both in the matching fields. The dictionary supplies definitions and numbered homographs. The thesaurus supplies synonyms. Select a spelling suggestion to search again.

Story Writer keeps keys you type in memory until you quit. Switching sources clears results and keeps the search term and keys. To prefill the fields, set `MERRIAM_WEBSTER_DICTIONARY_KEY` and `MERRIAM_WEBSTER_THESAURUS_KEY` in your environment or a local `.env` or `venice.env` file in the working directory or application folder.

![Merriam-Webster's Synonyms tab shows alternatives for different meanings of light using sample results.](../images/story-writer-lookup.png)

### Illustrated Story

Illustrated Story copies imported resources into its project. Run
`venice-ai-illustrated-story`, choose **New Project…** and enter `Harbor Illustrated`. Choose **Import Markdown…** and select the
`keeper.md` file. Place the cursor on an empty line above the
first paragraph. Choose **Add Image**, browse to
`sources/harbor-light.png`, choose **Right** and enable **Wrap text around image**.
Enter `40%` for **Width** and leave
**Height** blank. Choose **OK** to insert this line and preview the layout.

```markdown
![harbor-light](../images/harbor-light.png){width="40%" align="right" wrap="true"}
```

Choose **Save Markdown** to save `markdown/Harbor Illustrated.md`. To resume
later, choose **Open Project…** and select `projects/Harbor Illustrated`.
Select **Letter** or **A4** under **Page size**. Check the
text beside the picture and use **Next** to inspect subsequent pages.
For colored words, choose **Dictionary → Use Dictionary** and check **Colorize**.
The preview and PDF include the colors and omit word frequency tables.
If you change the draft, choose **Refresh Preview** to review the same page
or the last page if the draft is shorter. Use **Export PDF…**
to save the reviewed pages as `exports/keeper.pdf`. The
[Illustrated Story manual](venice-ai-illustrated-story-user-manual.md)
covers sizing and page breaks.

### Text Colorizer

Run `venice-ai-colorizer` to check repeated words across drafts offline. Paste the passage below into **Text**, select **Plain text** and choose **Colorize Text**. The **HTML** tab shows the highlights and word counts.

> The light was ready. The boat was ready. One oar was missing. I knew the color of the paint on the other one.

1. To review a batch, return to **Text** and use **Save Text…** to save the passage as `keeper.md` in a scratch folder. Choose **File → New Project…** and name it *Draft review*. Use **Add Files…** for the passage or **Add Directory…** for a folder of drafts.
2. Select the **Sample** dictionary and enable **Word frequency table**. Choose **Font**, **Size** and **Background** for the project. Try **Dark** with a 16 pt font. Choose **Convert Queue**, then right-click the completed row and select **View colorized text**.
3. Find the two uses of *ready*. In `projects/Draft review/markdown/keeper.md`, replace the second sentence with *The boat rocked in the shallows.* Save the file and choose **Regenerate All** to refresh every report. To refresh just one, select its row, choose **Requeue** and run **Convert Queue**.

To highlight existing HTML exports in a shared project, select its `html/`
folder directly with **Add Directory…**. Text Colorizer copies the inputs
to `html/sources/` and gives each report a distinct filename.

![Text Colorizer shows the actions for a completed report on the Queue tab.](../images/text-colorizer.png)

For your own vocabulary, use **Dictionary → New Dictionary…**. Add a group for sea imagery and a pattern such as `\b(?:sea|tide|water)\b`. Paste a sample into **Regex Test**, validate, then save. The [dictionary instructions](venice-ai-image-to-text-user-manual.md#edit-groups-and-patterns) explain how to style each group. Reports live in the project's `html/` folder.

### Text to Speech

Run `venice-ai-tts`. For a single passage, type or paste it in **Text**. Select a **Model** and **Voice**, enter `harbor` as the **Filename** and choose a **Destination directory**. **Convert Text** saves `harbor.txt` and `harbor.mp3` together and opens **Player**. You can do this without creating a project.

For a reusable queue, prepare `keeper.md` and `reply.txt` as separate files. For the reply, try *I tied the boat there at noon. Did you find my note?*

1. Choose **File → New Project…** and name the project *Harbor voices*. Select **Add Files** and choose both documents. **Add Directory** also scans subfolders for text, Markdown and HTML.
2. Select the keeper row and choose a **Model** and **Voice**. Click **Apply Model and Voice to All** to use the same narrator for both passages. To give the reply a different voice, select its row and change **Voice**. When switching models later, use **Apply Model to All** to keep voices the new model supports.
3. Select `keeper.md` and open **Preview** to check the rendered passage. Set **Font**, **Size** and **Background** for the project. Return to **Queue** to check **Output MP3** for each document. For HTML, enable **Review extracted HTML text** to remove navigation or other unwanted text before narration.
4. Choose **Convert Queue**. When the batch finishes, **Player** plays the last successful recording. Drag the slider to revisit a phrase. Use **Pause**, **Play** and **Stop** to check pronunciation and timing.
5. Return to **Queue** and right-click another completed row. Choose **Play in app** for the built-in player or **Play MP3** for the system player.

![Text to Speech with two passages selected for removal.](../images/text-to-speech.png)

Right-click a row and choose **Remove item from queue** to keep both files. To remove several rows, Ctrl-click each row (Command-click on macOS) or Shift-click a range, then choose **Remove**. **Delete source** moves the file shown in the confirmation to the trash and keeps the row and recording. Restore the source before generating that passage again.

On a small screen, scroll down to reach **Convert Queue** and **Play in app**. Use the horizontal scrollbar if the buttons extend beyond the right edge.

Use **Stop Queue** to interrupt narration after the current request. **Convert Queue** restarts the unfinished passage. To discard the project's recordings first, choose **Clear Output and Regenerate** and confirm. This deletes the assigned MP3s before conversion, so a failed request leaves that passage without audio.

The app joins long passages into one MP3 per document. Reopen `project.venice-tts-project.json` with **File → Open Project…**. Text to Speech scans a folder when you select it with **Add Directory**. To include new documents, select that folder again. **Convert Queue** processes pending and failed rows. To record every queued passage again, choose **Regenerate All** and confirm the new Venice requests. New projects keep copies of external source documents in `markdown/`, `text/` or `html/`. Use the MP3s in chapter 6 or 9.

## 3. Create and revise artwork

### Image Generator

Run `venice-ai-image`. Choose **Refresh** to load the current catalog, prices and styles. Select a text-to-image model, an output folder and a filename prefix such as `harbor`. For a variation based on an existing still, choose a model marked **[Image-to-image]** and provide the reference.

![Image Generator with prompt, sizing, output and model controls.](../images/image-generator.png)

Try this companion image for the cover.

> Wide view of a small red rowboat on a pebble beach at dusk. A single oar crosses the bow. A folded white note sits under the oar. Indigo and amber linocut on ivory paper, visible carved lines, no lettering.

Choose **Aspect ratio** and 16:9 if supported. For **Size**, choose a supported landscape width and height. For **Res + aspect**, select a resolution tier and a wide ratio. Start with a single PNG. Check the total estimate and select **Generate Image**.

Select a saved variant to inspect it. Is the note visible at the size of a video frame? If it disappears, ask for a closer view. Save the prompt configuration as JSON from **Prompt** to keep the settings. Keep the seed and model with the image when comparing variations. Check `venice-image-gen.log` in the output directory for the recorded request and paths.

### Image Editor

Run `venice-ai-image-edit`. Open the cover using **Open Image…**. Choose an editing model and leave the initial resolution setting in place. **Safe mode** controls whether Venice blurs images it classifies as adult content. In **Edit prompt**, enter *Add a folded white note beneath the oar. Preserve the boat, lighthouse and carved texture.* Select **Apply Edit**.

![The original blossom photograph and the first warm-toned revision appear side by side.](../images/image-editor/04-first-edit.png)

The selected result becomes the next input. Try *Change the sky to deep twilight blue and keep the amber beam bright.* Compare **Original image** for the cumulative result and **Previous revision** for just the sky change.

![The comparison shows a warm revision beside a monochrome revision.](../images/image-editor/05-compare-previous.png)

To explore an alternative, select the first edit in **Edit history** and apply a different prompt. **Undo** and **Redo** navigate the session. Select the version you want, verify the right pane and choose **Save Image As…**. Save it as `harbor-note.png` beside your original. Export any other versions worth keeping before closing.

The blossom examples use *Cherry Tree in Lakones* by Elena Stravoravdi, distributed with [Ubuntu Wallpapers](https://launchpad.net/ubuntu-wallpapers). The resized photograph and color treatments in these screenshots are available under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

### Character Editor

Run `venice-ai-character-editor`. A turnaround shows the same character from the front, side and back. Use **Global Library** for a reusable keeper. For a character that should travel with a video, slideshow, Suno or Reference to Image project, use **Open Project…** and select its JSON file.

For a recurring prop, choose **New Character**, enter a name such as *Oak chair* and check **Single image**. Use **Import…** to select a photo or describe the chair and choose **Generate Image**. Select **Save Character** and use its name in your scene. [Single-image workflow](venice-ai-character-editor-user-manual.md#use-a-single-image-for-an-object)

1. Choose **New Character** and name the keeper *Mara*. Set **Description** to *Short silver hair, yellow raincoat with three dark buttons, navy boots*. Put *Full-length indigo and amber linocut, plain ivory background* in **Generation prompt**.
2. Select **Refresh Models** beside the API key. Both model lists show **[Uncensored]** for models Venice identifies as uncensored. Choose compatible models, a tall **Aspect ratio** and a **Front resolution**. Check the USD estimates, then select **Generate Front**. Revise the prompt and repeat until you like the front, or use **Import…**. Select **Generate Missing Views** to complete the turnaround.
3. Check the buttons, coat length and boots across all three views. Select **Full Screen** under an image to inspect it and press **Esc** to return. Use **Edit…** for a correction and **Use This View** to return the result to the draft. Choose **Save Character**.
4. In Video Generator, use **Characters → Choose…** to select Mara for the video. In Video Project Builder or Music Slideshow, reload the library and select Mara for the scenes or slides where she appears.

![A character turnaround in the editor with front, side and back views.](../images/character-editor/01-turnaround.png)

For [MediaMan storage](venice-ai-character-editor-user-manual.md#use-mediaman-for-character-views),
choose **MediaMan…** in a view to select an existing image. Choose **Save views to MediaMan…**
before **Save Character** to upload generated or edited views to the chosen folder.
The character definition stays in your local library.

Use **Copy to Other Library** and save the copy if you want a project version of a global character. Keep the project's `characters/` folder with the manifest.

### Reference to Image

Run `venice-ai-reference-to-image` and choose **New Project…**. Enter *Keeper at dusk*. Choose **Add Image…**
and select `sources/harbor-light.png` as the base. Use **Add Character…**
to select Mara from the global library. The app combines her available
views into a single reference sheet.

Choose **Refresh Models** and select a model with at least two reference
slots. Use **Browse…** beside **Destination** to select `exports`. In
**Prompt**, enter *Place Mara on the rocks beside the boat. Keep the
indigo and amber linocut style and the lighthouse beam.* Choose **Generate**
to save the settings and a numbered PNG. Select **Open Project…** and
choose `projects/Keeper at dusk` to revisit the scene.
[Reference to Image manual](venice-ai-reference-to-image-user-manual.md)

## 4. Describe and find images

### Image to Text

Run `venice-ai-image-to-text`. For a single caption, use **Open Image…**, choose a **Vision model**, and enter *Describe the boat, light and horizon in one sentence for a screen reader* in **Instructions**. Review **Cost** and **Max tokens**, then choose **Describe Image**.

![Image to Text shows an image, highlighted description and word counts.](../images/image-to-text.png)

Use **Copy Text** for Markdown or **Save HTML…** for a highlighted report. Clear **Highlight words** to inspect the original text. Check the result against the picture. For the cover, a possible caption is *A lighthouse casts a golden beam over dark waves beside a red boat on a rocky beach.*

Choose **New Project…** and drop a PNG, JPEG or WebP file onto the preview. After a successful description, the app copies the image into `images/` and saves a numbered report in `html/`. The original stays in its source folder. Reopen the project to review the saved descriptions.

### Catalog a folder

Work on a separate copy of the artwork folder outside any Image to Text project. The catalog workflow can rename files in place.

1. Select **Directory Catalog → Scan Directory…** and choose the folder. The scan includes subfolders. Check **Include** for just the images you want to describe.
2. Enter *Begin filenames with harbor- and mention any boats in the description* in **Additional instructions**. Select **Generate Suggestions**. Each included unfinished image uses a separate request. **Stop After Current** pauses the batch.
3. Review each proposed filename and description. Keep the file extension. Clear **Include** for anything you want to skip.
4. Select **Approve & Apply…** and confirm. Approved files stay in their folders under the new names. The root now contains `image-descriptions.sqlite3`. A changed source or name conflict requires another review.

![The directory queue shows original paths, suggested filenames and review status.](../images/image-to-text-directory-catalog.png)

### Image Browser

Run `venice-ai-image-browser` and choose **Open Catalog…**. Select the database. Type *boat* into **Filter filenames and descriptions**. Select a result, then use **Open in Image Viewer** to see it at full size.

![Image Browser displays a selected image and its saved description.](../images/image-browser.png)

Use **Dictionary → Use Dictionary** to change highlighting. The choice is shared with Image to Text. Press F5 after approving more descriptions. For a backup, copy the database and all image subfolders together so the relative paths still resolve.

### Repeat a task from the terminal

From the folder containing `harbor-light.png`, list the live models and check the cost before sending an image. Replace `MODEL_ID` with a listed ID. The first command after the listing estimates locally using fetched pricing. The second sends the image and saves the Markdown.

```bash
venice-ai-image-to-text --list-models
venice-ai-image-to-text harbor-light.png --model MODEL_ID \
  --prompt "Write concise alt text." --estimate-only
venice-ai-image-to-text harbor-light.png --model MODEL_ID \
  --prompt "Write concise alt text." > description.md
```

For editing, use `venice-ai-image-edit --list-models` and choose an editing ID. Repeat `--prompt` to apply another edit to the preceding result. Each edit is a separate request.

```bash
venice-ai-image-edit --input harbor-light.png --output dusk.png \
  --model MODEL_ID --prompt "Darken only the sky."
```

## 5. Make a song

### Suno Music Project

Run `suno-ai-music-project`. Select **Settings → Suno Authorization Browser…** if you need a particular browser profile. Choose **Connect / Refresh Models**, authorize the account in the browser, and wait for **Suno account: connected**. For remote login, see the [OAuth setup guide](suno-oauth-setup.md).

Choose **Suno Library…** at the top of the window to browse your recordings. Open or create a project before downloading. Select a format, filter by download cost and sort by **Created** or **Duration**. Choose your tracks and select **Download Selected**. The app saves audio in `audio/` and lyrics in `text/` when available. See the [library import workflow](suno-ai-music-project-user-manual.md#import-tracks-from-your-suno-library).

1. Choose **New Project…** and name it *Harbor song*. In **Song Draft**, enter a **Song title** and describe the idea in **Song prompt**. Try *A keeper finds a boat at dusk. A quiet verse asks who left it. The chorus answers with a promise to return.*
2. In **Simple** mode you can submit the description directly. For editable lyrics, choose a **Venice text model** and select **Generate Lyrics and Style**. Review the resulting **Custom** draft. You can also enter your own text and style in **Custom** mode.
3. Keep performance directions in **Music style** and sung words in **Lyrics**. Check that repeated lines are intentional. For an instrumental, check **Instrumental (no vocals)** and use **Generate Music Style**.
4. Choose the **Suno model**, **Target duration** and **Download format**. A target is a request. Use the actual downloaded length for video planning. Choose WAV for editing if your plan allows it, or MP3 for a smaller file. Save the project.

![A Custom draft shows separate music style and lyrics fields.](../images/suno-music-project/05-custom-draft.png)

Choose **Generate Songs (2 takes)** once. The app opens **Takes** to show both results. If a download requires a credit, review the prompt before approving. Select a saved row and use **Play Audio**. Compare how clearly each performance delivers the last line and how much time it leaves for the final shot.

![A completed Suno project with saved takes and playback controls.](../images/suno-music-project/09-completed-project.png)

For the take you prefer, open **Cover Art**. Edit the image prompt and choose **Generate Cover**. Venice creates a JPEG in `images/` and the app embeds it in the MP3. A WAV-only take gets a local MP3. See the [cover art workflow](suno-ai-music-project-user-manual.md#generate-cover-art).

Use **Open Folder** to locate `audio/` and `metadata/`. Keep the numbered lyrics export for the selected generation with its take. The general `metadata/lyrics.txt` reflects the editable draft and may change as you revise. The `*.suno-music-project.json` manifest records the generation history.

If a request stops or one format is missing, select its history row and use **Resume / Download**. This reuses the saved request. A new generation creates a separate request. Check the history before submitting again.

### Add drums to a guitar recording

Choose **File → Guitar to Drums…**, then **Import Guitar WAV…**. Set **Drum style** and select **Generate Drums**. Suno creates a cover and separates stems, using credits for those operations. Choose **Export Drum WAV…** and place the result at the same start time as the guitar. Listen for alignment at the first and last downbeats. If the cover changes the bar structure, see the [alignment walkthrough](suno-ai-music-project-user-manual.md#generate-drums-from-a-guitar-recording).

![Guitar to Drums with the imported guitar and drum export controls.](../images/suno-music-project/10-guitar-to-drums.png)

### Suno Library CLI

Use `suno-library` to find older recordings. The terminal and desktop share the Suno authorization. Run `suno-library login` if needed. Search by title, then copy the exact track ID from the results. Replace `TRACK_UUID` below with that ID.

```bash
suno-library search "Harbor Light"
suno-library versions "Harbor Light"
suno-library check-download TRACK_UUID --format mp3
suno-library download TRACK_UUID --format mp3 --free-only
suno-library play TRACK_UUID
```

The check reports eligibility. **Free-only** skips downloads that require credits. Playback uses local audio and FFplay. For an offline index, run `suno-library sync --with-lyrics` while connected, then `suno-library list --offline`. Export a spreadsheet-friendly list with `suno-library export --format csv -o songs.csv`. The [library guide](suno-library-user-manual.md) covers account switching and custom download folders.

## 6. Edit a recording

### Audio Post-Processing

Run `venice-ai-audio-post-processing`. Choose **File → New Project…**, select the keeper narration. The app copies recordings into the project. Use **Import audio tracks…** for the reply and give it a start time just after the keeper's last word. If you selected both at once, they start together. Select the reply and use **Position…** to move it.

![The timeline shows stereo waveforms and a selected range.](../images/audio-post-processing/timeline.png)

On **Timeline**, select a range by dragging across the waveform. Use **Start (s)** and **End (s)** for precision. Choose **Play selection** and enable **Loop** to hear a troublesome edit repeatedly.

| Editing goal | Scope and action |
| --- | --- |
| Quiet a breath without moving the next word | Select one lane, choose **Selected track** and use **Silence**. |
| Remove a long pause from all recordings | Choose **All tracks** and **Ripple cut**. Everything after the range moves earlier. |
| Keep only the spoken passage | Select the passage and use **Trim** with **All tracks**. |
| Soften the final sound | Select the last half second on the chosen recording and use **Fade out**. |

Use Ctrl+Z to undo an edit. A trim on just one track silences the material outside the selection and keeps the timeline length. Check the scope before cutting a pause in a synced recording.

### Separate and mix

To adjust instruments in a song, select the recording and a separation model, then choose **Extract stems**. The mixer replaces that recording's original lane with individual stems. The source reference remains available for comparison. For a spoken recording, you can mix the original directly.

![The mixer provides individual gain, balance and enhancement settings.](../images/audio-post-processing/mixer.png)

On **Mixer**, try lowering the background track by 3 dB. Use **Solo** to hear a single part, then clear it. If the voice is muffled, try a small **Presence** boost. Select **Render & play mix** after changes and compare with **Play recording source**. Listen on headphones for harsh consonants and on speakers for words buried by other tracks.

Save with **File → Save Project**. Check mute and solo settings before selecting **Export mix WAV…**. The full mix is stereo, 44.1 kHz, 24-bit PCM. **Export processed stems…** writes separate tracks with their individual effects, gain and balance. Use the WAV mix as the soundtrack in the next chapters.

## 7. Animate a scene

### Video Generator

Run `venice-ai-video`. Select **New…** in the **Project name** row and enter *Harbor Light*. The generator creates `projects/Harbor Light/Harbor Light.venice-render.json`. Choose **Image-to-video**, select **Refresh Models** and pick a model that supports 5-second clips. Choose **16:9** under **Aspect ratio** if the model offers it. Use **Model Settings…** to choose the resolution and other supported parameters. Browse to `sources/harbor-light.png` for the **Starting image**.

Set **Clip length** to **5 s** and **Multiplier** to **× 3**. Check that the total reads **15 s total · 3 clips**. Use the project folder under **Output destination**. The **Next render** field shows `Harbor Light-1.mp4` in an empty folder.

Use **Uncensored models only** beside **Video model** to show models that Venice marks as uncensored. **Preferred** identifies an app preference. If the current model disappears, choose a listed model or clear the checkbox to restore your previous selection. The filter resets when you open a project or change modes. Each video model applies its own content rules to each clip.

![Video Generator showing the Harbor Light project, MediaMan buttons, three five-second clips and the next render filename.](../images/video-generator.png)

With the [MediaMan picker installed](../README.md#use-mediaman), select **MediaMan…** next to an image field. Choose **Unlock & connect** or enter a token and choose **Connect and save**. Click a file to preview it. Check the images in the order the model should receive them and select **Use selected**. For a remote MP4, use **MediaMan…** beside **Output destination** and choose a writable folder and filename. Select an existing video to preview a still from its midpoint.

The generator shows download and upload progress. The project stays local and remembers the selected resources by ID. If an upload fails, use **File → Retry MediaMan Upload** to send the completed video again. The **Status log** shows the filename MediaMan assigned.

To include a recurring character, select **Character Editor…** and save the design in the global or project library. Back in the generator, select **Choose…** next to **Characters**, check the names you want and select **OK**. Mention the characters in the action. For example, add *Mara steps onto the dock* to the prompt below.

The generator adds the selected descriptions to each clip. A reference-to-video model can also use the character’s views as one image, following any manually selected reference images. For a project character, keep the `characters/` folder beside the JSON.

Describe the motion in order.

> Hold the camera still. Waves roll toward the beach. A gull crosses the beam from right to left. The light sweeps slowly across the boat. Preserve the carved lines and the position of the tower.

Select **Generate**. The app saves the project, divides the prompt into timed parts and requests quotes when available. It generates each clip in sequence and uses the preceding clip's last frame to start the next one. FFmpeg joins all three into one MP4. For a reference-to-video model, add reference images in the intended order within the model's limit.

Use **Open…** to return to the project. The file picker starts in the shared project directory. **Project name** controls the local MP4 filename. Editing it changes future local filenames and keeps the render count. Change the prompt and generate again to save `Harbor Light-2.mp4`. The JSON keeps both prompts in `renders`, along with the output references and the prompts sent for individual clips. **Save** updates the current settings without rendering. The project keeps copies of the local image files in its `images/` folder.

For a scene without a starting frame, choose **Text-to-video**. Include the framing, setting and lighting in the prompt. For example, *Close view of a brass key swinging in a lighthouse doorway at dawn, amber light, fixed camera.*

Choose **Automatic** in **Clip length** to enter a total duration. The generator finds the smallest number of clips that fit. If you see **Unsupported total**, change the total or choose a fixed length and multiplier. Enable **Retain intermediate files** to keep the separate clips, continuation frames and segment plan in a folder alongside the output. Use **Save Prompt** to export the current prompt separately.

For a failed render, check **Status log** for the clip number and the Venice error. A queue error occurs during submission. A retrieval error occurs after the clip has been queued. In automatic mode, a starting image enables continuity from the last decoded frame. With character references alone, the generator reuses the references for each clip.

### Write and render individual scenes

1. Set the model, clip length and multiplier, then check **Manual scenes**. The time selector shows each scene's start and end. For four 15-second clips, the third scene covers 30–45 seconds.
2. Write the scene prompt, or use **Load Scene Plan…** to inspect a saved `*-segments.json` file from a render's parts folder. Match the plan's model, mode and clip lengths. The editor reconstructs the prompts with the current character and reference settings. You can accept existing clips from the same plan if they used those inputs.
3. Select **Render Scene**. The editor submits the scene text as written, with any reference images sent separately. It saves the clip and opens the next prompt for review. Select **Render Scene** again when ready. **Save** keeps the prompts and selected scene between sessions.
4. Choose **Assemble Video** when all clips are ready. FFmpeg joins them locally into the next numbered MP4.

### Combine references with a starting frame

Choose a reference-to-video model in **Image-to-video** mode. Add **Reference images**, select **Characters**, or use both. The generator sends the same reference images with each scene. Support for combining them with a starting frame depends on the model. Grok reference-to-video accepts references only. [Venice reference-to-video guide](https://docs.venice.ai/guides/media/reference-to-video)

- To supply the first frame yourself, choose a **Starting image**. Each later scene starts from the previous clip's final frame.
- To begin with references alone, leave **Starting image** empty and check **Use previous frame** in **Manual scenes**. Scene 1 uses the references. Scene 2 and later receive the previous clip's final frame alongside the references. You can turn this on after rendering or importing scene 1.

Render in order when using either method. Changing a scene's prompt requires rendering that scene and its dependent scenes again. **Save** stores the frame setting with the project.

![Manual scene 2 with Use previous frame checked and a reference image selected](../images/video-generator-manual-scenes.png)

### Classic Video Generator and model lookup

Run `venice-ai-video-classic` for the fixed 60-second workflow. Choose a starting image and output MP4, describe the entire minute, and select **Generate**. This tool uses four 15-second 1080p Wan 2.7 clips. It keeps the segments, continuation frames and plan beside the output.

For a one-minute story, describe four actions in sequence. The beam crosses the water, a boat drifts ashore, the keeper walks down the steps, and the camera settles on a note. Review the joins in the exported movie.

Run `list-models > wan-models.json` with a configured Venice credential to inspect the matching Wan 2.7 model metadata. For other models, use the current catalog in Video Generator.

## 8. Build a music video

Choose **Music Slideshow** for still images, local MP4 clips and transitions. Choose **Video Project Builder** for a sequence of generated moving shots. Both can start from the WAV or MP3 and matching lyrics in chapter 5. For an instrumental, skip the lyric steps.

### Music Slideshow

Run `venice-ai-slideshow-project` and choose **New Project**. For a 24-second recording, set **Seconds per slide** to eight and use **Choose WAV / MP3…** to select the soundtrack. The final slide adjusts to cover the remaining audio. Use **Build Slide Plan** to start over with a different interval before adding images.

On **Soundtrack & Style**, select **Refresh Venice Models…** to see which models Venice marks **[Uncensored]**. Set **Safe mode** to **Off** for unblurred output, **On** for blurring, or **Use API key setting** to follow the key's preference. This applies to generated slides, reference images and title backgrounds. [Image settings](../README.md#choose-image-models-and-safe-mode)

If the project has no song-relative SRT, choose **Open Lyrics & Subtitles** to prepare timed captions or **Build Timing Only** to proceed with the intervals. For an instrumental, choose **Build Timing Only**. The subtitle editor and **Cancel** preserve the current slides. Add scene prompts or media on **Slides**.

1. On **Slides**, select each row. Use **Choose Image or Video…** for local artwork or an MP4. To reuse a Video Generator render, create the slideshow with the same folder name and select the MP4 in `video/`. For a three-image sequence, use the cover, the boat close-up and the keeper's portrait. Set **Duration** to move each change toward a natural pause.
2. On **Lyrics & Subtitles**, use **Import Lyrics…** for the matching text. Both video editors skip whole lines containing square-bracketed text in plain text and Markdown files. Choose **Extract Vocals** and **Generate Subtitles**, or use **Import SRT…** for existing timed captions. Check the first and last lines against playback.
3. On **Slides**, choose **Plan Image Prompts…** and describe the visual story in **Planning brief**. The default Venice text model writes one scene per slide using the lyrics that overlap its full duration. The app keeps existing prompts unless you choose **Replace existing prompts**. Review each **Image prompt**, select recurring characters and use **Generate / Regenerate Selected** to test a single still. [Planning walkthrough](../README.md#plan-image-prompts-from-timed-lyrics)
4. On **Title & Render**, check **Include an opening title card**. Use **Choose Image or Video…** to select a still or a local MP4. For an MP4, the app plays the whole clip silently before the song. Add a caption and set the font, placement and output size. Choose **Fade in / fade out** with a **Transition duration** of **0.25 s** for a short fade through black into the first slide.

Generated scenes are saved immediately in `images/` with the slide number in the filename. Editing the prompt keeps the current scene. Choose **Generate / Regenerate Selected** to replace it and keep the previous image in `images/archive/`. [Scene storage](../README.md#save-and-replace-generated-scenes)

![Music Slideshow with a captioned MP4 title and a quarter-second fade.](../images/slideshow-project/title-render.png)

Check every slide before selecting **Generate Missing Images & Render Video**. A missing still can trigger a paid request. A project with all local images and clips can render offline. Choose **Open Rendered Video** and check the ending against the soundtrack.

The MP4 is in `video/output/`. The editable `metadata/slideshow-song.srt` starts at the song. The rendered SRT includes the title offset. For a three-second opening title, a cue at two seconds into the song appears five seconds into the movie. Changing transitions reuses unchanged images.

### Video Project Builder

Run `venice-ai-video-project` and choose **New Project**. Select the project name, soundtrack, aspect ratio, resolution, model and maximum segment length. Enter an overall visual style such as *Indigo and amber linocut, steady camera, dusk on a rocky coast*.

Choose **Image-to-video** for continuity from the preceding frame, **Reference-to-video** for character images, or **Text-to-video** for descriptions. For image mode, select the cover as your starting image. Add a title card if desired. Keep **Remove audio from generated clips** enabled for a clean soundtrack. Select **Create Project**.

To update the model list after creating or reopening the project, select **Refresh Models** beside **Video model** on the **Project** tab. This also updates the title choices on **Render**.

![The Render tab shows model choices for a title image.](../images/video-project/title-image-model.png)

On **Music & Subtitles**, use **Import Lyrics...**, choose **Extract Vocals**, then **Transcribe / Align SRT**. The vocal stem supplies timing. The full song plays in the movie. Review repeated choruses and gaps between lines. Use **Import SRT...** to substitute a prepared subtitle file.

On **Scenes & Characters**, select Mara only where she appears. With **Reference-to-video**, each new scene needs at least one selected character with an image. For shots without characters, use **Image-to-video** and leave **Starting image** blank to generate the opening frame. Check that the queue covers the song, then choose **Plan Scene Prompts…**. For the **Planning brief**, try *Follow Mara as she returns to the harbor at dusk. Begin with a wide shot of the coast and finish on the folded note in her hand.* Select **Plan Prompts** and review each shot. The model uses the lyrics across each scene’s full duration. [Scene planning guide](venice-ai-video-project-user-manual.md#plan-scene-prompts-from-lyrics)

If you change the scene lengths, use **Rebuild from Audio** and then **Plan Scene Prompts…**. Each successful plan replaces every prompt, including your edits, using the new timing.

On **Render**, choose a font and size and enable caption burn-in if wanted. Use **Preview Title Card** to check placement.

Open **Preview** and select a scene. Check its reference count and use **Add Character…** or **Remove Character…** to adjust the cast. Double-click a thumbnail to inspect the input in your default viewer. Choose **Render Settings…** to review the planned prompt and output. For an image-to-video sequence, compare the previous scene's last frame with the first frame of the saved clip to check continuity.

Select **Estimate Cost**, save the project, then choose **Start Generation**. Keep the window open as the scenes finish. Check the status log for the output path.

To keep a character consistent across a cut, select a compatible reference model such as Kling O3 for the next scene. Select the character and check **Use previous frame** in **Scenes & Characters**. You can check the frame and character views together in **Preview**. [Combine references and the previous frame](venice-ai-video-project-user-manual.md#combine-character-references-with-the-previous-frame)

For **Wan 3.0 Reference**, select the characters and check **Use previous frame as reference**. In **Preview**, the previous frame is `@Image1` and the first character is `@Image2`. Wan uses the frame as a visual guide. Choose **Wan 3.0 Image-to-video** for a fixed opening frame. [Wan 3.0 workflow](venice-ai-video-project-user-manual.md#continue-with-wan-30)

To extend a finished shot, choose **Add Scene** in **Scenes & Characters**. Select an **Image-to-video** model under **Scene model** for the new shot. Describe the next action and check **Start frame · Previous scene** in **Preview**. Start generation to reuse the original clip and continue from its final frame. [Continue a rendered scene](venice-ai-video-project-user-manual.md#continue-a-rendered-scene-with-another-model)

Open **Player** to review the selected shot. Use the **Scene** list to switch clips and the timeline to check a cut. Look in `video/scenes/` for individual shots and `video/output/` for the assembled movie. If generation stops, reopen the saved project and inspect the unfinished scenes. The builder can reuse valid scene files. For a caption correction, keep the cached clips and review the updated render.

## 9. Cut and export a film

### Non-linear Video Editor

Run `venice-ai-nlve` to create an editable timeline. This exercise uses the cover and any short recording you own. For a completely offline first cut, use a recording from your phone.

![NLVE shows the media bin, program preview, properties and multitrack timeline.](../images/nonlinear-video-editor/editor.png)

1. Choose **Import media…** (Ctrl+I) and select `harbor-light.png` and your recording. The bin shows the audio duration.
2. Double-click the audio. Choose an audio track, **Timeline start** zero, **Source in** zero and the full **Clip duration**. Choose **Add clip**.
3. Double-click the still. Place it on a still track at zero and set **Clip duration** to match the recording. For a 12-second voiceover, use 12 seconds.
4. Choose **Subtitle…** and enter a short line, its start and duration. For a recorded *Who left the boat?* at second seven, start the cue at seven and hold it for two seconds. For a prepared SRT, use **Clips → Import SRT…** and choose zero offset to retain its timings.

![The placement dialog sets a clip's track, time and source interval.](../images/nonlinear-video-editor/place-clip.png)

### Add a cutaway and check the mix

Place a short video over the still on the video track. Set **Timeline start** to the word you want to illustrate. Clear **Include source audio** if the new shot should play silently over narration. The highest enabled picture track wins. The still returns when the video ends.

Choose **Build preview** (Ctrl+P) and press **Play**. Use **Solo** to inspect one lane. **On/Off** controls whether a track is included in the export. Clear solo before comparing the full mix. In the audio mixer, adjust volume and balance while listening. Rebuild the preview after changing clip placement, effects or dimensions.

![The NLVE audio mixer controls the balance of the timeline tracks.](../images/nonlinear-video-editor/audio-mixer.png)

Choose **File → Output size…** and select a frame size appropriate to your destination. Use **File → Save** for the editable `.nlve.json` timeline. Select **Render MP4…** (Ctrl+R) and export `harbor-light.mp4`. The result is H.264 at 30 frames per second with stereo AAC audio and burned-in subtitles.

New timelines keep imported files in the project's `media/` folder. If a referenced file moves, select it in the bin and choose **Media → Relink selected asset…**. The replacement must cover all the original source intervals.

## 10. Keep a production together

### Production Project

Run `venice-ai-production` when you want to manage multiple mixes and edits of a downloaded Suno take in one portable folder.

1. Choose **File → New Production…** and name it *Harbor Light film*. Select **Import Suno Take…** and open the Suno manifest. Choose the generation and take by number. The app copies the recording and available lyrics, preferring WAV when both formats are present.
2. Select the take and choose **Open Audio Post-Processing**. Make a mix and use **File → Save Project** in the audio editor.
3. Return to Production Project and choose **Publish Saved Mix**. This renders a numbered stereo WAV from the saved settings. For a second version, save new audio edits and publish again.
4. Select a revision under **Published mix** and choose **Open NLVE Timeline**. The first opening creates a timeline with the mix at zero. Subsequent openings restore that revision's timeline.

![Production Project displays the imported take, lyrics and published mixes.](../images/production-project/workspace.png)

Add visuals as in chapter 9. NLVE copies external imports into the production. Choose **Clips → View Production Lyrics…** for the words. Add timed subtitle clips or import an SRT. Check timing against the selected mix, especially after a ripple cut.

Save the timeline and use **Render MP4…** to write the film in `exports/`. Each mix has its own timeline. To return to an earlier cut, select its mix and open that timeline again.

### Move the production

Save and close all three windows. Copy the whole production folder, including `work/`, `media/mixes/`, `media/imports/` and the timeline files. Choose **File → Open Production…** and select `project.venice-suite.json` in the copy. Open the published mix and build a preview there. The copied production can render offline.

## 11. Recover and deliver

Choose **File → Project Browser…** and select a folder. Open **File → Project Budget…**
to review Venice usage across the project. Select **Refresh** after another
editor finishes. Check the reported and estimated USD totals, DIEM and any
unpriced requests. [Project Budget](../README.md#project-budget)

Check **References**
for missing and external files before moving the project. Open a document
from **Editors** to repair a reference, then save and press **F5** in the
browser. Use **Outputs** to find recent exports. See the
[Project Browser user manual](venice-ai-project-browser-user-manual.md).

| Symptom | What to check |
| --- | --- |
| Venice cannot load models | Check the credential source in Keyring, unlock and refresh the model list. |
| A song is missing one format | Select the existing request and choose **Resume / Download**. Review account eligibility. |
| A narration or report uses old text | Check the source path and choose **Regenerate All** to refresh the project. |
| A catalog search misses a new image | Confirm the suggestion was approved, then press F5 in Image Browser. |
| Video plays over black | Check picture track enablement, gaps between clips and missing media. Rebuild the preview. |
| A video has unexpected sound | Check **Include source audio** on video clips and the enabled audio lanes. |
| Lyrics appear too early | Compare the song-relative and rendered SRT. Check the opening title duration and any cuts to the mix. |
| A render fails | Check `ffmpeg -version`, `ffprobe -version`, available disk space and the destination. Caption rendering needs FFmpeg with the libass subtitles filter. |

### Final playback

Open the exported file in an independent player. Watch the first shot, every transition, the first sung line and the final frame. Listen for clipped words and unexpected silence. Check caption readability at the intended screen size. Keep the exported movie, the matching audio and subtitle files, and the editable project with its media.

For individual controls and advanced workflows, see the [application guide](APPLICATIONS.md). For Python integration, see the [Programming User Manual](Programming%20User%20Manual.md).
