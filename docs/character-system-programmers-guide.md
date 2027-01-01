# Character system programmer’s guide

The Character Editor, Reference to Image, Video Generator, Video Project Builder and Music Slideshow share the
character library code in [modules/video_project.py](../modules/video_project.py).
A character can be a reusable identity for the current user or a cast member
owned by one project. Both libraries can contain a character named Mara.

| Decision | Global Mara | Project Mara |
| --- | --- | --- |
| Where to save | `CHARACTERS_PATH` | `paths.character_library` |
| Runtime `Character.scope` | `"global"` | `"project"` |
| Display label | Mara | Mara (Project) |
| Character selection key | `"Mara"` | `"project:Mara"` |

**The library path controls storage.** The `scope` field controls the display
label and selection key in memory. Set both when creating a project character.
Passing only `scope="project"` to `update_character()` still writes to the
default global library.

## How the editor chooses a library

The [Character Editor](../modules/character_editor_gui.py) starts in
**Global Library** when launched without a project. Passing a project JSON
file at startup or choosing **Open Project…** selects the project library,
shown as `Project: <folder name>`.
The user can switch libraries before choosing **New Character**.

1. `CharacterEditorWindow._new_character()` starts a draft with the selected
   scope. The name is required at save time. The description, generation
   prompt and reference images are optional. **Single image** selects one
   active reference for an object or character.
2. **Save Character** uploads pending views for a MediaMan destination and calls
   `update_character(self.original, self._draft(), self.library_path)`.
   For a new draft, `self.original` is `None`. The `library_path` property
   chooses the destination from the active library.
3. The editor reloads that library and selects the saved name. To refresh
   the cast in Video Generator, open **Characters → Choose…**. The generator also
   reloads the definitions when starting a render. In Video Project Builder,
   choose **Reload** on **Scenes & Characters**.
   In a slideshow, choose **Reload Character Library** on **Slides**.
   Reference to Image reads both libraries when you choose **Add Character…**
   and again when you generate an image.

The [Video Project Builder](../venice-ai-video-project.py) also has a
`CharacterDialog` for creating characters directly. Its **Library** selector
defaults to **Global** and offers **Project** when a project file is open.
Editing an existing character fixes the selector to its current library.

## Finding the project library

Use `character_project_paths(project_file)` from
[modules/character_editor.py](../modules/character_editor.py) when starting
with a project document. It returns a
[`ProjectPaths`](../modules/music_video.py) instance.

- Video Project Builder uses its `output_directory` as the root. Relative paths
  start at the JSON file’s parent. An empty or absent value uses that parent.
- Video Generator (`*.venice-render.json`), slideshow (`venice-slideshow`),
  Suno music (`suno-music`) and Reference to Image (`venice-reference-to-image`)
  projects use the JSON file’s parent. Changing a
  generator’s output directory leaves the library beside its document.

Each library stores a JSON array alongside its own reference images.

| Library | Definitions | Reference images |
| --- | --- | --- |
| Global | `~/.local/share/venice-ai-video/characters.json` | `~/.local/share/venice-ai-video/images/` |
| Project | `<root>/characters/characters.json` | `<root>/characters/images/` |

The first save creates the library file. A missing library loads as an empty
list. Moving a project with its `characters/` directory preserves local
references. For video projects, check that `output_directory` points to the
new root. Global selections still require the corresponding entries in the
destination user’s global library.

## Create and select both versions in Python

Run this example from the repository root in the application’s Python
environment. It uses temporary directories for both libraries and makes
no service requests. In an application, use `CHARACTERS_PATH` for the global
file and `character_project_paths(project_file)` for the project paths.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from modules.music_video import ProjectPaths
from modules.video_project import (
    Character, Scene, build_scene_prompt, load_characters,
    load_project_characters, update_character,
)

with TemporaryDirectory() as directory:
    root = Path(directory)
    global_file = root / "shared" / "characters.json"
    paths = ProjectPaths(root / "expedition")

    shared = update_character(None, Character("Mara", "Yellow coat"), global_file)
    local = update_character(
        None, Character("Mara", "Red expedition coat", scope="project"),
        paths.character_library,
    )

    cast = load_project_characters(
        paths, global_characters=load_characters(global_file),
    )
    scene = Scene(1, 10, "Mara crosses the bridge.", [local.selection_key])
    prompt = build_scene_prompt("", scene, cast, model_id="example")

    assert shared.selection_key == "Mara"
    assert scene.character_names == ["project:Mara"]
    assert "Red expedition coat" in prompt
    assert "Yellow coat" not in prompt
```

In production, `load_project_characters(paths)` reads the default global
library first, then appends the current project’s records with
`scope="project"`. Use the optional `global_characters` argument to supply
an already loaded list or isolate a test.

## What gets saved

Both libraries use the same record format. A project character with a
single front view might look like this in `characters.json`.

```json
[
  {
    "name": "Mara",
    "description": "Red expedition coat",
    "image_path": "images/mara-front.png",
    "generation_prompt": "Watercolor illustration",
    "side_image_path": "",
    "back_image_path": ""
  }
]
```

The optional `"single_image": true` field selects the single-image layout.
In this layout, `image_path` is the only active reference. The editor retains
any side and back paths for a later switch to three views. The library omits
the flag for turnarounds. The JSON omits `scope`. `Character.from_dict()` accepts
older records with just one reference and defaults missing fields to empty
strings. `load_characters(path)` resolves local image paths to absolute paths and
returns records with the default global scope, even for a project file.
Use `load_project_characters()` when building a scene or slide selection.

On save, the library copies available external local images into its `images/`
directory. It reuses identical files with the same name and adds a numeric
suffix for different files with a conflicting name. Loading can also import
legacy external images and rewrite the JSON. Missing image paths are retained
for repair in the editor.

The three image fields also accept MediaMan references such as
`mediaman:https://media.example/v1/resources/0123456789abcdef0123456789abcdef#Mara-front.png`.
The optional `media_destination` stores the chosen PNG base name and folder, for
example `mediaman:https://media.example/cast/heroes#Mara.png`. Library reads
and writes preserve these strings without contacting the server. The editor
uses the MediaMan CLI for selection, downloads and uploads. It keeps confirmed
IDs in the draft if another upload fails. Only a completed save updates the JSON.

