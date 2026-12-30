# Illustrated Story

Edit a UTF-8 Markdown story, review its pages and save a PDF. The app runs
locally with WeasyPrint and Qt. It requires no account or Scribus installation.

## Start Illustrated Story

Install the [suite](../README.md#installation) and run
`venice-ai-illustrated-story`. From a source checkout, activate the virtual
environment and run `python venice-ai-illustrated-story.py`. On Debian and
Ubuntu, install `libpango-1.0-0` and `libpangoft2-1.0-0` for text layout.

## Create a project

1. Choose **New Project…**, enter a project
   name such as `Harbor Light`. The app creates or reuses that folder under
   **Projects**. Set the parent in **File → Storage Settings…**.
2. Type in the editor or choose **Import Markdown…** to select a UTF-8
   `.md` or `.markdown` file. Import copies the original file into `markdown/`
   and copies its linked local illustrations into `images/`. The app adds
   the text to the end of the draft and updates its image paths.
3. Choose **Add Image** to copy another illustration into `images/` and
   insert its reference at the cursor. Both import actions save the draft.
   Use **Save Markdown** or **File → Save Project** to save typing changes.
4. Resume from **File → Recent Projects** or select the named folder with **Open Project…**. Use
   **File → Close Project** to return to standalone Markdown editing.

For example, after importing `keeper.md` and adding `harbor-light.png`,
the project contains these files.

```text
Harbor Light/
  Harbor Light.json
  video/
  audio/
  images/
    harbor-light.png
  markdown/
    Harbor Light.md
    keeper.md
  html/
  text/
```

![Harbor Light with Colorize checked, a centered title, wrapped illustration and the word missing highlighted in the preview.](../images/illustrated-story.png)

If another app already uses `Harbor Light.json`, Illustrated Story saves
`project.venice-illustrated-story-project.json` instead. **Open Project…**
finds the story in the folder even when other JSON files are present.

The JSON records the working draft, imported files and illustrations as
paths relative to the project folder. The editor saves to
`markdown/Harbor Light.md`. The imported `markdown/keeper.md` retains its original
contents. If a filename is already in use, the app adds a suffix such as
`-2` to the incoming file. The working draft refers to illustrations using
paths such as `../images/harbor-light.png`. Move the entire folder to keep
those paths valid.

Imported files are independent copies. Edits to the originals stay outside
the project. Edit the working Markdown file to update the story.
Older stories with `input/` or with a Markdown draft in `text/` still open and save in their original layout.

## Open a standalone story

With no project open, choose **Open Markdown…** to edit an existing file
in place. In this mode, **Add Image** references the image at its current
location.

Save the [Harbor Light artwork](../images/manuals/harbor-light.png) beside
a file named `Harbor.md` and paste in this example.

```markdown
# Harbor Light {align="center"}

![The lighthouse](harbor-light.png){width="40%" align="right" wrap="true"}

The bell rang once, just as the sun slipped behind the island. I was trimming
the wick in the lantern room when a red boat drifted into the narrow channel below.

I knew that boat. My brother had painted it the summer we learned to row.
He had left a single stripe of bare wood along the rail, where our father
had carved our initials.

*Who had let it go?*

I took the stairs two at a time, pulling my coat on as I went. By the time I
reached the slip, the tide had carried the boat past the last piling. I caught
the painter with a boat hook and drew her in.

The second oar was missing. Under the seat, wrapped in a square of blue cloth,
lay a little brass key. It was still warm.

I looked up at the lighthouse. The lamp was burning. Someone had climbed the
stairs behind me.

---

## The letter {align="right"}

![Harbor](harbor-light.png){height="2in" align="left" wrap="true"}

**Then** I saw the paper.
```

Choose **Open Markdown…** and select `Harbor.md`. The Markdown editor opens
on the left. The preview shows the illustration on the right and the story
flowing down its left side. Drag the divider to resize either pane.

## Colorize the story

1. Choose **Dictionary → Use Dictionary → Sample** for the Harbor Light
   example. To use your own patterns, choose **New Dictionary…** or
   **Import Dictionary…** in the same menu.
2. Check **Colorize** beside **Refresh Preview**. The sample dictionary
   highlights *missing* in “The second oar was missing.” Hover over the
   checkbox to see the selected dictionary.
3. Clear **Colorize** to remove the colors. The checkbox starts unchecked
   each time you launch Illustrated Story.

The app refreshes the current draft when you toggle the checkbox or change
the active dictionary while colorization is on. It styles matching words
and phrases in headings and prose, including text in bold or italics.
Image paths, Markdown attributes and code stay untouched. The editor
and saved Markdown retain your original text. Both the preview and exported
PDF always omit word counts and frequency tables.

The selection is shared with Image to Text and Image Browser. See
[Manage dictionaries](venice-ai-image-to-text-user-manual.md#manage-dictionaries)
for patterns, colors and other styles.

## Align headings

Add a space and an alignment attribute at the end of a heading. This works
with one to six `#` marks in projects and standalone stories.

```markdown
# Harbor Light {align="center"}
## The letter {align="right"}
### Back at the pier {align="left"}
```

Choose **Refresh Preview** to see the alignment. **Export PDF…** saves the
same layout. A plain heading such as `# Harbor Light` stays left-aligned.
Illustrated Story ignores unknown alignment values. Other Markdown readers
may display the attribute as text.

## Add an image at the cursor

1. Place the cursor where you want the image in the Markdown editor. For a
   standalone illustration, use an empty line between paragraphs.
2. Choose **Add Image**. Select **Browse…** to choose an image, or enter its
   path relative to the story.
3. Choose **Left**, **Center** or **Right** under **Alignment**. For a left
   or right image, select **Wrap text around image** to flow text beside it.
4. Enter **Width**, **Height** or both. Leave both blank for automatic sizing.
5. Choose **OK** to insert the Markdown at the cursor and update the preview.
   **Cancel** leaves the editor and cursor untouched.

![Add Image with right alignment, wrapping and a width of 40 percent.](../images/illustrated-story-add-image.png)

The app uses the image filename without its extension as the description
and writes a relative path when possible. In a project, **OK** copies the
file into `images/` and records it in the JSON. Undo removes the insertion
from the editor while the image stays in the project. You can edit the description
in the Markdown. Press **Ctrl+Z** in the editor to undo the insertion.
Choose **Save Markdown** to write the draft to disk.

## Place illustrations

Use a local image path relative to the Markdown file. Place each image on its
own line with a blank line before the following paragraph. Add optional
attributes in braces immediately after the closing parenthesis.

| Markdown | Layout |
| --- | --- |
| `![Harbor](harbor-light.png)` | Center the image on its own line. Use its pixel size at 96 dpi and shrink it to fit the page if needed. |
| `![Harbor](harbor-light.png){height="2in" align="left" wrap="true"}` | Set the height and flow the following text along the right side. |
| `![Harbor](harbor-light.png){width="60%" height="8cm"}` | Fit the entire picture inside both limits and center it. |
| `![Harbor](harbor-light.png){width="250px" align="right"}` | Place the image on the right with the next paragraph below it. |

Width and height accept percentages of the printable area, inches (`in`),
centimeters (`cm`), millimeters (`mm`), points (`pt`) or pixels (`px`).
A number without a unit means pixels. The app preserves proportions and
fits the image within the page margins. A single dimension determines the
other. With both dimensions, the tighter limit controls the scale.

Use `align="left"` or `align="right"` with `wrap="true"`. Wrapping defaults
to `false`. When the image leaves less than 96 points for the text, the
next paragraph starts below it. For a new page, put `---` on a line by
itself with blank lines on both sides.

## Review and save

- Choose **Letter** or **A4** under **Page size**. Both use 48-point margins.
- Use **Previous**, **Next** or the **Page** field to move through the story.
  Choose **Fit page**, **Fit width**, **−** or **+** to adjust the preview.
- Use **Refresh Preview** after typing changes or replacing an image.
  The preview stays on the same page number. If the story has fewer pages
  after refresh, the preview shows the last page. Opening a story or project
  starts on page 1.
  With unsaved edits, the preview uses the editor text. With a clean
  editor, refresh also picks up external changes to the Markdown file.
  If the preview fails, check the indicated image path or attribute.
- Select **Export PDF…** and choose a destination. New projects suggest
  `text/<projectname>.pdf`. The app saves the exact
  PDF from the current preview. Use **Save Markdown** to keep your edits.
