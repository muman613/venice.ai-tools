# Venice AI Image Browser

Browse the images and descriptions saved by **Image to Text → Directory Catalog**.
The browser reads the catalog locally and works without a Venice API key.

## Browse a production

Choose **Open Catalog…** and select `project.venice-suite.json`, or choose
**Image Browser** under **Image tools** in [Production Project](venice-ai-production-user-manual.md#create-edit-and-describe-images).
The browser lists registered images and their latest descriptions, including
images awaiting a description. Select **Reload Catalog** after saving more
images or descriptions. The browser reads the production locally.

## Open a catalog

1. In [Image to Text](venice-ai-image-to-text-user-manual.md#catalog-a-directory-of-images),
   use **Approve & Apply…** to save the reviewed descriptions. The app writes
   `image-descriptions.sqlite3` in the folder selected for the scan.
2. Launch **Venice AI Image Browser** from the applications menu, or run
   `venice-ai-image-browser` in a terminal. From a source checkout, activate
   the [suite's Python environment](../README.md#run-from-a-source-checkout)
   and run `python venice-ai-image-browser.py`.
3. Choose **Open Catalog…** or **File → Open Catalog…** and select the
   database. The chooser remembers the folder of the last successful open.
   On first use, it starts in the last folder scanned by Image to Text when
   available. You can also supply the database file or its folder at launch.

   ```bash
   venice-ai-image-browser ~/Pictures/Photos/image-descriptions.sqlite3
   venice-ai-image-browser ~/Pictures/Photos
   ```

The database stores descriptions and relative paths such as `Trips/photo.jpg`.
Keep the subfolders with the database when copying or moving the folder.
Browsing is read-only.

## Find and view images

![Image Browser showing a catalog, a selected image, and its saved description and metadata](../images/image-browser.png)

- Select a path in the list or use **Previous** and **Next** to step
  through the visible results. Use the arrow keys when the list has focus.
- Type in **Filter filenames and descriptions** to search the current relative path,
  original filename, and saved description. Matching ignores case. Clear the
  field to show the full catalog again.
- Read or copy the colorized HTML description below the preview. The browser
  renders the catalog's Markdown with the active dictionary. Choose
  **Dictionary → Use Dictionary** to switch dictionaries. Image to Text and
  Image Browser share the selection. Clear **Word frequency table** to hide the counts and
  keep the highlights. The details include the
  original filename, vision model, last update in UTC, and saved SHA-256
  fingerprint. Drag either splitter to resize the panes.
- Choose **Open in Image Viewer** to open the selected file in the system's
  default viewer. If the file is missing or unreadable, the preview shows
  the problem and the saved description stays available.
- Choose **Reload** or press **F5** after saving more descriptions in Image to
  Text or restoring an image. Reload keeps your filter and selected filename
  when that filename is still visible.

Use **Dictionary** to create, import, edit or delete entries in your local
library. [Text Colorizer](venice-ai-colorizer-user-manual.md) uses this library
for batch reports. See [Manage dictionaries](venice-ai-image-to-text-user-manual.md#manage-dictionaries)
for the file format and storage location.

Use **View → Toggle Full Screen** or press **F11** to enter or leave full-screen mode.
Use **File → Theme** to switch between **Light** and **Dark**. The browser
remembers your choice. Select **File → Quit** to exit.