## Editing, copying and deleting

Use `update_character(original, updated, path)` for one record at a time.
Keep the original snapshot intact and use `dataclasses.replace()` to make
an edited copy. Pass `None` as `updated` to delete. The function locks the
library, checks the original against the latest record and atomically
replaces the JSON. A stale snapshot raises `RuntimeError`. Reload the
library before retrying. Deleting a record leaves its image files on disk.

Names must be nonempty and unique within a library, ignoring case.
Selection keys match exactly. Reserve the `project:` prefix for local keys.
A global character literally named `project:Mara` would collide with the
local Mara and cause `load_project_characters()` to raise `ValueError`.

**Copy to Other Library** opens a new draft from the selected saved record.
Saving creates an independent entry in the destination library. Existing
scenes and slides continue to use their original keys. To use the copy,
select it in the project.

A rename changes the selection key. The Video Project Builder updates
matching keys in its current scenes when it renames or deletes a character
directly. The standalone editor updates the library alone. After a rename
or deletion there, reload affected projects and repair selections marked
**(missing)**. The video builder checks for missing keys before generation,
and `slide_inputs()` raises `ValueError` for an unresolved key. The lower-level
`build_scene_prompt()` skips unknown keys, so validate selections before
calling it directly.

## How generation uses a character

**Refresh Models** runs `fetch_image_models()` in a background worker.
The editor uses `TextImageModel.uncensored` and `EditModel.uncensored` to
label the two selectors. Preferences and generation requests use the model ID.

**Generate Image** uses the same primary image field with an object-friendly
prompt. `generate_character_views()` returns only `"Front"` when
`character.single_image` is true. **Generate Front** calls `generate_character_views()` with `front_only=True`
and stages only the front image. **Generate Missing Views** reuses the
available views with visible detail. `estimate_character_costs()` prices the
front, the complete turnaround and the missing views from the selected models.
The editor passes the selected `resolution` and `safe_mode` to generation.
**Use front prompt as written** supplies `front_prompt` to override the
composed front instructions for that request.

The editor flags saved views with **no visible detail** using
`character_image_has_detail()`. Generation checks new views before staging
them and checks existing references before requesting an edit. A failed
check raises `ValueError` and leaves the previous draft image available.

The Character Editor uses the name, description and `generation_prompt`
to design reference views. Scene and slide prompts use the selected
character’s name and description. For reference-based requests,
`Character.reference_image(directory=None, *, parent=None)` returns one path per character.

- With no views, it returns `None`. The description can still guide generation.
- With one active view, it returns the original image path. This includes
  single-image records with retained side or back files.
- With multiple views, it builds a JPEG sheet in front, side, back order,
  omitting absent views. The cache under `images/.reference-sheets/` uses
  the view names and image contents, so changing a source produces a new sheet.
- A configured file that is missing raises `FileNotFoundError`.

For remote or mixed views, pass a job-owned temporary directory. The editor
and Video Generator pass a Qt parent for progress dialogs. Background workers
use the same keyring-backed CLI without opening Qt widgets. The downloaded
views and any composite sheet stay in the job directory. `reference_source()`
returns a local path for local views or the character itself for deferred
remote loading. `reference_identity()` combines server and resource IDs with
hashes of any local views. Scene and slide cache keys stay stable across
temporary directories and change when a view is replaced.

Video Generator saves `character_names` in the project and each render with a
selected cast. `VideoWindow.character_inputs()` resolves the keys and returns
continuity text and ordered local paths or deferred characters. The generator appends one image per
character with views after the manually selected references on models that
accept flat image references. The first character tag starts at the manual
reference count plus one. The worker supplies the continuity text to both
the segmentation request and each video prompt.

The video builder adds image tags when the request uses references.
[`slide_inputs()`](../modules/slideshow_project.py) uses available references
in automatic mode, requires one in reference mode and uses only text in
text mode. The standalone [Image Generator](../venice-ai-image.py) uses
the global library for **Add Character…**.

[Reference to Image](../modules/reference_to_image.py) stores ordered
`Reference("character", key)` and `Reference("image", value)` entries.
The image value can be a local path or a MediaMan resource reference.
`ReferenceProject.request_inputs(directory=None)` resolves both libraries and adds numbered
character descriptions to the prompt. Each character must have at least one
view and contributes one image. The first reference is the base image.
`ReferenceProject.generate()` passes a temporary job directory to
`Character.reference_image()` for MediaMan or mixed views. The project
stores the selection keys and direct MediaMan references, never the staging paths.

For the desktop workflow, see the [Character Editor user manual](venice-ai-character-editor-user-manual.md).
For API signatures, see the [Programming User Manual](Programming%20User%20Manual.md).
The [offline character tests](../tests/test_character_editor.py) cover
same-name selection, project relocation, reference sheets and concurrent edits.
