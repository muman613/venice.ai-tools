# Project Browser user manual

Use Project Browser to find the editors, outputs and linked files in a shared
project. The browser reads the saved files on disk. It works offline without
a Venice key or Suno login.

## Open the browser

Choose **File → Project Browser…** in a desktop tool, select **Venice AI
Project Browser** from the applications menu, or run the installed command.

```bash
venice-ai-project-browser
```

From a source checkout, activate the suite's virtual environment and run
`python venice-ai-project-browser.py`.

The path at the top is the configured **Projects** directory. To switch,
choose **File → Storage Settings…**. Select a recent parent from the
**Projects** dropdown or use **Browse…**, then click **Save**. The browser
lists its immediate subfolders, including folders
without a recognized project. It skips symbolic links to project folders.
Use **Refresh** or **F5** after saving changes in an editor or moving files.
The scan creates no folders, manifests, media or index files.

## Find and open a project

1. Type part of a folder name or editor name into **Find a project or editor**.
   Clear the search to see all folders.
2. Select a folder. **Editors** lists the recognized documents and their
   applications. A single folder can hold several documents.
3. Select a document and click **Open Editor** or double-click its row.
   The application opens in a separate window using its normal project
   loading behavior. For example, opening a Suno project can restore missing
   lyrics exports. The browser itself only reads the saved files.

![Harbor Light with five editors and one file issue](../images/project-browser/workspace.png)

The browser recognizes story, image, narration, colorizer, music, audio,
video, production and NLVE projects. A directory catalog named
`image-descriptions.sqlite3` in the project root opens in Image Browser.
A production lists its imported audio projects and saved NLVE cuts. Each
cut opens with the production folder and the original take's lyrics when
available. To create a cut for a published mix, open **Production Project**
and select **Open NLVE Timeline**.

## View project spending

Select a folder and choose **File → Project Budget…**. The dialog reads the
shared record in `metadata/venice-budget.sqlite3` offline. Select **Refresh**
to include new requests from the editors. Hover over a token count for its
input and output breakdown. A dash means Venice supplied no value.

**Combined** adds reported and estimated USD. DIEM stays separate. Requests
without a price are listed as **Unknown**. The record begins with new Venice
requests and travels with the project folder. [Project Budget](../README.md#project-budget)

## Check files before moving a project

- **Outputs** lists recorded exports, generated slideshow scenes and common media in `exports/`,
  `video/output/`, `video/`, `text/` and `output/`. The newest files appear
  first. Check the project folder for exports saved under custom names or
  in other locations.
- **References** shows saved input paths, including timeline assets,
  soundtracks, illustrations and project-local character views. The scan
  checks paths, without decoding or playing the media.
- **Issues** counts unreadable documents and missing, unavailable or
  external paths. Hover over a **Could not read** row for the error.
  Other readable documents in that folder remain available.
- **Local** means the resolved path is inside the project. **External**
  means it is outside the folder and needs to remain accessible after a move.
  **Missing** and **Missing external** indicate absent files. **Unavailable**
  indicates a path the browser could not inspect.

![The missing audio file appears above the local Markdown and cover image](../images/project-browser/references.png)

Use **Open Project Folder** to view the whole project in the system file
manager. **Show in Folder** opens the selected item's parent. **Open File**
uses the system's default application for an available file. To repair a
reference, open its editor, select the correct file, save and refresh the
browser. For example, NLVE offers **Media → Relink selected asset…**.

## Share a folder with another editor

Choose **New Project…** in the destination app and select the existing folder
from the name list. To start a new folder, type its name. The suite keeps
spaces in folder names. For example, `River Walk/` can contain
`River Walk.json` and `River-Walk.venice-slideshow-project.json`.

Some earlier projects used hyphens in folder names. If both `River Walk`
and `River-Walk` exist, select the intended folder by its exact name. The
browser displays them separately. To reopen a project already saved in that
app, use **Open Editor**.
