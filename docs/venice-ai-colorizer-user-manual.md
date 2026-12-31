# Text Colorizer

Text Colorizer highlights typed passages and local documents using a dictionary.
It works offline without an API key.

Start **Venice AI Text Colorizer** from the applications menu or run
`venice-ai-colorizer`. From a source checkout with the dependencies installed,
run `python venice-ai-colorizer.py`.

## Colorize typed text

1. Open **Text**. Choose **Plain text** to keep literal characters and line
   breaks, or **Markdown (.md)** to extract the readable text from Markdown.
2. Type or paste your passage. Choose a **Dictionary** and decide whether to
   include the **Word frequency table**.
3. Click **Colorize Text**. The app opens **HTML** with the highlighted passage
   and optional counts. Return to **Text** to edit your passage and run it again.

![Markdown on the Text tab with Save Text and Colorize Text beside the input format](../images/text-colorizer-text.png)

![The HTML tab showing highlighted words and counts in DejaVu Serif at 16 pt on a dark background](../images/text-colorizer-html.png)

You can use **Text** without a project. The preview stays in memory and the
passage stays out of the queue.

### Set the report appearance

Use **Font**, **Size** and **Background** above the tabs. The settings apply
to the typed preview and the HTML files created by **Convert Queue** and
**Regenerate All**. While viewing a typed passage on **HTML**, change any
of these controls to see the result immediately.

- **Font** defaults to the report's Helvetica, Arial and sans-serif fallback
  list. Choose an installed font or return to **Default**.
- **Size** uses points. **Default** keeps the passage at 12 pt and the report
  body at 18 pt. A custom size sets both.
- **Background** defaults to **Light**. Select **Dark** for a dark page with
  light text. The report colors are independent of **File → Theme**.

Each project saves its own choices. Older projects start with the defaults.
Without a project, the choices apply to the current window. Changing the
appearance queues existing reports for conversion. Click **Convert Queue**
to update the files on disk. **View colorized text** shows the saved report.

### Save the original passage

On **Text**, choose **Save Text…** and select a folder and filename. The dialog
defaults to `.txt` for plain text or `.md` for Markdown. You can choose either
format. An explicit `.txt` or `.md` extension takes precedence over the filter.
The app saves the editor contents as UTF-8, including any Markdown syntax.
Confirm before replacing an existing file. To process a saved passage in a
batch, add it through **Queue → Add Files…**.

## Create a project and add documents

1. Choose **File → New Project…**. Enter a project
   name. The app creates or reuses a named folder with
   `project.venice-colorizer-project.json` and an `html/` directory for reports,
   then opens **Queue**.
2. Choose **Add Files…** to select one or more documents. **Add Directory…**
   scans a folder and its subfolders in path order. Both accept `.md`, `.txt`,
   `.html` and `.htm`, including uppercase extensions.
3. Add more files or scan again to pick up new documents. The app skips
   duplicates and symbolic links during scans.
   New projects copy Markdown into `markdown/`, plain text into `text/` and HTML sources into `html/sources/`. Hover over a source or output name to see its full path.
4. Right-click a row and choose **Remove from queue** for that document. To
   remove multiple rows, select them and click **Remove**. The source documents
   and any reports stay on disk.

![The Queue tab with the context menu open on a completed HTML report](../images/text-colorizer.png)

### Use HTML already in a shared project

Select the project's `html/` directory directly with **Add Directory…** or
choose specific HTML documents with **Add Files…**. A scan of the project
root skips the report folder. When you select `html/` directly, the app
copies eligible files into `html/sources/` and skips its own reports and
managed source copies. For example, an existing `chapter.html` stays in
place and its first colorized report uses `chapter-2.html` if available.

**Convert Queue** and **Regenerate All** also rescan a saved `html/` folder.
If the same text exists in Markdown and HTML, choose the source format you
want to colorize. Each distinct source has its own report.

## Select a dictionary

Use the **Dictionary** button above the tabs or **Dictionary → Use Dictionary**.
The choice applies to the whole project. New projects start with the shared
selection from Image to Text, Image Browser and Illustrated Story. Each project remembers its
dictionary by UUID, so a rename preserves the selection.

The bundled **Sample** dictionary highlights words such as *ready*, *missing*
and *color*. Use **Dictionary → New Dictionary…** to define groups and styles,
or **Import Dictionary…** to copy a JSON dictionary into the shared library.
See [Manage dictionaries](venice-ai-image-to-text-user-manual.md#manage-dictionaries)
for the editor, pattern syntax and storage location.

Changing the dictionary, appearance or **Word frequency table** queues every
document again. When a dictionary is missing, choose an available one before
converting. If you edited the rules while the project was closed, select
the affected rows and click **Requeue** to refresh their reports.

## Convert and inspect reports

Click **Convert Queue** to process new, queued and failed rows in order. The app
skips completed rows. Click **Regenerate All** to rebuild every report with the
current dictionary, appearance and word frequency setting. **Stop** finishes the current
document and leaves the remaining rows for the next run.

Both actions rescan folders added through **Add Directory…**, including their
subfolders. New documents join the end of the queue. A removed row can return
if its source is still in a saved folder. For older projects, select each
folder once with **Add Directory…** to save it for future scans.

Text and Markdown files use UTF-8. Plain text retains its line breaks.
Markdown and HTML become readable text with dictionary highlights. The report
uses its own styling and escapes text before inserting highlights. HTML input
uses UTF-8 with a Windows-1252 fallback. **Word frequency table** adds a
count for each matched term and group below the text.

The **HTML output** column shows the assigned filename. For example,
`chapter.md` and `chapter.txt` can produce `chapter.html` and `chapter-2.html`.
The app reserves distinct names for existing files and queued reports.
Right-click a **Done** row and choose **View colorized text** to display its
saved report in **HTML**. The app reads the existing report without converting
the source again. Select a row and click **Open HTML** or double-click it to open the report in
your default browser. **Open Output Directory** opens the project output folder.

A failed row shows the reason in **Details**. Hover for the full message.
A failed conversion leaves any previous report intact. Fix the source and
click **Convert Queue** to retry. To refresh a completed report after editing
the source, select its row, click **Requeue**, then **Convert Queue**.

## Resume a project

The app saves queue changes and each result automatically. **File → Save Project**
also writes the manifest. To resume, choose **File → Recent Projects** or
select the JSON file with **File → Open Project…**. Interrupted jobs and completed rows with missing reports return to
the queue. Missing source files stay listed so you can restore them in place.

New projects read the copies inside the project. Edit those copies to refresh
reports. Older projects can still reference the original files. Move the entire
project folder, including the source files and reports, to keep the reports
and sources with the queue.
