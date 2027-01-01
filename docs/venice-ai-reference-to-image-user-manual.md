# Reference to Image

Use a prompt and one or more character or image references to generate a
PNG. A project keeps the prompt, selected references, model and output
paths together so you can revisit the scene later.

## Create a project

Run `venice-ai-reference-to-image` after [installing the suite](../README.md#installation).
From a source checkout, activate the Python environment and run
`python venice-ai-reference-to-image.py`.

1. Choose **New Project…**, enter a name
   such as *Harbor Light*. The app creates or reuses a folder with that name and
   writes `project.venice-reference-to-image-project.json` inside it.
2. Use **Browse…** beside **Destination** to choose a folder within the project for saved PNGs. The default is the project's `images/` directory.
3. Set up a [Venice API key](venice-ai-keyring-user-manual.md) or enter it
   in the masked field. Model discovery and generation require the key.
   You can prepare and save a project offline.
4. Select **Refresh Models** and choose an image-editing model. Check its
   reference limit above the list. The displayed base price excludes any
   additional input charges.

## Add references

The app copies local images from outside the project into its `images/` folder.

Choose **Add Character…** to select a character. Repeat for other characters.
The list includes the global library and the current project's library.
A **(Project)** suffix distinguishes a local character from a shared one
with the same name.

Use **Character Editor…** to create or revise a character. Save it in the
editor, then select it with **Add Character…**. Each character needs at
least one saved view. The app uses the latest description and sends a
**Single image** directly. Multiple active views form a reference sheet. Each
character occupies one image slot.

Use **Add Image…** for local PNG, JPEG or WebP files. Use **MediaMan…** to
choose images directly from the MediaMan browser. Drag entries to reorder
them. Venice treats the first image as the base for the composition.
To keep a background, put it first and place the characters after it.
Select an entry and choose **Remove** to remove it from the request.

### Use MediaMan character views

Install the [MediaMan picker](../README.md#use-mediaman) and connect to the
server. In **Character Editor…**, use **MediaMan…** to select existing views
or **Save views to MediaMan…** to choose an upload destination. Save the
character before returning to Reference to Image.

Select the character as usual. The app can combine local and MediaMan views
in one reference sheet. It downloads the remote views when you choose
**Generate** and removes the temporary files after the request. If a download
fails, the app reports the error before sending a Venice request. Check the
MediaMan connection and retry.

## Generate and reopen

Enter the scene in **Prompt**. For example, with a keeper and a sailor
selected, try this prompt.

> The lighthouse keeper and a sailor watch a red boat drift into the harbor
> at dusk. A woodcut illustration in deep blue and gold.

Choose **Generate**. The app saves the project, adds the character
descriptions and reference numbers to the request, then saves the returned
image in **Destination**. Each result gets a new filename such as
`Harbor Light-001.png`. Select a result for a preview or choose
**Open Image** to open it in your desktop viewer.

![Reference to Image with two characters, a prompt and a saved PNG preview.](../images/reference-to-image.png)

The screenshot uses the local Harbor Light artwork as a sample response.

Use **Save Project** to keep edits without generating. Resume from
**File → Recent Projects** or select the project directory with **Open Project…**. The JSON stores
character selection keys, local image paths and MediaMan resource references. Keep the project's `characters/`
folder alongside the JSON. Files inside the project use relative paths.
External inputs and destinations need to stay accessible at their saved
locations. API keys stay in the credential system or the current session.
