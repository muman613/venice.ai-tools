"""Check the standalone character and reference project workflow with mocked Venice responses."""

import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from modules import mediaman
from modules.character_editor import character_project_paths
from modules.image_edit import EditModel
from modules.reference_to_image import Reference, ReferenceProject
from modules.video_project import Character, load_characters, save_characters


class ReferenceProjectTests(unittest.TestCase):
    """Verify ordered character inputs, local libraries and project persistence."""

    def setUp(self):
        catalog = patch("modules.venice_budget._catalog", return_value={})
        catalog.start()
        self.addCleanup(catalog.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = ReferenceProject.create(self.root, "Harbor")
        self.image = self.root / "boat.png"
        Image.new("RGB", (128, 128), "blue").save(self.image)

    @patch("modules.image_edit.requests.post")
    def test_project_generation(self, post):
        """Keep the base image first and send a single sheet for a multi-view character."""
        project = self.project
        library = character_project_paths(project.file)
        self.assertEqual(library.root, project.root)
        save_characters([Character("Mara", "Red coat", str(self.image), side_image_path=str(self.image))],
                        library.character_library)
        project.references = [Reference("image", str(self.image)), Reference("character", "project:Mara")]
        project.output_dir = self.root / "exports"
        project.prompt = "Mara boards the boat."
        project.model_id = "test-edit"
        project.save()
        reopened = ReferenceProject.load(project.root)
        self.assertEqual(reopened.references, project.references)
        self.assertEqual(reopened.output_dir, project.output_dir)
        self.assertEqual(reopened.prompt, project.prompt)
        self.assertEqual(reopened.model_id, project.model_id)
        self.assertEqual(json.loads(project.file.read_text())["output_dir"], str(project.output_dir))
        post.return_value.content = self.image.read_bytes()
        post.return_value.headers = {}
        model = EditModel("test-edit", "Test", constraints={"maxInputImages": 2})
        with patch("modules.video_project.load_characters",
                   side_effect=lambda path=None: load_characters(path) if path else []):
            output = reopened.generate(model, api_key="test-key")
            other = reopened.generate(model, api_key="test-key")
        self.assertEqual(output.name, "Harbor-001.png")
        self.assertEqual(other.name, "Harbor-002.png")
        self.assertEqual(output.read_bytes(), self.image.read_bytes())
        self.assertTrue(post.call_args.args[0].endswith("/image/multi-edit"))
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["modelId"], "test-edit")
        self.assertEqual(len(payload["images"]), 2)
        self.assertEqual(base64.b64decode(payload["images"][0]), self.image.read_bytes())
        self.assertIn("Mara (reference image 2): Red coat", payload["prompt"])
        self.assertIn("front, side", payload["prompt"])
        self.assertNotIn("test-key", project.file.read_text())

    @patch("modules.image_edit.requests.post")
    def test_invalid_references(self, post):
        """Reject absent characters and requests above the model limit before uploading."""
        self.project.prompt = "A scene"
        with patch("modules.reference_to_image.load_project_characters", return_value=[]):
            self.project.references = [Reference("character", "Missing")]
            with self.assertRaisesRegex(ValueError, "Missing"):
                self.project.generate("test-edit")
            self.project.references = [Reference("image", str(self.image)), Reference("image", str(self.image))]
            with self.assertRaisesRegex(ValueError, "up to 1"):
                self.project.generate(EditModel("test", "Test", constraints={"combineImages": False}))
        post.assert_not_called()

    @patch("modules.image_edit.requests.post")
    def test_mediaman_references(self, post):
        """Use remote and local views together, then remove all temporary downloads."""
        base = "mediaman:https://media.example/v1/resources/"
        background = base + "a" * 32 + "#harbor.png"
        front = base + "b" * 32 + "#front.png"
        character = Character("Mara", "Red coat", front, side_image_path=str(self.image))
        self.project.prompt = "Mara at the harbor."
        self.project.references = [Reference("image", background), Reference("character", "Mara")]
        self.project.save()
        project = ReferenceProject.load(self.project.root)
        self.assertEqual(project.references, self.project.references)
        post.return_value.content = self.image.read_bytes()
        post.return_value.headers = {}
        staged = []

        def download(parent, title, args):
            self.assertIsNone(parent)
            self.assertEqual(args[0], "download")
            path = Path(args[-1])
            path.write_bytes(self.image.read_bytes())
            staged.append(path)

        with (patch("modules.reference_to_image.load_project_characters", return_value=[character]),
              patch.object(mediaman, "_run", side_effect=download)):
            output = project.generate("test-edit", api_key="test-key")
        self.assertTrue(output.is_file())
        self.assertEqual(len(staged), 2)
        self.assertFalse(staged[0].parents[1].exists())
        self.assertFalse(staged[1].exists())
        payload = post.call_args.kwargs["json"]
        self.assertEqual(len(payload["images"]), 2)
        self.assertIn("Mara (reference image 2)", payload["prompt"])
        self.assertEqual(base64.b64decode(payload["images"][0]), self.image.read_bytes())
        self.assertEqual(list(project.output_dir.iterdir()), [output])

    @patch("modules.image_edit.requests.post")
    def test_mediaman_failure(self, post):
        """A failed remote character transfer must leave existing outputs intact and skip Venice."""
        ref = "mediaman:https://media.example/v1/resources/" + "c" * 32 + "#front.png"
        self.project.prompt = "Mara at the harbor."
        self.project.references = [Reference("character", "Mara")]
        previous = self.project.output_dir / "previous.png"
        previous.write_bytes(self.image.read_bytes())
        with (patch("modules.reference_to_image.load_project_characters", return_value=[Character("Mara", "", ref)]),
              patch.object(mediaman, "_run", side_effect=RuntimeError("Offline"))):
            with self.assertRaisesRegex(RuntimeError, "Offline"):
                self.project.generate("test-edit", api_key="test-key")
        post.assert_not_called()
        self.assertEqual(list(self.project.output_dir.iterdir()), [previous])

    def test_relocated_project(self):
        """Keep project-local paths relative and detect a stale save."""
        self.project.references = [Reference("image", str(self.project.output_dir / "base.png"))]
        self.project.save()
        stale = ReferenceProject.load(self.project.root)
        self.project.prompt = "New scene"
        self.project.save()
        with self.assertRaises(OSError):
            stale.save()
        moved = self.project.root.rename(self.root / "Renamed")
        reopened = ReferenceProject.load(moved)
        self.assertEqual(reopened.output_dir, moved / "images")
        self.assertEqual(reopened.references[0].value, str(moved / "images" / "base.png"))
