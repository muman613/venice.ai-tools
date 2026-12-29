"""Exercise offline project discovery and editor handoffs with local fixtures."""

from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from modules.illustrated_story_project import IllustratedStoryProject
from modules.project_browser import scan_projects
from modules.project_browser_gui import ProjectBrowserWindow
from modules.slideshow_project import SlideshowProject
from modules.suno_music_project import MusicProject
from modules.video_editor import Asset, VideoEditorProject


class ProjectBrowserTests(unittest.TestCase):
    """Check mixed folders, broken files and selection in the desktop browser."""

    def setUp(self):
        """Use a separate temporary Projects directory for each scan."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.parent = Path(directory.name) / "Projects"
        self.parent.mkdir()

    def test_discovery_is_read_only_after_relocation(self):
        """Find legacy documents and report missing and external files without restoring folders."""
        story = IllustratedStoryProject.create(self.parent, "River Walk")
        slide = SlideshowProject.create(self.parent, story.name)
        music = MusicProject.create(self.parent, story.name)
        music.data["draft"].update(mode="custom", lyrics="A saved draft")
        music.save()
        external = self.parent.parent / "cover.png"
        external.touch()
        slide.settings.update(audio_path="audio/missing.wav", title_enabled=True, title_image_path=str(external))
        slide.save()
        timeline = VideoEditorProject()
        timeline.add_asset(Asset(str(external), "still"))
        timeline.save(story.root / "Cut.nlve.json")
        (story.root / "broken.json").write_text("{")
        (story.root / "notes.json").write_text('{"note":"not a project"}')
        shutil.rmtree(slide.paths.temporary)
        shutil.rmtree(music.paths.metadata)
        moved = story.root.rename(self.parent / "Moved")
        before = {path: path.read_bytes() for path in moved.rglob("*") if path.is_file()}
        directories = {path for path in moved.rglob("*") if path.is_dir()}
        folder, = scan_projects(self.parent)
        self.assertEqual(folder.root, moved)
        self.assertEqual({item.command for item in folder.documents},
                         {"venice-ai-illustrated-story", "venice-ai-slideshow-project",
                          "suno-ai-music-project", "venice-ai-nlve"})
        self.assertEqual(folder.inputs[external].status, "External")
        self.assertEqual(folder.inputs[moved / "audio/missing.wav"].status, "Missing")
        self.assertEqual(list(folder.errors), [moved / "broken.json"])
        self.assertEqual({path: path.read_bytes() for path in moved.rglob("*") if path.is_file()}, before)
        self.assertEqual({path for path in moved.rglob("*") if path.is_dir()}, directories)
        self.assertEqual(scan_projects(self.parent / "Absent"), [])
        self.assertFalse((self.parent / "Absent").exists())

    def test_browser_filter_and_launch(self):
        """Open the exact selected document, including spaces in its path."""
        app = QApplication.instance() or QApplication([])
        story = IllustratedStoryProject.create(self.parent, "River Walk")
        MusicProject.create(self.parent, "Second")
        export = story.root / "text/Story.pdf"
        export.touch()
        with patch("modules.project_browser_gui.project_directory", return_value=self.parent):
            window = ProjectBrowserWindow()
            self.addCleanup(window.close)
            window.show()
            self.assertTrue(window.worker.wait(5000))
            app.processEvents()
            window.search.setText("illustrated")
            self.assertEqual(window.folders.topLevelItemCount(), 1)
            self.assertEqual(window.outputs.topLevelItemCount(), 1)
            with patch("modules.project_browser_gui.launch_app") as launch:
                window.open_button.click()
                launch.assert_called_once_with("venice-ai-illustrated-story", "--project", story.file)
            window.search.setText("unknown")
            self.assertFalse(window.open_button.isEnabled())
            self.assertFalse(window.folder_button.isEnabled())
            window.search.clear()
            self.assertEqual(window.folders.topLevelItemCount(), 2)
