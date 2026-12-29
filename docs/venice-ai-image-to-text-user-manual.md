# Venice AI Image to Text

Use a Venice vision model to describe an image, write alt text, or transcribe
visible writing. The app accepts local PNG, JPEG, and WebP images up to 25 MB.

## Open the app

Run `venice-ai-image-to-text` after using the
[Linux installer](../README.md#install-for-the-current-linux-user). You can also
choose **Venice AI Image to Text** in the applications menu. From the source
checkout, activate the shared Python environment and run
`python venice-ai-image-to-text.py`.

Use **File → New Project…**, **Open Project…**, **Save Project**,
**Save Project As…**, **Close Project**,
**Open Image…**, **Scan Directory…**, **Save HTML…**, **Save Prompt…**, or **Quit**. Use
**Help → About Venice AI Image to Text…** for the application information.
Use **View → Toggle Full Screen** (`F11`) to enter or leave full-screen mode.
Use **Settings → Description Font…** to adjust the description display.

Configure the shared [Venice AI API Keyring](venice-ai-keyring-user-manual.md)
to store the key and unlock it when needed. In keyring mode the **Venice API key**
field shows the selected source. Choose **Refresh Models** or start a description
to unlock the keyring when needed. In environment mode, set `VENICE_API_KEY` in
your environment or in a local `.env` or `venice.env` file, or enter it in the
desktop app's masked field.

## Change the interface language

Choose **Interface language** at the top of the window, then close and reopen
the app. **System default** follows your operating system's preferred
languages and falls back to English. You can also choose **English**,
**Español**, **Deutsch**, **简体中文**, **繁體中文**, or **עברית** directly.
The preference is shared across Venice AI Tools. Image to Text is the first
app that uses it. Hebrew displays the interface right to left.
The shared suite menus, keyring hints and controls inside Directory Catalog use English.
The app keeps the original text of saved prompts across languages.

![Image to Text in Hebrew, with the image preview on the right and the description on the left](../images/image-to-text-he.png)

*Hebrew interface with a local sample image and a mocked Venice response.*

Use **Instructions** to request the language of the generated description.
Model names and detailed messages from Venice or the operating system can
appear in their original language.

## Describe an image

1. Select **Open Image…** and choose an image.
2. Select a **Vision model**. On first launch, the default is **Venice Uncensored 1.2**.
   Select **Refresh Models** to reload available models and prices from Venice.
3. Edit **Instructions** or choose a saved prompt for the result you want.
   For example, enter “Transcribe the visible text, preserving line breaks.”
4. Set **Max tokens** and review **Cost**. The limit includes reasoning
   tokens when the model uses them. The desktop app remembers the selected
   vision model and token limit across restarts.
5. Select **Describe Image** to send the image and instructions to Venice.
   A project saves each result automatically. In standalone mode, use
   **Copy Text** to copy the original Markdown or **Save HTML…** to export a
   standalone colorized story you can open in a web browser.

![Describe showing color and layout highlighted in the Cedar Lake description with a frequency table](../images/image-to-text.png)

*Desktop app running with a local sample image and a mocked Venice response.*

### Highlight words in a story

The app asks Venice to format each reply as Markdown, including when you use
a saved prompt. It converts the reply locally to colorized HTML and displays it
in **Describe**. Clear **Highlight words** to inspect the original Markdown.
The app still saves colorized HTML when you view the source.

**Word frequency table** starts checked and adds counts below the story.
Clear it to skip counting and omit the table from new HTML files. **Copy Text**
copies the original Markdown. The project manifest also keeps this source.

### Manage dictionaries

Image to Text, Image Browser and Illustrated Story share a per-user dictionary library and an
active selection. [Text Colorizer](venice-ai-colorizer-user-manual.md) uses
the same library and stores a selection for each project.
The [sample dictionary](../modules/sample-patterns.json)
highlights terms such as *color* and *layout*. Hover over **Highlight words**
to see the selected name.

![Dictionary menu with creation, import, editing, deletion and selection actions](../images/image-to-text-dictionary-menu.png)

- **New Dictionary…** starts with an empty group. Enter a unique short name,
  add an optional comment and define the group's patterns.
- **Import Dictionary…** opens a UTF-8 JSON file in the editor. Review the
  name, comment and rules before saving a managed copy. The original file
  can then be moved or removed.
- **Edit Dictionary…** lets you change the name, comment or rules. A rename
  keeps the dictionary's UUID and file path.
- **Use Dictionary** selects a dictionary and refreshes open previews.
  Creating or importing a dictionary also selects it.
- **Delete Dictionary…** asks for confirmation before removing a managed copy.
  Deleting the active dictionary selects **Sample**. The bundled sample is
  available for selection only.

#### Edit groups and patterns

![Dictionary editor showing group styles and two matches for the selected lake pattern](../images/image-to-text-dictionary-editor.png)

1. Select a group or choose **Add Group**. The **Name** identifies the group
   and the **Label** appears in the frequency table. Use **Pick** to choose
   text and background colors. **Preview** shows how the style looks with
   **Bold**, **Italic** and **Underline**.
2. Choose **Add Pattern** and enter a regular expression in the table. For
   example, `\blake\b` matches “lake” and “Lake” as whole words. Select one or
   more rows and choose **Delete Pattern** to remove them.
3. Select a row and type or paste sample text under **Regex Test**. The preview
   highlights matches as you type. **Test Selected Regex** runs the check
   again. Hover over the match count to see the matched text and offsets.
4. Choose **Validate** to check group names, empty patterns, regex syntax and
   duplicate patterns. **Save** validates and applies the draft. **Cancel**
   discards the edits, including any group deletions.

The library lives in `~/.local/share/venice-ai-tools/dictionaries/` or under
`$XDG_DATA_HOME/venice-ai-tools/dictionaries/` when that variable is an
absolute path. The `manifest.json` file records the active UUID and each
dictionary's name, UUID, path and comment. On first use, the app imports
the previous custom dictionary if its file is available. Changes apply to
new exports. Previously saved HTML files retain their original styling.

Imported JSON must contain a nonempty `groups` list.
Each group needs a name and one or more patterns. A word object matches a
whole word, and a string is a regular expression. Matching ignores case
and gives longer matches priority when they overlap. This example highlights
“lake” and “mountain” or “mountains” in blue.

```json
{
  "groups": [
    {
      "name": "Landscape",
      "style": {"color": "#123a63", "background": "#d7ebff", "bold": true},
      "patterns": [{"type": "word", "value": "lake"}, "\\bmountains?\\b"]
    }
  ]
}
```

Styles can include named or hex colors and the Boolean flags `bold`,
`italic` and `underline`. If a file fails validation, the app reports the
problem and retains the previous selection. Correct the source file before
importing it again.

### Work with a project

1. Click **New Project…** or choose it from **File**. Type the **Project name**
   or select a folder and click **OK**. The app creates or reuses a folder under **Projects**.
   It adds its own manifest and any missing resource directories. If an
   Image to Text project already exists there, use **Open Project…**.
   For example, setting **Projects** to `Documents/Projects` and naming the project
   `Cedar Lake` creates `Documents/Projects/Cedar Lake/`.

   ![New Project name dialog](../images/image-to-text-new-project.png)
2. Open an image from your source directory, or drag and drop one PNG, JPEG,
   or WebP file onto the image preview. The drop site is available while a
   project is open and ready for another image. Click **Describe Image** to
   generate its description.

   ![Empty project image preview labeled as a drag and drop site](../images/image-to-text-drop-site.png)

   After Venice returns a description, the app saves the original image bytes
   in the project's `images/` directory with a name such as `Cedar Lake-001-r01.png`.
   Each newly archived source image starts at revision `r01`.
   The source file stays in its original location. If it changes while a request
   is running, the app archives the described snapshot and keeps the changed file.
3. After each successful description, the app automatically saves a numbered
   story such as `Cedar Lake-001.html` in the project's `html/` directory.
   Each new description gets its own number. **Save HTML** can save a copy again
   or restore a missing file. It reuses the existing file when the contents match.
4. Continue opening images from your source directory. The app copies and names
   each described image in the same project. Describing an archived image again
   adds another description linked to that image using its existing filename.

Choose **Project History** to select a previously archived image, preview it,
and select any of its descriptions. The browser shows the model, the result,
its numbered story name, and the original instructions when available.
Use **Copy Text**, **Save HTML**, or **Open in Describe** to work with that
image again. The project manifest also stores the full description text.

![Project History displaying a numbered image and its generated stories](../images/image-to-text-project-history.png)

Use **File → Save Project** (`Ctrl+S`) to save the current vision model,
token limit, and instructions in the project manifest. Successful descriptions
also update these settings automatically. **Save HTML** (`Ctrl+Alt+S` while
a project is open) exports the selected description as a numbered HTML file.

Choose **File → Save Project As…** (`Ctrl+Shift+S`), enter a name for the copy. The app creates a separate
manifest in the named folder, copies the recorded history, images and exported stories,
renames copied files using the new project name, and switches to the copy.

![File menu showing Save Project, Save Project As and Save HTML](../images/image-to-text-project-menu.png)

Use **Open Project…** to reopen its directory and continue working. Missing
story files are restored as HTML from the saved history. **Save Project** also
restores missing files. Existing TXT stories from older projects stay in place.
Use **Save HTML** to create an HTML version from the manifest. The saved
vision model, token limit, and instructions are restored when available. The whole
project directory is portable and contains the manifest, archived images, and
exported stories. Use **Close Project** to return to the standalone workflow.
If project archiving fails after a successful description, **Save Project** or **Save HTML** retries
the local archive using the current result without making another Venice request.

### Save custom prompts

1. Enter the instructions you want to reuse.
2. Click **Save Prompt…** beside the instructions or choose **File → Save Prompt…**.
3. Enter a recognizable name and click **OK**. The prompt is stored locally in
   your application preferences and is available in the prompt dropdown after restarting.
4. Choose a saved prompt from the dropdown to load its complete text into **Instructions**.
   You can edit it before describing an image. Choose **Default instructions** to restore the built-in prompt.

To update a saved prompt, edit its instructions, click **Save Prompt…**, and
confirm replacement of the existing name. Enter a different name to save a
separate prompt. To remove a saved prompt, select it, click **Delete…**, and
confirm. Its current text remains in the instructions editor until you edit it
or choose another prompt.

### Description font

Choose **Settings → Description Font…**, select a font family and point size,
and click **OK**. The description text in **Describe**, **Project History**, and **Directory Catalog**
uses the selected font immediately. The preference is remembered across restarts.

![Description Font dialog with font family and size controls](../images/image-to-text-description-font.png)

### Open and save locations

**Open Image…** remembers the directory of the last source image you successfully
opened. While an image is loaded, opening the file picker again selects that
image in the list if it is still in the source directory. After
restarting the app, the picker opens in the remembered source directory.

![Open Image dialog with the loaded cedar-lake-poster.png selected](../images/image-to-text-open-dialog.png)

Outside a project, **Save HTML…** suggests the current image's name with an
`.html` extension in **Projects** when that directory exists. Change the root in **File → Storage Settings…**.
You can choose a different location for a single export.

![Save Description dialog using the HTML directory and suggesting forest-trail.html](../images/image-to-text-save-dialog.png)

### Cost and billing

The USD estimate uses current model rates, approximate text and image tokens,
and the full completion token limit. Image token counts depend on the model,
so actual charges can differ. The app shows the amount Venice reports after
the request when it is available. If pricing is missing, **Cost** reports that
the estimate is unavailable. Requests can still run with the selected model.

## Catalog a directory of images

1. Select **Directory Catalog** or **File → Scan Directory…**. Click
   **Scan Directory…** and choose the folder containing the images to organize.
   If the folder contains `image-descriptions.sqlite3`, the app reads it first.
   It then scans for PNG, JPEG, and WebP files in the selected folder and all its
   subfolders, including uppercase extensions. It skips symbolic links and Image
   to Text project folders. Choose a folder outside Image to Text projects.
   The app matches files by their current path relative to the selected folder.
   For example, `Trips/photo.jpg` and `Family/photo.jpg` are separate files.
   **Saved** rows appear first with their original path, approved filename,
   description, and fingerprint. Select one to review it. New paths appear
   below them as **Queued** with **Include** checked. Only these new files
   need suggestions. Records for missing images stay in the database.
   Scanning runs in a background thread, and the queue fills in batches with
   a status update as images are added.
2. Select a **Vision model** and **Max tokens** above the tabs. Use **Additional
   instructions** to request a filename convention or a description style. For
   example, enter “Start filenames with `museum-` and describe the image in two
   sentences.” The app appends this text to the built-in prompt, which requests
   a JSON object with a filename and a Markdown description. Leave the field blank to use the built-in
   instructions alone. Check the images to include and click **Generate Suggestions**.
   The app sends a separate Venice request for each included unfinished image
   using the instructions in effect when you start the batch. The queue displays the
   original path, suggested filename, description, and request status. The
   **Analyzing…** status identifies the current image. Results and progress
   appear as each background request finishes. The status below the queue shows
   the current filename, elapsed time for that request, and ready and failed
   counts. This status continues updating while waiting for Venice to respond.
   You can scroll the queue, select rows, preview images, and read completed
   suggestions during analysis.
   **Stop After Current** pauses the queue after the current request has finished.
3. Once generation finishes or stops, you can change which images are included
   and edit suggestions. Select each row to see the image and read the full
   description. Edit **Suggested filename** and **Description** as needed. The
   original file extension is preserved. The read-only **SHA-256 fingerprint** identifies
   the exact bytes sent to Venice and can be copied for verification.
   Generated names that collide with existing names or other suggestions in
   the same folder receive a numbered suffix. Failed images display their
   error when selected. Use **Generate Suggestions** to retry unfinished
   included images. To skip all failures and approve the ready suggestions,
   choose **Edit → Unselect failed items**. This clears **Include** on failed
   rows. Check **Include** again to retry an individual image.

   ![Directory Catalog showing additional instructions and a completed suggestion during analysis](../images/image-to-text-directory-catalog.png)

   To remove several images, check the **Delete** box on each row, choose
   **Edit → Delete selected items**, and confirm the move to the system Trash.
   The **Delete** boxes start unchecked and work independently of **Include**
   and the highlighted row. You can mark saved, queued, ready, or failed images.

   ![Edit menu with Copy to Project available for a saved image and a failed image marked for deletion](../images/image-to-text-directory-edit-menu.png)

   Right-click a row and choose **Open in Image Viewer** to open its file with
   the system's default image viewer. This action is available during analysis.
   Once analysis finishes or stops, choose **Move to Trash…** and confirm to
   move the actual image into the system Trash. The queue removes the row after
   a successful move, discarding any unapplied suggestion for that image.
   Saved catalog descriptions are kept so a restored image can retain its
   description. If a move fails, the row stays in the queue. During a bulk
   move, the app continues with the remaining files and keeps failed moves
   checked for retry.

   ![Directory Catalog row context menu with Open in Image Viewer and Move to Trash](../images/image-to-text-directory-context-menu.png)

4. When every included image has a suggestion, click **Approve & Apply…** and
   confirm the dialog. Each approved image stays in its own folder. The app
   saves all approved descriptions to `image-descriptions.sqlite3` in the
   selected folder.
   Files keep their original bytes, and existing filenames are protected from
   replacement. If a proposed name conflicts or a source has changed since
   generation, the app reports the error before applying the batch. The queue
   marks successfully applied images **Saved**.

5. To copy a catalog entry into a project, open or create the project and
   return to **Directory Catalog**. Select a **Saved** row and choose
   **Edit → Copy to Project**. For a **Ready** row, first use **Approve & Apply…**
   and wait for the status to change to **Saved**. You can also select a saved
   image from an earlier scan.

   The app checks the image fingerprint, copies the image into `images/`,
   writes the approved description as a numbered HTML file in `html/`,
   and saves the project manifest. It then switches to **Describe** and shows
   the project copy and description. The original stays in the catalog folder.
   Use **Highlight words** to review the copied description and its word counts.
   The new entry appears in **Project History** with the catalog's model ID.
   This operation runs locally and uses no Venice credits.

Scanning and previewing suggestions leave the files in place. The directory
chooser remembers its last location. Unapplied suggestions are kept in memory
until the queue is replaced or the app is closed. The app asks before
discarding generated suggestions.

The SQLite database contains an `image_descriptions` table with `image_path`
(the current path relative to the database directory), `original_name`
(the filename before approval), `description`, `model`, `sha256` (the 64-digit
hexadecimal SHA-256 fingerprint of the image file's bytes), and
`updated_at`. Move the entire directory tree with the database to preserve
the links. Rescanning restores saved descriptions and adds newly discovered
paths to the queue. Use the standalone
[Image Browser](venice-ai-image-browser-user-manual.md) to search the saved
descriptions and preview the images. You can also query the database with the
SQLite command-line utility, if installed.

```bash
sqlite3 image-descriptions.sqlite3 'SELECT image_path, sha256, description FROM image_descriptions;'
```

The application uses the Python standard-library SQLite driver. No separate
database server is needed.

## Command line

List vision models and their USD rates, then use an ID from the first column
to select a model. `--estimate-only` fetches model pricing and reads the image
locally. It sends no image to Venice.

```bash
venice-ai-image-to-text --list-models
venice-ai-image-to-text ./reference.png --model venice-uncensored-1-2 \
    --prompt "Write concise alt text." --max-tokens 1024 --estimate-only
venice-ai-image-to-text ./reference.png --model venice-uncensored-1-2 \
    --prompt "Write concise alt text." --max-tokens 1024 > description.md
```

Use the same model, prompt, and token limit on both commands to estimate a
particular request. During generation, the CLI sends the estimate, charges
reported by Venice, and any warnings to standard error. Standard output
contains the original Markdown, so it can be piped or redirected.
