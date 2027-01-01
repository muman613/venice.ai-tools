"""Exercise character turnaround generation, scoped storage and the desktop workflow offline."""

import base64
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from modules import mediaman
from modules.character_editor import (
    character_image_has_detail, character_project_paths, estimate_character_costs,
    generate_character_view, generate_character_views,
)
from modules.character_editor_gui import CharacterEditorWindow
from modules.image_edit import EditImage, EditModel
from modules.image_edit_gui import ImagePreview
from modules.music_video import ProjectPaths
from modules.slideshow_project import (
    DEFAULT_REFERENCE_MODEL, DEFAULT_TEXT_MODEL, Slide, SlideshowProject, TextImageModel, image_plan, slide_inputs,
    validate_still_request,
)
from modules.video_project import (Character, Scene, build_scene_prompt, load_characters, load_project_characters,
                                   misplaced_project_assets, save_characters, update_character)


def image_fixture(color):
    """Create a decodable portrait that meets the editor upload limit."""
    buffer = io.BytesIO()
    portrait = Image.new("RGB", (192, 320), "white")
    ImageDraw.Draw(portrait).ellipse((40, 50, 152, 270), fill=color)
    portrait.save(buffer, format="PNG")
    return EditImage.from_bytes(buffer.getvalue())


class CharacterEditorTests(unittest.TestCase):
    """Check reference consistency, compatibility, isolation and persistence."""

    def setUp(self):
        """Use an isolated library and a three-image fixture."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.global_file = self.root / "global" / "characters.json"
        self.images = [image_fixture(color) for color in ("red", "green", "blue")]
        self.text_model = TextImageModel("test-front", "Test Front", {"aspectRatios": ["9:16"]})
        self.edit_model = EditModel("test-edit", "Test Edit", constraints={"aspectRatios": ["9:16"]})

    def _wait_for_request(self, window):
        for _ in range(200):
            QApplication.processEvents()
            if window.worker is None:
                return
            QTest.qWait(10)
        self.fail("Character editor request did not finish")

    def test_single_image_generation_uses_object_prompt(self):
        """Create an object with one request and reuse its reference without pose instructions."""
        chair = Character("Oak chair", "Curved back and brass studs", generation_prompt="Soft studio light",
                          single_image=True)
        with (patch("modules.character_editor.generate_text_image", return_value=self.images[0]) as generate,
              patch("modules.character_editor.edit_image", return_value=self.images[1]) as edit):
            views = generate_character_views(chair, self.text_model, None, "test-key")
            self.assertEqual(views, {"Front": self.images[0]})
            generate.assert_called_once()
            edit.assert_not_called()
            prompt = generate.call_args.args[1]
            self.assertIn("Oak chair", prompt)
            self.assertIn("Curved back", prompt)
            self.assertIn("Soft studio light", prompt)
            self.assertNotIn("standing pose", prompt)
            self.assertNotIn("front view", prompt)
            generate_character_view(chair, "Front", self.images[0], self.edit_model, "test-key")
            self.assertIn("materials", edit.call_args.args[1])
            self.assertNotIn("torso", edit.call_args.args[1])
            with self.assertRaisesRegex(ValueError, "Single image"):
                generate_character_view(chair, "Side", self.images[0], self.edit_model, "test-key")
            edit.assert_called_once()

    @patch.dict(os.environ, {"VENICE_CREDENTIAL_SOURCE": "environment"})
    def test_single_image_editor_saves_and_restores_view_mode(self):
        """Use one preview and one price, preserving inactive angles when the layout changes."""
        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        with (patch("modules.character_editor_gui.get_venice_api_key", return_value="test-key"),
              patch("modules.character_editor_gui.QSettings", return_value=settings)):
            window = CharacterEditorWindow(global_library=self.global_file)
        self.addCleanup(window.close)
        window.show()
        window.new_button.click()
        window.name_edit.setText("Desk")
        window.description_edit.setPlainText("Walnut table with tapered legs")
        window.single_image.click()
        model = TextImageModel("test", "Test", pricing={"generation": {"usd": 0.06}})
        window._models_loaded(([model], [self.edit_model]))
        window.edit_model.setEditText("")
        self.assertEqual(window.cost_label.text(), "Image $0.0600")
        self.assertEqual(window.generate_front_button.text(), "Generate Image")
        self.assertTrue(window.generate_button.isHidden())
        self.assertTrue(window.complete_button.isHidden())
        self.assertTrue(window.view_groups["Side"].isHidden())
        self.assertTrue(window.view_groups["Back"].isHidden())
        with patch("modules.character_editor.generate_text_image", return_value=self.images[0]) as generate:
            window.generate_front_button.click()
            self._wait_for_request(window)
            generate.assert_called_once()
        window.save_button.click()
        window.reload_button.click()
        self.assertTrue(window.single_image.isChecked())
        self.assertFalse(window.previews["Front"].source.isNull())
        desk, = load_characters(self.global_file)
        self.assertTrue(desk.single_image)
        self.assertEqual(desk.reference_image(), Path(desk.image_path))
        window.single_image.click()
        window._stage_image("Side", self.images[1])
        window._stage_image("Back", self.images[2])
        window.single_image.click()
        window.save_button.click()
        desk, = load_characters(self.global_file)
        self.assertEqual(desk.reference_views, [("front", Path(desk.image_path))])
        self.assertEqual(desk.reference_image(), Path(desk.image_path))
        prompt = build_scene_prompt("", Scene(1, 5, "Open drawer", ["Desk"]), [desk], "reference")
        self.assertIn("@Image1", prompt)
        self.assertNotIn("sheet", prompt)
        window.single_image.click()
        self.assertFalse(window.previews["Side"].source.isNull())
        self.assertFalse(window.previews["Back"].source.isNull())
        window.save_button.click()
        self.assertEqual(len(load_characters(self.global_file)[0].reference_views), 3)
        self.assertNotIn("single_image", json.loads(self.global_file.read_text())[0])
        app.processEvents()

    def test_single_image_import_and_mediaman_upload(self):
        """Import without generation and publish only the active image under the chosen filename."""
        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        source = self.images[0].save(self.root / "chair.png")
        side = self.images[1].save(self.root / "side.png")
        save_characters([Character("Chair", side_image_path=str(side), single_image=True)], self.global_file)
        destination = "mediaman:https://media.example/cast/props#Chair.png"
        receipt = "mediaman:https://media.example/v1/resources/" + "a" * 32 + "#Chair.png"
        with (patch("modules.character_editor_gui.get_venice_api_key", return_value=""),
              patch("modules.character_editor_gui.QSettings", return_value=settings),
              patch("modules.character_editor_gui.QFileDialog.getOpenFileName", return_value=(str(source), "")),
              patch.object(mediaman, "pick", return_value=[destination]),
              patch.object(mediaman, "upload", return_value=receipt) as upload):
            window = CharacterEditorWindow(global_library=self.global_file)
            self.addCleanup(window.close)
            window.view_actions["Front"][0].click()
            window.storage_button.click()
            window.save_button.click()
            upload.assert_called_once()
            self.assertEqual(upload.call_args.args[1], destination)
            chair, = load_characters(self.global_file)
            self.assertEqual(chair.reference_views, [("front", receipt)])
            self.assertTrue(Path(chair.side_image_path).is_file())
            app.processEvents()

    def test_three_views_use_one_front_reference(self):
        """Generate the front by text and transform that same source into both other angles."""
        front = self.images[0]
        responses = [Mock(ok=True, headers={"content-type": "image/png"}, content=image.data) for image in self.images]
        with patch("modules.slideshow_project.requests.post", side_effect=responses) as post:
            views = generate_character_views(Character("Mara", "Red coat", generation_prompt="Illustration"),
                                             self.text_model, self.edit_model, "test-key")
        self.assertEqual(views, dict(zip(("Front", "Side", "Back"), self.images)))
        calls = post.call_args_list
        self.assertTrue(calls[0].args[0].endswith("/image/generate"))
        self.assertIn("front view", calls[0].kwargs["json"]["prompt"])
        for call, angle in zip(calls[1:], ("side profile", "rear view")):
            self.assertTrue(call.args[0].endswith("/image/edit"))
            self.assertEqual(base64.b64decode(call.kwargs["json"]["image"]), front.data)
            self.assertIn(angle, call.kwargs["json"]["prompt"])
            self.assertIn("Red coat", call.kwargs["json"]["prompt"])
            self.assertIn("Illustration", call.kwargs["json"]["prompt"])

    def test_individual_views_use_image_to_image(self):
        """Generate every viewing direction from the selected reference, even without identity text."""
        character = Character("", generation_prompt="")
        response = Mock(ok=True, headers={"content-type": "image/png"}, content=self.images[2].data)
        with patch("modules.image_edit.requests.post", return_value=response) as post:
            for view, angle, source in zip(("Front", "Side", "Back"),
                                           ("front view", "side profile", "rear view"), self.images):
                result = generate_character_view(character, view, source, self.edit_model, "test-key")
                self.assertEqual(result, self.images[2])
                call = post.call_args
                self.assertTrue(call.args[0].endswith("/image/edit"))
                payload = call.kwargs["json"]
                self.assertEqual(base64.b64decode(payload["image"]), source.data)
                self.assertEqual(payload["model"], self.edit_model.model_id)
                self.assertEqual(payload["aspect_ratio"], "9:16")
                self.assertIs(payload["safe_mode"], False)
                self.assertIn(angle, payload["prompt"])
                self.assertIn("Match the supplied reference image", payload["prompt"])

    def test_blank_views_stop_generation_before_replacing_a_draft(self):
        """Reject gradients and blank edits before staging them or starting dependent requests."""
        buffer = io.BytesIO()
        Image.linear_gradient("L").resize((768, 1376)).save(buffer, format="PNG")
        gradient = EditImage.from_bytes(buffer.getvalue())
        self.assertFalse(character_image_has_detail(gradient))
        buffer = io.BytesIO()
        Image.new("RGB", (192, 320), "tan").save(buffer, format="PNG")
        self.assertFalse(character_image_has_detail(EditImage.from_bytes(buffer.getvalue())))
        character = Character("Mara", "Red coat")
        completed = {}
        with (patch("modules.character_editor.generate_text_image", return_value=gradient),
              patch("modules.character_editor.edit_image", return_value=gradient) as edit):
            with self.assertRaisesRegex(ValueError, "front view with no visible detail"):
                generate_character_views(character, self.text_model, self.edit_model, "test-key",
                                         on_view=completed.__setitem__)
            with self.assertRaisesRegex(ValueError, "front view has no visible detail"):
                generate_character_views(character, None, self.edit_model, "test-key", existing={"Front": gradient})
            with self.assertRaisesRegex(ValueError, "reference image has no visible detail"):
                generate_character_view(character, "Side", gradient, self.edit_model, "test-key")
            edit.assert_not_called()
            self.assertEqual(completed, {})
            with self.assertRaisesRegex(ValueError, "side view with no visible detail"):
                generate_character_views(character, None, self.edit_model, "test-key",
                                         existing={"Front": self.images[0]}, on_view=completed.__setitem__)
            edit.assert_called_once()
            self.assertEqual(completed, {})

    def test_partial_completion_can_resume(self):
        """Keep the paid front and retry the missing views after an edit failure."""
        character = Character("Mara", "Red coat")
        completed = {}
        with (patch("modules.character_editor.generate_text_image", return_value=self.images[0]),
              patch("modules.character_editor.edit_image", side_effect=RuntimeError("offline"))):
            with self.assertRaisesRegex(RuntimeError, "offline"):
                generate_character_views(character, self.text_model, self.edit_model, "test-key", on_view=completed.__setitem__)
        self.assertEqual(completed, {"Front": self.images[0]})
        with (patch("modules.character_editor.generate_text_image") as generate,
              patch("modules.character_editor.edit_image", side_effect=self.images[1:])):
            result = generate_character_views(character, self.text_model, self.edit_model, "test-key", existing=completed)
            generate.assert_not_called()
        self.assertEqual(list(result.values()), self.images)

    def test_complete_turnaround_from_image_without_text(self):
        """An existing front view can complete the turnaround using only the edit model."""
        with (patch("modules.character_editor.generate_text_image") as generate,
              patch("modules.character_editor.edit_image", side_effect=self.images[1:]) as edit):
            result = generate_character_views(Character(""), None, self.edit_model, "test-key",
                                              existing={"Front": self.images[0]})
        generate.assert_not_called()
        self.assertEqual([call.args[0] for call in edit.call_args_list], [self.images[0], self.images[0]])
        self.assertEqual(list(result.values()), self.images)

    def test_scoped_library_portability_and_prompt_resolution(self):
        """A private character with the same name stays distinct and moves with its project."""
        project = SlideshowProject.create(self.root, "Private Cast")
        self.assertTrue(project.paths.character_images.is_dir())
        paths = [self.images[i].save(self.root / f"view-{i}.png") for i in range(3)]
        shared = save_characters([Character("Mara", "Global", str(paths[0]))], self.global_file)
        save_characters([Character("Mara", "Private", str(paths[1]), "Ink drawing", str(paths[0]), str(paths[2]))],
                        project.paths.character_library)
        combined = load_project_characters(project.paths, shared)
        self.assertEqual([char.selection_key for char in combined], ["Mara", "project:Mara"])
        self.assertEqual(len(load_project_characters(ProjectPaths(self.root / "Different"), shared)), 1)
        prompt = build_scene_prompt("", Scene(1, 5, "Walk", ["project:Mara"]), combined, "seedance")
        self.assertIn("Mara: Private", prompt)
        slide_prompt, refs = slide_inputs(project, Slide(prompt="Walk", character_names=["project:Mara"]), combined)
        self.assertIn("Private", slide_prompt)
        sheet = combined[1].reference_image()
        self.assertEqual(refs, [sheet])
        self.assertIn("front, side, back, left to right", slide_prompt)
        self.assertIn("front, side, back, left to right", prompt)
        self.assertEqual(sheet.parent, project.paths.character_images / ".reference-sheets")
        self.assertEqual(shared[0].reference_image(), Path(shared[0].image_path))
        with Image.open(sheet) as image:
            width, height = image.size
            self.assertEqual(width, 2040)
            for index, expected in enumerate(((0, 128, 0), (255, 0, 0), (0, 0, 255))):
                pixel = image.getpixel((width * (2 * index + 1) // 6, height // 2))
                self.assertTrue(all(abs(a - b) < 5 for a, b in zip(pixel, expected)))
        self.assertEqual(misplaced_project_assets(project.paths, project.file), {})
        records = json.loads(project.paths.character_library.read_text())
        self.assertTrue(all(records[0][field].startswith("images/") for field in ("image_path", "side_image_path", "back_image_path")))
        moved = self.root / "Moved"
        shutil.move(project.paths.root, moved)
        local = load_characters(ProjectPaths(moved).character_library)[0]
        self.assertEqual(local.generation_prompt, "Ink drawing")
        self.assertEqual(EditImage.from_file(local.back_image_path), self.images[2])
        self.assertEqual(character_project_paths(moved / project.file.name).root, moved)

    def test_mediaman_character_references(self):
        """Resolve ordered remote views only for a job and reuse the IDs in a local project."""
        project = SlideshowProject.create(self.root, "Private Cast")
        resources = [f"mediaman:https://media.example/v1/resources/{key * 32}#{key}.png" for key in "abc"]
        character = Character("Mara", image_path=resources[0], side_image_path=resources[1],
                              back_image_path=resources[2])
        save_characters([character], project.paths.character_library)
        saved, = load_project_characters(project.paths, [])
        self.assertEqual(saved, character)
        self.assertEqual(list(project.paths.character_images.iterdir()), [])
        slide = Slide(prompt="Walk", character_names=["project:Mara"], mode="reference")
        with patch.object(mediaman, "_run") as transfer:
            plan = image_plan(project, slide, [saved])
            transfer.assert_not_called()
            self.assertEqual(plan[2], [saved])
            self.assertIn("front, side, back", plan[1])

        def download(parent, title, args):
            """Supply an image for each of the three resource IDs."""
            self.images["abc".index(args[-2][0])].save(args[-1])

        with patch.object(mediaman, "_run", download), tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            sheet = saved.reference_image(directory)
            self.assertTrue(sheet.is_relative_to(directory))
            self.assertEqual(saved.reference_image(directory), sheet)
            with Image.open(sheet) as image:
                self.assertEqual(image.size, (2040, 1024))
                for index, expected in enumerate(((255, 0, 0), (0, 128, 0), (0, 0, 255))):
                    pixel = image.getpixel((340 + index * 680, 512))
                    self.assertTrue(all(abs(a - b) < 5 for a, b in zip(pixel, expected)))
            _, references = validate_still_request(project, plan, [], [], workspace=directory)
            self.assertEqual(len(references), 1)
            self.assertEqual(references[0].data, sheet.read_bytes())
        self.assertFalse(sheet.exists())
        self.assertEqual(list(project.paths.character_images.iterdir()), [])
        revised = replace(saved, back_image_path=resources[0])
        self.assertNotEqual(image_plan(project, slide, [revised])[0], plan[0])

    def test_reference_sheet_refreshes_after_view_edit(self):
        """Reuse the derived image until a source changes, and support incomplete turnarounds."""
        front, side = [self.images[i].save(self.root / f"view-{i}.png") for i in range(2)]
        character = Character("Mara", image_path=str(front), side_image_path=str(side))
        first = character.reference_image()
        self.assertEqual(first, character.reference_image())
        self.images[2].save(side)
        second = character.reference_image()
        self.assertNotEqual(first, second)
        self.assertTrue(second.is_file())
        character.image_path = ""
        self.assertEqual(character.reference_image(), side)
        character.side_image_path = ""
        self.assertIsNone(character.reference_image())

    def test_image_generator_uses_turnaround_sheet(self):
        """Selecting a character in Image Generator uses a single reference sheet."""
        script = Path(__file__).resolve().parents[1] / "venice-ai-image.py"
        spec = importlib.util.spec_from_file_location("reference_sheet_image_app", script)
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        paths = [image.save(self.root / f"image-view-{index}.png") for index, image in enumerate(self.images)]
        character = Character("Mara", "Red coat", str(paths[0]),
                              side_image_path=str(paths[1]), back_image_path=str(paths[2]))
        window = Mock()
        window.reference_list.count.return_value = 1
        window.reference_list.item.return_value.data.return_value = character
        prompt, references = app.ImageGenerationWindow.edit_inputs(window, "Walk")
        self.assertEqual(references, [character.reference_image()])
        self.assertIn("Mara (reference image 1): Red coat", prompt)
        self.assertIn("front, side, back, left to right", prompt)

    def test_single_character_updates_preserve_other_records_and_detect_conflicts(self):
        """Do not lose another editor's additions or overwrite a changed selected character."""
        original = update_character(None, Character("Mara", "Old"), self.global_file)
        update_character(None, Character("Ada"), self.global_file)
        update_character(original, Character("Mara", "New"), self.global_file)
        self.assertEqual([char.name for char in load_characters(self.global_file)], ["Mara", "Ada"])
        with self.assertRaisesRegex(RuntimeError, "changed"):
            update_character(original, Character("Mara", "Stale"), self.global_file)

    def test_full_screen_views_return_to_the_draft_on_escape(self):
        """Show each draft image at full screen and leave the editor and its draft intact."""
        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        with patch("modules.character_editor_gui.QSettings", return_value=settings):
            window = CharacterEditorWindow(global_library=self.global_file)
        window.show()
        window.new_button.click()
        window.name_edit.setText("Mara")
        for view, image in zip(("Front", "Side", "Back"), self.images):
            button = window.view_actions[view][-1]
            self.assertFalse(button.isEnabled())
            window._stage_image(view, image)
            self.assertTrue(button.isEnabled())
        draft = window._draft()
        for view in ("Front", "Side", "Back"):
            window.view_actions[view][-1].click()
            app.processEvents()
            dialog = app.activeModalWidget()
            self.assertTrue(dialog.isFullScreen())
            self.assertEqual(dialog.windowType(), Qt.Window)
            self.assertEqual(dialog.frameGeometry(), dialog.screen().geometry())
            preview = dialog.findChild(ImagePreview)
            self.assertEqual(preview.source.cacheKey(), window.previews[view].source.cacheKey())
            self.assertEqual(preview.pixmap().size(), preview.source.size().scaled(
                preview.size(), Qt.KeepAspectRatio))
            QTest.keyClick(dialog, Qt.Key_Escape)
            app.processEvents()
            self.assertIsNone(app.activeModalWidget())
            self.assertTrue(window.isVisible())
            self.assertEqual(window._draft(), draft)
        window.view_actions["Side"][2].click()
        self.assertFalse(window.view_actions["Side"][-1].isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.assertTrue(window.close())

    def test_cost_estimates_use_selected_tier_and_only_required_models(self):
        """Use the same front resolution as generation and count only missing requests."""
        text = TextImageModel("front", "Front", {"defaultResolution": "2K"},
                              {"resolutions": {"1K": {"usd": 0.06}, "2K": {"usd": 0.11}}})
        edit = EditModel("edit", "Edit", {"inpaint": {"usd": 0.05}})
        front, total, remaining = estimate_character_costs(text, edit, "9:16", {"Side", "Back"})
        self.assertEqual(front, 0.11)
        self.assertAlmostEqual(total, 0.21)
        self.assertEqual(remaining, 0.10)
        self.assertEqual(estimate_character_costs(text, self.edit_model, "9:16", {"Front"}), (0.11, None, 0.11))
        self.assertEqual(estimate_character_costs(self.text_model, edit, "9:16", {"Side"}), (None, None, 0.05))

    @patch.dict(os.environ, {"VENICE_CREDENTIAL_SOURCE": "environment"})
    def test_gui_front_request_uses_explicit_image_settings(self):
        """Send an unmodified prompt and the selected resolution and Safe mode to Venice."""
        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        with (patch("modules.character_editor_gui.get_venice_api_key", return_value="test-key"),
              patch("modules.character_editor_gui.QSettings", return_value=settings)):
            window = CharacterEditorWindow(global_library=self.global_file)
        window.show()
        window.new_button.click()
        model = TextImageModel("qwen-image-3-pro", "Qwen Image 3 Pro", {"defaultResolution": "1K"},
                               {"resolutions": {"1K": 0.05, "2K": 0.09}})
        window._models_loaded(([model], [self.edit_model]))
        window.aspect.setCurrentText("16:9")
        window.resolution.setCurrentText("2K")
        window.verbatim_prompt.setChecked(True)
        window.prompt_edit.setPlainText("A paperclip on a desk")
        self.assertIn("Front $0.0900", window.cost_label.text())
        response = Mock(ok=True, headers={"content-type": "application/json"})
        response.json.return_value = {"images": [base64.b64encode(self.images[0].data).decode()]}
        with patch("modules.slideshow_project.requests.post", return_value=response) as post:
            window.generate_front_button.click()
            self._wait_for_request(window)
            post.assert_called_once()
            payload = post.call_args.kwargs["json"]
            self.assertEqual(payload["prompt"], "A paperclip on a desk")
            self.assertEqual(payload["model"], model.model_id)
            self.assertEqual(payload["resolution"], "2K")
            self.assertEqual(payload["aspect_ratio"], "16:9")
            self.assertEqual(payload["quality"], "high")
            self.assertIs(payload["safe_mode"], False)
            window.safe_mode.setChecked(True)
            window.generate_front_button.click()
            self._wait_for_request(window)
            self.assertIs(post.call_args.kwargs["json"]["safe_mode"], True)
        with patch("modules.character_editor_gui.QMessageBox.question", return_value=QMessageBox.Discard):
            self.assertTrue(window.close())

    @patch.dict(os.environ, {"VENICE_CREDENTIAL_SOURCE": "environment"})
    def test_gui_review_front_before_completing_turnaround(self):
        """Regenerate from a new prompt without edits and use the approved front for missing views."""
        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        front = self.images[0].save(self.root / "front.png")
        side = self.images[1].save(self.root / "side.png")
        blank = self.root / "blank.png"
        Image.new("RGB", (192, 320), "tan").save(blank)
        save_characters([Character("Mara", "Red coat", str(front), "Old prompt", str(side), str(blank))],
                        self.global_file)
        with (patch("modules.character_editor_gui.get_venice_api_key", return_value="test-key"),
              patch("modules.character_editor_gui.QSettings", return_value=settings)):
            window = CharacterEditorWindow(global_library=self.global_file)
        window.show()
        previous = dict(window.paths)
        text = TextImageModel("front", "Front", pricing={"generation": {"usd": 0.06}})
        edit_model = EditModel("edit", "Edit", {"inpaint": {"usd": 0.05}})
        window._models_loaded(([text], [edit_model]))
        window.edit_model.setEditText("")
        self.assertTrue(window.generate_front_button.isEnabled())
        self.assertFalse(window.generate_button.isEnabled())
        self.assertIn("Front $0.0600", window.cost_label.text())
        self.assertIn("All 3 unavailable", window.cost_label.text())
        window.prompt_edit.setPlainText("New prompt")
        with (patch("modules.character_editor.generate_text_image", return_value=self.images[2]) as generate,
              patch("modules.character_editor.edit_image", return_value=self.images[0]) as edit):
            window.generate_front_button.click()
            self.assertFalse(window.generate_front_button.isEnabled())
            self._wait_for_request(window)
            generate.assert_called_once()
            self.assertIn("New prompt", generate.call_args.args[1])
            self.assertNotIn("Old prompt", generate.call_args.args[1])
            edit.assert_not_called()
            self.assertEqual(EditImage.from_file(window.paths["Front"]), self.images[2])
            self.assertEqual(window.paths["Side"], previous["Side"])
            self.assertEqual(window.paths["Back"], previous["Back"])
            self.assertEqual(load_characters(self.global_file)[0].generation_prompt, "Old prompt")
            window.edit_model.setCurrentIndex(0)
            self.assertIn("All 3 $0.1600", window.cost_label.text())
            self.assertIn("Missing $0.0500", window.cost_label.text())
            window.complete_button.click()
            self._wait_for_request(window)
            edit.assert_called_once()
            self.assertEqual(edit.call_args.args[0], self.images[2])
            self.assertIn("rear view", edit.call_args.args[1])
        self.assertFalse(window.complete_button.isEnabled())
        window.save_button.click()
        self.assertTrue(window.close())

    @patch.dict(os.environ, {"VENICE_CREDENTIAL_SOURCE": "environment"})
    def test_gui_generation_save_and_reopen(self):
        """Refresh both catalogs, generate with raw IDs and verify saved views and preferences."""
        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        with (patch("modules.character_editor_gui.get_venice_api_key", return_value="test-key"),
              patch("modules.character_editor_gui.QSettings", return_value=settings)):
            window = CharacterEditorWindow(global_library=self.global_file)
        window.show()
        window.theme_actions["dark"].trigger()
        app.processEvents()
        self.assertEqual(window.palette().color(QPalette.Window).name(), "#202124")
        self.assertEqual(settings.value("appearance/theme"), "dark")
        text_catalog = Mock()
        text_catalog.json.return_value = {"data": [
            {"id": "a-front", "model_spec": {"uncensored": False}},
            {"id": DEFAULT_TEXT_MODEL, "model_spec": {"uncensored": True}},
        ]}
        edit_catalog = Mock(ok=True)
        edit_catalog.json.return_value = {"data": [
            {"id": "a-edit", "model_spec": {}},
            {"id": DEFAULT_REFERENCE_MODEL, "model_spec": {"uncensored": True}},
        ]}
        with patch("modules.slideshow_project.requests.get", side_effect=[text_catalog, edit_catalog] * 2) as get:
            for _ in range(2):
                window.refresh_models_button.click()
                self.assertFalse(window.refresh_models_button.isEnabled())
                self._wait_for_request(window)
                self.assertEqual(window.text_model.currentText(), f"[Uncensored] {DEFAULT_TEXT_MODEL}")
                self.assertEqual(window.edit_model.currentText(), f"[Uncensored] {DEFAULT_REFERENCE_MODEL}")
        self.assertEqual([call.kwargs["params"]["type"] for call in get.call_args_list],
                         ["image", "inpaint", "image", "inpaint"])
        self.assertEqual(window.text_model.itemText(0), "a-front")
        self.assertEqual(window.edit_model.itemText(0), "a-edit")
        window.new_button.click()
        window.name_edit.setText("Demo")
        window.description_edit.setPlainText("A character")
        window.prompt_edit.setPlainText("An illustration")
        with (patch("modules.character_editor.generate_text_image", return_value=self.images[0]) as generate,
              patch("modules.character_editor.edit_image", side_effect=self.images[1:]) as edit):
            window.generate_button.click()
            self._wait_for_request(window)
        self.assertEqual(generate.call_args.args[2].model_id, DEFAULT_TEXT_MODEL)
        self.assertEqual(edit.call_args.kwargs["model"].model_id, DEFAULT_REFERENCE_MODEL)
        self.assertTrue(all(not preview.source.isNull() for preview in window.previews.values()))
        window.save_button.click()
        character, = load_characters(self.global_file)
        self.assertEqual(character.generation_prompt, "An illustration")
        self.assertEqual(EditImage.from_file(character.side_image_path), self.images[1])
        window.safe_mode.setChecked(True)
        with (patch("modules.image_edit_gui.get_venice_api_key", return_value=""),
              patch("modules.image_edit_gui.QSettings", return_value=settings)):
            window.view_actions["Side"][1].click()
            editor = window.view_editor
            app.processEvents()
            self.assertEqual(editor.model_combo.currentText(), f"[Uncensored] {DEFAULT_REFERENCE_MODEL}")
            self.assertEqual(editor.selected_model().model_id, DEFAULT_REFERENCE_MODEL)
            self.assertTrue(editor.safe_mode_check.isChecked())
            editor.safe_mode_check.setChecked(False)
            self.assertFalse(window.safe_mode.isChecked())
            self.assertEqual(editor.palette().color(QPalette.Window).name(), "#202124")
            editor.theme_actions["light"].trigger()
            self.assertTrue(window.theme_actions["light"].isChecked())
            self.assertEqual(settings.value("appearance/theme"), "light")
            editor.theme_actions["dark"].trigger()
            self.assertTrue(window.theme_actions["dark"].isChecked())
            editor.prompt_edit.setPlainText("Change the color")
            with patch("modules.image_edit_gui.edit_image", return_value=self.images[2]) as edit_view:
                editor.apply_button.click()
                self._wait_for_request(editor)
            self.assertIs(edit_view.call_args.kwargs["safe_mode"], False)
            self.assertEqual(editor.session.current.image, self.images[2])
            editor.save_button.click()
            for _ in range(20):
                app.processEvents()
                if window.view_editor is None:
                    break
                QTest.qWait(10)
        self.assertIsNone(window.view_editor)
        window.save_button.click()
        self.assertEqual(EditImage.from_file(load_characters(self.global_file)[0].side_image_path), self.images[2])
        window.theme_actions["light"].trigger()
        app.processEvents()
        self.assertEqual(window.palette().color(QPalette.Window).name(), "#f0f0f0")
        self.assertTrue(window.close())
        self.assertEqual(settings.value(f"models/{DEFAULT_TEXT_MODEL}"), DEFAULT_TEXT_MODEL)
        self.assertEqual(settings.value(f"models/{DEFAULT_REFERENCE_MODEL}"), DEFAULT_REFERENCE_MODEL)

    def test_mediaman_editor_saves_reviewed_views_and_retries(self):
        """Import a front, generate the other angles and retry only the failed upload."""
        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        server = "https://media.example"
        attempts = []
        uploads = {}

        def transfer(parent, title, args):
            """Simulate the picker, a failed back upload, and the collision-adjusted side name."""
            if args[0] == "browser":
                if "input" in args:
                    return {"server": server, "resources": [{"id": "a" * 32, "filename": "front.png"}]}
                return {"server": server, "container": "cast", "folder": "heroes", "filename": "Mara.png"}
            if args[0] == "download":
                image = self.images[0] if args[-2] == "a" * 32 else uploads[args[-2]]
                image.save(args[-1])
                return None
            filename = args[args.index("--filename") + 1]
            attempts.append(filename)
            if len(attempts) == 2:
                raise RuntimeError("Offline")
            identifier = "b" * 32 if "side" in filename else "c" * 32
            uploads[identifier] = EditImage.from_file(args[-1])
            return {"id": identifier, "filename": filename.replace("side.png", "side (2).png")}

        with (patch("modules.character_editor_gui.get_venice_api_key", return_value="test-key"),
              patch("modules.character_editor_gui.QSettings", return_value=settings),
              patch.object(mediaman, "_run", transfer),
              patch.object(QMessageBox, "warning") as warning):
            window = CharacterEditorWindow(global_library=self.global_file)
            window.new_button.click()
            window.name_edit.setText("Mara")
            window.remote_buttons["Front"].click()
            window.storage_button.click()
            with patch("modules.character_editor.edit_image", side_effect=self.images[1:]) as edit:
                window.complete_button.click()
                self._wait_for_request(window)
            self.assertEqual(edit.call_count, 2)
            self.assertEqual(edit.call_args.args[0], self.images[0])
            self.assertEqual(attempts, [])
            self.assertFalse(window._save())
            warning.assert_called_once()
            self.assertFalse(self.global_file.exists())
            self.assertTrue(window._save())
            self.assertEqual(attempts, ["Mara-side.png", "Mara-back.png", "Mara-back.png"])
            self.assertEqual(uploads, {"b" * 32: self.images[1], "c" * 32: self.images[2]})
            saved, = load_characters(self.global_file)
            self.assertEqual(mediaman.parse(saved.side_image_path)[2], "Mara-side (2).png")
            self.assertTrue(all(mediaman.remote(path) for _, path in saved.reference_views))
            self.assertNotIn(window.temporary.name, self.global_file.read_text())
            self.assertEqual(list((self.global_file.parent / "images").iterdir()), [])
            window.close()
            app.processEvents()
            window = CharacterEditorWindow(global_library=self.global_file)
            self.assertTrue(all(not preview.source.isNull() for preview in window.previews.values()))
            self.assertEqual(window._draft(), saved)
            window.close()
            with patch.object(mediaman, "_run", side_effect=RuntimeError("Offline")):
                window = CharacterEditorWindow(global_library=self.global_file)
                self.assertFalse(window.complete_button.isEnabled())
                self.assertEqual(window._draft(), saved)
                window.close()

    def test_gui_generate_individual_reference_views(self):
        """Generate from a file and existing views, preserving other views and failed targets."""
        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        reference_file = self.images[0].save(self.root / "reference.png")
        with (patch("modules.character_editor_gui.get_venice_api_key", return_value="test-key"),
              patch("modules.character_editor_gui.QSettings", return_value=settings)):
            window = CharacterEditorWindow(global_library=self.global_file)
        window.show()
        window.new_button.click()
        window.text_model.setCurrentText("")
        self.assertTrue(window.view_actions["Front"][3].isEnabled())
        self.assertFalse(window.generate_button.isEnabled())

        with (patch("modules.character_editor_gui.QFileDialog.getOpenFileName", return_value=(str(reference_file), "")),
              patch("modules.character_editor.edit_image", return_value=self.images[1]) as edit):
            window.view_actions["Front"][3].click()
            self.assertFalse(window.view_actions["Side"][3].isEnabled())
            self._wait_for_request(window)
            self.assertEqual(edit.call_args.args[0], self.images[0])
            self.assertIn("front view", edit.call_args.args[1])
        self.assertEqual(EditImage.from_file(window.paths["Front"]), self.images[1])
        front_path = window.paths["Front"]
        self.assertTrue(window.complete_button.isEnabled())

        with (patch("modules.character_editor_gui.QInputDialog.getItem", return_value=("Front view", True)),
              patch("modules.character_editor.edit_image", return_value=self.images[2]) as edit):
            window.view_actions["Side"][3].click()
            self._wait_for_request(window)
            self.assertEqual(edit.call_args.args[0], self.images[1])
        self.assertEqual(window.paths["Front"], front_path)
        side_path = window.paths["Side"]

        with (patch("modules.character_editor_gui.QInputDialog.getItem", return_value=("Side view", True)),
              patch("modules.character_editor.edit_image", return_value=self.images[0]) as edit):
            window.view_actions["Back"][3].click()
            self._wait_for_request(window)
            self.assertEqual(edit.call_args.args[0], self.images[2])
        self.assertEqual(window.paths["Front"], front_path)
        self.assertEqual(window.paths["Side"], side_path)
        self.assertEqual(EditImage.from_file(window.paths["Back"]), self.images[0])
        previous = dict(window.paths)

        with (patch("modules.character_editor_gui.QInputDialog.getItem", return_value=("Back view", True)),
              patch("modules.character_editor.edit_image", side_effect=RuntimeError("offline")),
              patch("modules.character_editor_gui.QMessageBox.warning")):
            window.view_actions["Front"][3].click()
            self._wait_for_request(window)
        self.assertEqual(window.paths, previous)

        with (patch("modules.character_editor_gui.QInputDialog.getItem", return_value=("Back view", True)),
              patch("modules.character_editor.edit_image", return_value=self.images[2])):
            window.view_actions["Front"][3].click()
            self._wait_for_request(window)
        self.assertEqual(window.paths["Side"], previous["Side"])
        self.assertEqual(window.paths["Back"], previous["Back"])
        self.assertEqual(EditImage.from_file(window.paths["Front"]), self.images[2])
        window.name_edit.setText("Reference character")
        window.save_button.click()
        saved, = load_characters(self.global_file)
        self.assertEqual(EditImage.from_file(saved.image_path), self.images[2])
        self.assertEqual(EditImage.from_file(saved.side_image_path), self.images[2])
        self.assertEqual(EditImage.from_file(saved.back_image_path), self.images[0])
        self.assertTrue(window.close())


if __name__ == "__main__":
    unittest.main()
