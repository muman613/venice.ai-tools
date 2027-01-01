"""Offscreen checks for creating and reopening a configured video project."""

import base64
import json
import os
import runpy
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from modules.music_video import TimedWord
from modules.scene_planning import plan_video_prompts, scene_windows
from modules.video_project import Character, Scene
from modules.venice_budget import read_budget
from modules.venice_songwriting import SongwritingModel
from modules.slideshow_project import TextImageModel

try:
    from PySide6.QtCore import QEventLoop, QProcess, QSettings, Qt, QThreadPool, QTimer
    from PySide6.QtGui import QDesktopServices, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox, QPlainTextEdit
except ImportError:
    QApplication = None


class ScenePlanningTests(unittest.TestCase):
    """Verify video planning without a live model or a desktop session."""

    def test_video_scene_context_and_protected_clips(self):
        """Use song-relative windows, preserve rendered clips and carry direction across batches."""
        scenes = [Scene(i, 5) for i in range(1, 36)]
        scenes[0].prompt = "A fixed opening"
        scenes[1].prompt = "Over 45s, cross the bridge."
        scenes[1].character_names = ["Mara"]
        srt = "1\n00:00:00,000 --> 00:00:05,000\nFirst\n\n2\n00:00:05,000 --> 00:00:07,000\nSecond"
        windows = scene_windows(scenes, [Character("Mara", "Blue coat")], srt, 174.5, locked={1})
        self.assertEqual([window["lyrics"] for window in windows[:3]], [["First"], ["Second"], []])
        self.assertEqual(windows[1]["characters"], [{"name": "Mara", "description": "Blue coat"}])
        self.assertEqual(windows[-1]["end_seconds"], 174.5)
        with self.assertRaisesRegex(ValueError, "before the song"):
            scene_windows(scenes, [], srt, 174.5, subtitle_offset=5)
        with self.assertRaisesRegex(ValueError, "cover the soundtrack"):
            scene_windows(scenes, [], srt, 180)

        def reply(numbers):
            return json.dumps({"prompts": [{"scene": number, "prompt": f"Shot {number}"} for number in numbers]})

        with patch("modules.scene_planning.fetch_songwriting_models", return_value=[SongwritingModel("test", "Test")]), \
                patch("modules.scene_planning.request_text_completion") as request:
            request.side_effect = [reply(range(2, 34)), reply([34, 35])]
            prompts = plan_video_prompts(windows, "key", threading.Event(), lambda _: None,
                                         overall_style="Film", continuous=True)
            self.assertEqual(set(prompts), set(range(2, 36)))
            first = json.loads(request.call_args_list[0].args[3])
            self.assertEqual(first["timeline"][0]["direction"], "A fixed opening")
            self.assertNotIn("direction", first["timeline"][1])
            self.assertEqual(first["timeline"][1]["duration_seconds"], 5)
            second = json.loads(request.call_args.args[3])
            self.assertEqual(second["timeline"][0]["direction"], "Shot 33")
            self.assertEqual(second["timeline"][-1]["duration_seconds"], 4.5)
            self.assertIn("preceding final frame", request.call_args.args[2])
            request.side_effect = [reply(range(3, 35)), reply([])]
            with self.assertRaisesRegex(ValueError, "omitted scene 35"):
                plan_video_prompts(windows, "key", threading.Event(), lambda _: None,
                                   overall_style="Film", replace_existing=False)
            first = json.loads(request.call_args_list[2].args[3])
            self.assertEqual(first["timeline"][1]["direction"], scenes[1].prompt)
            self.assertNotIn(2, first["requested_scenes"])
        self.assertEqual(windows[1]["direction"], "Over 45s, cross the bridge.")
        self.assertTrue(all(not scene.prompt for scene in scenes[2:]))


@unittest.skipUnless(QApplication, "requires PySide6")
class ProjectWizardTests(unittest.TestCase):
    """Verify that the wizard creates the same settings the editor and quote use."""

    @classmethod
    def setUpClass(cls):
        """Start a Qt session without requiring a desktop display."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        cls.project = runpy.run_path(str(Path(__file__).resolve().parents[1] / "venice-ai-video-project.py"))

    def test_creates_and_reopens_project_with_model_specific_media(self):
        """Create a vertical image project with a soundtrack, title, and generated opening frame."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lyrics = root / "song.md"
            lyrics.write_text(
                "Song title\n==========\n\n"
                "**Style:** Slow acoustic ballad\n"
                "- **Tempo**: 72 BPM\n\n"
                "### Verse\n\n"
                "**First lyric** line\\\n"
                "Skip this [softly] line\\\n"
                "[Hold [two beats]]\n"
                "_Second lyric line_ \\\\  \n\n"
                "[Chorus]\n"
                "[Skip this link](https://example.org)\\\n"
                "Third lyric line\\\n"
                "**Remember this: we sing it together**\n"
                "**Style:**",
                encoding="utf-8-sig",
            )
            expected_lyrics = "First lyric line\nSecond lyric line\n\nThird lyric line\nRemember this: we sing it together"
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            overrides = {"QSettings": lambda *_: settings, "load_characters": list}
            with patch.dict(window_class.__init__.__globals__, overrides):
                window = window_class()
                reopened = window_class()
            window.api_key = reopened.api_key = ""
            model_class = self.project["video"].VideoModelOption
            text = model_class("text-test", "Text model", durations=("5s", "10s"))
            image = model_class("image-test", "Image model", durations=("2s", "5s", "10s"),
                                resolutions=("720p", "1080p"), aspect_ratios=("9:16", "16:9"))
            models = [(text, "text"), (image, "image")]
            window.models_loaded(models, "Catalog loaded")
            wizard = self.project["NewProjectWizard"](window, str(root), text, window.create_wizard_project)
            wizard.set_models(models)
            wizard.name.setText("Portrait Video")
            wizard.show()
            self.app.processEvents()
            wizard.next()
            self.assertIs(wizard.currentPage(), wizard.style_page)
            wizard.style.setPlainText("A portrait of an empty stage under blue lights.")
            wizard.next()
            wizard.next()
            self.assertFalse(wizard.media.isRowVisible(wizard.source))
            wizard.back()
            wizard.model.setCurrentIndex(1)
            for combo, value in ((wizard.renderer.resolution, "720p"), (wizard.renderer.aspect_ratio, "9:16"),
                                 (wizard.renderer.segment, 5)):
                combo.setCurrentIndex(combo.findData(value))
            wizard.next()
            self.assertTrue(wizard.media.isRowVisible(wizard.source))
            wizard.source.setCurrentIndex(1)
            self.assertTrue(wizard.media.isRowVisible(wizard.opening))
            wizard.source.setCurrentIndex(0)
            self.assertFalse(wizard.media.isRowVisible(wizard.opening))

            project_folder = root / "Portrait Video"
            project_folder.mkdir()
            audio = project_folder / "song.wav"
            audio.touch()
            title = project_folder / "title.png"
            card = QImage(32, 32, QImage.Format_RGB32)
            card.fill(0xFF000000)
            self.assertTrue(card.save(str(title)))
            wizard.soundtrack.edit.setText(str(audio))
            wizard.lyrics.edit.setText(str(lyrics))
            wizard.title_enabled.setChecked(True)
            wizard.title.edit.setText(str(title))
            wizard.title_caption.setPlainText("Portrait Video\nSecond line")
            wizard.strip_audio.setChecked(False)
            with patch("modules.project_wizard.probe_audio_duration", return_value=6.0), patch.object(
                QMessageBox, "question", return_value=QMessageBox.Ok,
            ):
                wizard.button(wizard.WizardButton.FinishButton).click()
            self.assertEqual(wizard.result(), QDialog.Accepted)
            self.assertTrue(wizard.parent_folder.isReadOnly())

            project_file = project_folder / "Portrait-Video.venice-video-project.json"
            saved = json.loads(project_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["audio_path"], "audio/song.wav")
            self.assertEqual(saved["starting_image_path"], "")
            self.assertEqual(saved["overall_style"], wizard.style.toPlainText())
            self.assertEqual(saved["music_video"]["title_image_path"], "images/title.png")
            self.assertEqual(saved["music_video"]["lyrics_text"], expected_lyrics)
            self.assertEqual(window.lyrics_edit.toPlainText(), expected_lyrics)
            self.assertEqual(window.quote_configuration()[1:], ("720p", "9:16"))
            self.assertEqual([scene.duration_seconds for scene in window.scenes], [5, 2])

            def choose_open():
                modal = QApplication.activeModalWidget()
                next(button for button in modal.buttons() if button.text() == "Open Project…").click()

            QTimer.singleShot(0, choose_open)
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(project_file), "")):
                reopened.startup_project()
            reopened.models_loaded(models, "Catalog loaded")
            self.assertEqual(reopened.quote_configuration()[1:], ("720p", "9:16"))
            self.assertEqual(reopened.title_caption_edit.toPlainText(), "Portrait Video\nSecond line")
            self.assertEqual(saved["music_video"]["title_caption"], "Portrait Video\nSecond line")
            self.assertEqual(reopened.lyrics_edit.toPlainText(), expected_lyrics)
            self.assertFalse(reopened.remove_audio_checkbox.isChecked())
            self.assertTrue(reopened.uses_image_model())

            plain_file = root / "plain.txt"
            plain_lyrics = "[Verse]\n*A literal asterisk*\\\nSkip [quietly] this line\nAnother line\n"
            plain_file.write_text(plain_lyrics, encoding="utf-8")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(plain_file), "")):
                reopened.import_lyrics()
            self.assertEqual(reopened.lyrics_edit.toPlainText(), "*A literal asterisk*\\\nAnother line\n")
            self.assertEqual(plain_file.read_text(encoding="utf-8"), plain_lyrics)
            reopened.close()
            window.close()

    def test_startup_opens_supplied_project_file(self):
        """Open a supplied project path directly without the startup or file chooser dialogs."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = self.project["ProjectPaths"](root / "Direct Open").create()
            file = paths.root / "Direct-Open.venice-video-project.json"
            file.write_text(json.dumps({
                "version": 2, "project_name": "Direct Open", "output_directory": str(paths.root),
                "overall_style": "Saved style", "scenes": [{"number": 1, "duration_seconds": 10, "prompt": "A scene"}],
                "music_video": {"title_source": "none"},
            }), encoding="utf-8")
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {
                "QSettings": lambda *_: settings, "load_characters": list,
            }):
                window = window_class()
            window.api_key = ""
            with patch.object(QFileDialog, "getOpenFileName") as chooser, patch.object(
                QMessageBox, "exec", side_effect=AssertionError("Unexpected startup dialog"),
            ):
                window.startup_project(file)
            chooser.assert_not_called()
            self.assertEqual(window.current_project_file, file)
            self.assertEqual(window.project_name_edit.text(), "Direct Open")
            self.assertEqual(window.scenes[0].prompt, "A scene")
            window.close()

    def test_soundtrack_play_button_uses_current_file_and_stops(self):
        """Play the selected WAV or MP3 and reset the button when playback stops."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings, "load_characters": list}):
                window = window_class()
            window.api_key = ""
            button = window.soundtrack_play_button
            player = window.soundtrack_player
            states = self.project["QMediaPlayer"].PlaybackState
            self.assertFalse(button.isEnabled())
            self.assertFalse(button.icon().isNull())
            with patch.object(player, "setSource") as set_source, patch.object(player, "play") as play, patch.object(
                player, "stop",
            ) as stop, patch.object(window.preview_player, "stop") as stop_preview:
                for extension in ("wav", "mp3"):
                    soundtrack = root / f"song.{extension}"
                    soundtrack.touch()
                    window.audio_edit.setText(str(soundtrack))
                    self.assertTrue(button.isEnabled())
                    with patch.object(player, "playbackState", return_value=states.StoppedState):
                        button.click()
                    self.assertEqual(set_source.call_args.args[0].toLocalFile(), str(soundtrack))
                    play.assert_called_once()
                    stop_preview.assert_called_once()
                    player.playbackStateChanged.emit(states.PlayingState)
                    self.assertEqual(button.toolTip(), "Stop soundtrack")
                    stop.reset_mock()
                    with patch.object(player, "playbackState", return_value=states.PlayingState):
                        button.click()
                    stop.assert_called_once()
                    player.playbackStateChanged.emit(states.StoppedState)
                    self.assertEqual(button.toolTip(), "Play soundtrack")
                    play.reset_mock()
                    stop_preview.reset_mock()
                window.audio_edit.clear()
                self.assertFalse(button.isEnabled())
                self.assertTrue(set_source.call_args.args[0].isEmpty())
            window.close()

    def test_player_follows_scene_selection_and_clears_missing_clips(self):
        """Open the selected clip from the queue and change scenes from the Player tab."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.api_key = ""
            data = {"version": 2, "project_name": "Harbor", "scene_plan_id": "new-plan"}
            window._apply_project(root / "Harbor.json", data, [Scene(1, 5), Scene(2, 5)])
            clip = self.project["scene_clip_path"](window.project_paths(), "Harbor", 2,
                                                  window.independent_scene_framing())
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.touch()
            window.tabs.setCurrentWidget(window.scenes_tab)
            window.scene_list.setCurrentRow(1)
            player = window.preview_player
            with patch.object(player, "setSource") as source, patch.object(player, "play") as play:
                window.preview_button.click()
                self.assertIs(window.tabs.currentWidget(), window.player_tab)
                self.assertEqual(window.player_scene.currentIndex(), 1)
                self.assertEqual(source.call_args.args[0].toLocalFile(), str(clip))
                play.assert_called_once()
                window.player_scene.setCurrentIndex(0)
                self.assertEqual(window.scene_list.currentRow(), 0)
                self.assertTrue(source.call_args.args[0].isEmpty())
                self.assertIn("No clip", window.player_status.text())
                self.assertFalse(window.player_play.isEnabled())
                play.assert_called_once()
                window.player_scene.setCurrentIndex(1)
                self.assertEqual(play.call_count, 2)
                window.tabs.setCurrentWidget(window.scenes_tab)
                self.assertTrue(source.call_args.args[0].isEmpty())
                self.assertEqual(window.scene_list.currentRow(), 1)

    def test_reference_previous_frame_control_and_preview(self):
        """Keep the frame separate from numbered elements and save only explicit continuations."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.api_key = ""
            model = self.project["video"].VideoModelOption
            kling = model("kling-o3-pro-reference-to-video", "Kling", durations=("5s",), max_reference_images=4)
            grok = model("grok-reference-to-video", "Grok", durations=("5s",), max_reference_images=7)
            wan = model("wan-3-0-reference-to-video", "Wan 3.0", uncensored=True, durations=("5s",),
                        max_reference_images=2)
            window.models_loaded([(kling, "reference"), (grok, "reference"), (wan, "reference")], "Loaded")
            data = {"version": 2, "project_name": "Harbor", "video_model": kling.model_id,
                    "video_model_kind": "reference"}
            scenes = [Scene(1, 5, "Opening"), Scene(2, 5, "Continue", ["Mara"])]
            window._apply_project(root / "Harbor.json", data, scenes)
            self.assertTrue(window.use_previous_frame.isHidden())
            image = QImage(64, 64, QImage.Format_RGB32)
            image.fill(Qt.red)
            image.save(str(root / "front.png"))
            window.characters = [Character("Mara", image_path=str(root / "front.png"))]
            window.scene_list.setCurrentRow(1)
            self.assertFalse(window.use_previous_frame.isHidden())
            self.assertFalse(window.use_previous_frame.isChecked())
            window.use_previous_frame.click()
            saved = window.project_payload()
            self.assertNotIn("use_previous_frame", saved["scenes"][0])
            self.assertTrue(Scene.from_dict(saved["scenes"][1]).use_previous_frame)
            window.tabs.setCurrentWidget(window.preview_tab)
            self.assertIn("Previous frame + character references", window.input_status.text())
            thumbnails = window.input_preview.thumbnails
            self.assertEqual([thumbnails.item(i).text() for i in range(thumbnails.count())],
                             ["Start frame · Previous scene", "@Element1 · Mara"])
            self.assertTrue(QThreadPool.globalInstance().waitForDone(10000))
            self.app.processEvents()
            window.tabs.setCurrentWidget(window.scenes_tab)
            window.scene_model_combo.setCurrentIndex(window.scene_model_combo.findData(wan.model_id))
            self.assertEqual(window.use_previous_frame.text(), "Use previous frame as reference")
            self.assertTrue(window.use_previous_frame.isChecked())
            window.characters.append(Character("Second", image_path=str(root / "front.png")))
            window.tabs.setCurrentWidget(window.preview_tab)
            self.assertIn("Reference images 2 / 2", window.input_status.text())
            self.assertIn("visual guide", window.input_status.text())
            self.assertFalse(window.preview_add_character.isEnabled())
            self.assertEqual([thumbnails.item(i).text() for i in range(thumbnails.count())],
                             ["@Image1 · Previous frame", "@Image2 · Mara"])
            self.assertTrue(QThreadPool.globalInstance().waitForDone(10000))
            self.app.processEvents()
            window.tabs.setCurrentWidget(window.scenes_tab)
            window.scene_model_combo.setCurrentIndex(window.scene_model_combo.findData(grok.model_id))
            self.assertFalse(scenes[1].use_previous_frame)
            self.assertTrue(window.use_previous_frame.isHidden())
            scenes[1].use_previous_frame = True
            with self.assertRaisesRegex(ValueError, "compatible reference model"):
                window.render_estimate_plan()()

    def test_scene_model_override_persists_and_previews_the_previous_clip(self):
        """Append a continuation without changing the first model, its duration or its cache."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
                reopened = window_class()
            self.addCleanup(window.close)
            self.addCleanup(reopened.close)
            window.api_key = reopened.api_key = ""
            model = self.project["video"].VideoModelOption
            first = model("reference", "Reference", durations=("30s",), resolutions=("1080p",),
                          aspect_ratios=("16:9",))
            second = model("image", "Image", durations=("5s", "10s"), resolutions=("720p",),
                           aspect_ratios=("auto",))
            window.models_loaded([(first, "reference"), (second, "image")], "Loaded")
            data = {"version": 2, "project_name": "Harbor", "video_model": first.model_id,
                    "video_model_kind": "reference", "render_settings": {"resolution": "1080p",
                    "aspect_ratio": "16:9", "max_scene_seconds": 30}}
            project_file = root / "Harbor.json"
            window._apply_project(project_file, data, [Scene(1, 30, "Opening")])
            window.project_paths(create=True)
            clip = window.independent_scene_path(1)
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.touch()
            window.add_default_scene()
            window.scene_model_combo.setCurrentIndex(window.scene_model_combo.findData("image"))
            window.scene_prompt_edit.setPlainText("Continue the camera movement")
            window.duration_combo.setCurrentIndex(window.duration_combo.findData(5))
            self.assertEqual(window.current_model_id(), "reference")
            self.assertEqual(window.scenes[0].duration_seconds, 30)
            self.assertEqual(window.independent_scene_path(1), clip)
            saved = window.project_payload()
            self.assertNotIn("renderer", saved["scenes"][0])
            self.assertEqual(saved["scenes"][1]["renderer"]["model_id"], "image")
            project_file.write_text(json.dumps(saved), encoding="utf-8")
            with patch.dict(window_class.__init__.__globals__, {"probe_video_duration": lambda _: 30}):
                reopened.load_project(project_file)
                self.assertEqual(reopened.ready_scene_paths, {1: clip})
                reopened.models_loaded([(second, "image")], "Loaded")
                reopened.scene_list.setCurrentRow(1)
                self.assertEqual(reopened.scene_model_combo.currentData(), "image")
                self.assertEqual(reopened.duration_combo.currentData(), 5)
                self.assertEqual(reopened.validate_generation()[2], second)
                quotes, images, reusable = reopened.render_estimate_plan()()
                self.assertEqual(quotes, [{"model": "image", "duration": "5s", "resolution": "720p",
                                           "aspect_ratio": "auto"}])
                self.assertEqual(images, [])
                self.assertEqual(reusable, {1: clip})
                with patch.object(reopened.input_preview, "show_scene") as gallery:
                    reopened.tabs.setCurrentWidget(reopened.preview_tab)
                    self.assertTrue(gallery.call_args.kwargs["chained"])
                    self.assertEqual(gallery.call_args.kwargs["previous"], clip)
                    self.assertIn("Image-to-video", reopened.input_status.text())
                    reopened.preview_scene.setCurrentIndex(0)
                    self.assertIn("Saved clip will be reused", reopened.input_status.text())

    def test_player_uses_saved_image_chain_without_model_refresh(self):
        """Match the saved model, opening image and previous clip before previewing a chained scene."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.api_key = ""
            model_id = "saved-image-to-video"
            data = {"version": 2, "project_name": "Harbor", "video_model": model_id,
                    "video_model_kind": "image", "starting_image_path": "opening.png",
                    "render_settings": {"resolution": "720p", "aspect_ratio": "16:9"}}
            scenes = [Scene(1, 5, "Opening"), Scene(2, 5, "Sunset")]
            paths = self.project["ProjectPaths"](root)
            source = "data:image/png;base64,AAA="
            cache = self.project["ImageSceneClips"](paths, "Harbor", source, model_id, "720p", "16:9")
            cache.directory.mkdir(parents=True)
            clip = None
            for scene in scenes:
                prompt = self.project["project_scene_prompt"]("", scene, [], model_id, "image")
                clip = cache.path_for(scene, prompt, clip)
                clip.touch()
            with patch.dict(window_class.__init__.__globals__, {"starting_image_data_url": lambda _: source,
                                                               "probe_video_duration": lambda _: 5}):
                window._apply_project(root / "Harbor.json", data, scenes)
                self.assertIsNone(window.model_combo.currentData())
                window.scene_list.setCurrentRow(1)
                player = window.preview_player
                with patch.object(player, "setSource") as set_source, patch.object(player, "play") as play:
                    window.tabs.setCurrentWidget(window.player_tab)
                    self.assertEqual(set_source.call_args.args[0].toLocalFile(), str(clip))
                    play.assert_called_once()

    def test_input_preview_follows_scene_and_project_changes(self):
        """Keep the active scene's title, reference views and contact sheet together."""
        from modules.image_edit_gui import ImagePreview

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.api_key = ""
            for color in ("red", "green", "blue"):
                image = QImage(32, 48, QImage.Format_RGB32)
                image.fill(Qt.GlobalColor[color])
                self.assertTrue(image.save(str(root / f"{color}.png")))
            character = Character("Mara", image_path=str(root / "red.png"),
                                  side_image_path=str(root / "green.png"), back_image_path=str(root / "blue.png"))
            data = {"version": 2, "project_name": "Harbor", "video_model_kind": "reference"}
            scenes = [Scene(1, 5), Scene(2, 5, character_names=["Mara"])]
            window._apply_project(root / "Harbor.json", data, scenes)
            window.characters = [character]
            window.title_source_combo.setCurrentIndex(window.title_source_combo.findData("image"))
            window.title_image_edit.setText(str(root / "blue.png"))
            window.scene_list.setCurrentRow(1)
            window.tabs.setCurrentWidget(window.preview_tab)
            self.assertEqual(window.preview_scene.currentIndex(), 1)
            self.assertTrue(QThreadPool.globalInstance().waitForDone(10000))
            self.app.processEvents()
            tiles = window.input_preview.findChildren(ImagePreview)
            self.assertEqual(len(tiles), 7)
            self.assertIn("No saved clip", tiles[0].text())
            self.assertEqual(tiles[2].source.size(), image.size())
            self.assertEqual(tiles[3].source.toImage(), QImage(str(character.reference_image())))
            self.assertEqual([tile.source.toImage().pixelColor(0, 0).name() for tile in tiles[4:]],
                             ["#ff0000", "#00ff00", "#0000ff"])
            window.preview_scene.setCurrentIndex(0)
            self.assertEqual(window.scene_list.currentRow(), 0)
            self.assertEqual(len(window.input_preview.findChildren(ImagePreview)), 3)
            window._apply_project(root / "New.json", {"version": 2, "project_name": "New"}, [Scene(1, 5)])
            self.assertFalse(window.input_preview.findChildren(ImagePreview))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is required for frame extraction")
    def test_preview_render_settings_and_character_controls(self):
        """Use the model limit, preview the exact prompt and open the original or derived reference."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.api_key = ""
            video = self.project["video"]
            option = video.model_option({
                "id": "seedance-reference-to-video", "model_spec": {"constraints": {
                    "max_reference_images": 2, "durations": ["5s"], "resolutions": ["720p"],
                    "aspect_ratios": ["16:9"],
                }},
            })
            self.assertEqual(option.max_reference_images, 2)
            window.models_loaded([(option, "reference")], "Loaded")
            scenes = [Scene(1, 5, "Walk on the beach", ["Mara"]), Scene(2, 5, "Sail")]
            window._apply_project(root / "Harbor.json", {"version": 2, "project_name": "Harbor",
                                  "video_model": option.model_id, "video_model_kind": "reference"}, scenes)
            image = QImage(32, 48, QImage.Format_RGB32)
            image.fill(Qt.red)
            image.save(str(root / "front.png"))
            image.fill(Qt.blue)
            image.save(str(root / "side.png"))
            window.characters = [
                Character("Mara", "Red coat", str(root / "front.png"), side_image_path=str(root / "side.png")),
                Character("Mara", "Blue coat", str(root / "side.png"), scope="project"),
                Character("Third", image_path=str(root / "front.png")),
                Character("Narrator", "An unseen voice"),
            ]
            window.tabs.setCurrentWidget(window.preview_tab)
            with patch.object(QInputDialog, "getItem", return_value=("Mara (Project)", True)):
                window.preview_add_character.click()
            self.assertIn("Reference images 2 / 2", window.input_status.text())
            with patch.object(QInputDialog, "getItem", return_value=("Narrator", True)) as choose:
                window.preview_add_character.click()
                self.assertEqual(choose.call_args.args[3], ["Narrator"])
            self.assertFalse(window.preview_add_character.isEnabled())
            self.assertEqual(scenes[0].character_names, ["Mara", "project:Mara", "Narrator"])
            self.assertFalse(scenes[1].character_names)
            self.assertTrue(QThreadPool.globalInstance().waitForDone(10000))
            self.app.processEvents()
            gallery = window.input_preview
            self.assertEqual(gallery.thumbnails.count(), 2)
            self.assertEqual(gallery.thumbnails.item(0).text(), "<Image 1> · Mara")
            self.assertFalse(gallery.thumbnails.item(0).icon().isNull())
            with patch.object(QDesktopServices, "openUrl", return_value=True) as launch:
                gallery.thumbnails.itemDoubleClicked.emit(gallery.thumbnails.item(1))
                self.assertEqual(launch.call_args.args[0].toLocalFile(), str(root / "side.png"))
                gallery.thumbnails.itemDoubleClicked.emit(gallery.thumbnails.item(0))
                sheet = Path(launch.call_args.args[0].toLocalFile())
                self.assertEqual(QImage(str(sheet)), QImage(str(window.characters[0].reference_image())))
            with patch.object(QDialog, "exec"):
                window.preview_settings_button.click()
                dialog = next(item for item in window.findChildren(QDialog)
                              if item.windowTitle() == "Render Settings · Scene 1")
                prompt = dialog.findChild(QPlainTextEdit).toPlainText()
                self.assertIn("Walk on the beach", prompt)
                self.assertIn("Red coat. Match identity and appearance to <Image 1>", prompt)
                self.assertIn("Blue coat. Match identity and appearance to <Image 2>", prompt)
                self.assertIn("An unseen voice", prompt)
            with patch.object(QInputDialog, "getItem", return_value=("Mara", True)):
                window.preview_remove_character.click()
            self.assertEqual(scenes[0].character_names, ["project:Mara", "Narrator"])
            self.assertEqual(window.scene_characters.item(0).checkState(), Qt.Unchecked)
            self.assertTrue(window.preview_add_character.isEnabled())
            self.assertIn("Reference images 1 / 2", window.input_status.text())
            self.assertEqual(gallery.thumbnails.item(0).text(), "<Image 1> · Mara (Project)")
            self.assertEqual(len(window.characters), 4)
            window.preview_scene.setCurrentIndex(1)
            self.assertEqual(gallery.thumbnails.count(), 0)
            self.assertFalse(window.preview_remove_character.isEnabled())
            window.preview_scene.setCurrentIndex(0)
            single = video.VideoModelOption("wan-reference-to-video", "Wan", durations=("5s",),
                                            max_reference_images=1)
            window.models_loaded([(option, "reference"), (single, "reference")], "Loaded")
            window.model_combo.setCurrentIndex(1)
            self.assertIn("Reference images 1 / 1", window.input_status.text())
            self.assertFalse(window.preview_add_character.isEnabled())
            self.assertEqual(gallery.thumbnails.item(0).text(), "@Image1 · Mara (Project)")
            self.assertEqual(window.project_payload()["scenes"][0]["character_names"], ["project:Mara", "Narrator"])
            self.assertTrue(QThreadPool.globalInstance().waitForDone(10000))
            self.app.processEvents()

    def test_input_preview_uses_exact_previous_frame_for_unrendered_scene(self):
        """Compare an opening image and a two-color clip with the next scene's input."""
        from modules.image_edit_gui import ImagePreview

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.api_key = ""
            image = QImage(64, 64, QImage.Format_RGB32)
            image.fill(Qt.green)
            image.save(str(root / "opening.png"))
            model = "saved-image-to-video"
            data = {"version": 2, "project_name": "Harbor", "video_model": model,
                    "video_model_kind": "image", "starting_image_path": "opening.png",
                    "render_settings": {"resolution": "720p", "aspect_ratio": "16:9"}}
            scenes = [Scene(1, 2, "Opening"), Scene(2, 2, "Sunset")]
            window._apply_project(root / "Harbor.json", data, scenes)
            cache = self.project["ImageSceneClips"](
                window.project_paths(), "Harbor", self.project["starting_image_data_url"](root / "opening.png"),
                model, *window.renderer_framing())
            cache.directory.mkdir(parents=True)
            prompt = self.project["project_scene_prompt"]("", scenes[0], [], model, "image")
            clip = cache.path_for(scenes[0], prompt, None)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x64:d=1.8",
                            "-f", "lavfi", "-i", "color=blue:s=64x64:d=0.2", "-filter_complex",
                            "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "mpeg4", str(clip)], check=True)
            window.tabs.setCurrentWidget(window.preview_tab)
            self.assertTrue(QThreadPool.globalInstance().waitForDone(10000))
            self.app.processEvents()
            tiles = window.input_preview.findChildren(ImagePreview)
            self.assertGreater(tiles[0].source.toImage().pixelColor(0, 0).green(), 240)
            self.assertGreater(tiles[1].source.toImage().pixelColor(0, 0).red(), 240)
            final = tiles[2].source.toImage()
            self.assertGreater(final.pixelColor(0, 0).blue(), 240)
            window.preview_scene.setCurrentIndex(1)
            self.assertTrue(QThreadPool.globalInstance().waitForDone(10000))
            self.app.processEvents()
            tiles = window.input_preview.findChildren(ImagePreview)
            self.assertEqual(tiles[0].source.toImage(), final)
            self.assertEqual(window.input_preview.thumbnails.count(), 1)
            self.assertIn("Previous scene", window.input_preview.thumbnails.item(0).text())
            with patch.object(QDesktopServices, "openUrl", return_value=True) as launch:
                window.input_preview.thumbnails.itemDoubleClicked.emit(window.input_preview.thumbnails.item(0))
                self.assertEqual(QImage(launch.call_args.args[0].toLocalFile()), final)
            self.assertIn("No saved clip", tiles[1].text())
            self.assertIn("No saved clip", tiles[2].text())

    def test_generated_title_uses_overall_style_and_its_own_model(self):
        """Save and reopen a generated title with a prompt and independent renderer."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            overrides = {"QSettings": lambda *_: settings, "load_characters": list}
            with patch.dict(window_class.__init__.__globals__, overrides):
                window = window_class()
                reopened = window_class()
            window.api_key = reopened.api_key = ""
            model = self.project["video"].VideoModelOption
            scenes = model("scene-model", "Scene model", durations=("10s",))
            title = model("title-model", "Title model", durations=("4s", "12s"),
                          resolutions=("720p",), aspect_ratios=("16:9",))
            models = [(scenes, "reference"), (title, "text")]
            window.models_loaded(models, "Catalog loaded")
            wizard = self.project["NewProjectWizard"](window, str(root), scenes, window.create_wizard_project)
            wizard.set_models(models)
            wizard.name.setText("Video Title")
            wizard.show()
            self.app.processEvents()
            wizard.next()
            self.assertEqual(wizard.style.placeholderText(), "Enter a short description of video to generate.")
            prompt = "A slow push through a foggy grove at dawn."
            wizard.style.setPlainText(prompt)
            wizard.next()
            self.assertIs(wizard.currentPage(), wizard.renderer_page)
            wizard.next()
            wizard.title_enabled.setChecked(True)
            wizard.title_source.setCurrentIndex(1)
            self.assertFalse(wizard.media.isRowVisible(wizard.title))
            self.assertTrue(wizard.media.isRowVisible(wizard.title_video))
            self.assertEqual(wizard.title_prompt.toPlainText(), prompt)
            self.assertEqual(wizard.title_video.model.count(), 1)
            wizard.title_video.duration.setCurrentIndex(wizard.title_video.duration.findData(12))
            wizard.title_caption.setPlainText(r"Dawn\nA new day")
            wizard.button(wizard.WizardButton.FinishButton).click()
            self.assertEqual(wizard.result(), QDialog.Accepted)

            project_file = window.current_project_file
            saved = json.loads(project_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["overall_style"], prompt)
            self.assertEqual(saved["video_model"], "scene-model")
            self.assertEqual(saved["music_video"]["title_video_model"], "title-model")
            self.assertEqual(saved["music_video"]["title_duration_seconds"], 12)
            self.assertEqual(saved["music_video"]["title_caption"], "Dawn\nA new day")
            self.assertEqual(saved["music_video"]["title_image_path"], "")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(project_file), "")), patch.object(
                reopened, "ensure_api_key", return_value=False,
            ):
                reopened.load_project_dialog()
            self.assertEqual(reopened.title_card_seconds(), 12)
            reopened.models_loaded(models, "Catalog loaded")
            self.assertEqual(reopened.title_video_request(), {
                "model": "title-model", "duration": "12s", "prompt": prompt,
                "resolution": "720p", "aspect_ratio": "16:9",
            })
            reopened.close()
            window.close()

    def test_blank_enabled_title_uses_generated_still_and_its_duration(self):
        """Persist a blank enabled title as a generated still and reuse its cached PNG."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {
                "QSettings": lambda *_: settings, "load_characters": list,
            }):
                window = window_class()
            window.api_key = ""
            model = self.project["video"].VideoModelOption("scene-model", "Scene model", durations=("10s",))
            wizard = self.project["NewProjectWizard"](window, str(root), model, window.create_wizard_project)
            wizard.set_models([(model, "text")])
            wizard.name.setText("Still Title")
            wizard.show()
            self.app.processEvents()
            wizard.next()
            prompt = "Soft afternoon light on a quiet garden."
            wizard.style.setPlainText(prompt)
            wizard.next()
            wizard.next()
            wizard.title_enabled.setChecked(True)
            wizard.title_duration.setValue(6)
            self.assertTrue(wizard.media.isRowVisible(wizard.title_prompt))
            self.assertEqual(wizard.title_prompt.toPlainText(), prompt)
            wizard.button(wizard.WizardButton.FinishButton).click()
            self.assertEqual(wizard.result(), QDialog.Accepted)

            saved = json.loads(window.current_project_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["music_video"]["title_source"], "generate_image")
            self.assertEqual(saved["music_video"]["title_image_path"], "")
            self.assertEqual(window.title_card_seconds(), 6)
            paths = window.project_paths()
            request = window.title_still_request(paths, "Still-Title")
            cache_path, payload = request
            self.assertEqual(payload["prompt"], prompt)
            self.assertEqual(payload["model"], "venice-sd35")

            card = QImage(32, 32, QImage.Format_RGB32)
            card.fill(0xFF000000)
            png = root / "response.png"
            self.assertTrue(card.save(str(png)))
            response = {"images": [base64.b64encode(png.read_bytes()).decode("ascii")]}
            worker = self.project["ProjectGenerationWorker"](
                "unused", window.scenes, [], prompt, paths, "Still-Title", "", True, model, "text", None, None,
                title_duration=6, title_still_request=request,
            )
            with patch.object(worker, "post_json", return_value=response) as post:
                self.assertEqual(worker.title_card_media(), cache_path)
                self.assertEqual(worker.title_card_media(), cache_path)
            post.assert_called_once_with(self.project["IMAGE_GENERATE_URL"], payload)
            self.assertTrue(cache_path.is_file())
            worker.session.close()

            # Older projects saved the still-image choice even when the title was off.
            saved["music_video"]["title_source"] = "image"
            window._apply_project(window.current_project_file, saved, window.scenes)
            self.assertEqual(window.title_card_seconds(), 0)
            self.assertIsNone(window.title_still_request(paths, "Still-Title"))
            window.close()

    def test_model_refresh_discovers_title_image_options(self):
        """Refresh from the Project tab and keep the Tools action in sync with the worker."""
        image_response = Mock()
        image_response.json.return_value = {"data": [{
            "id": "title-model", "type": "image", "model_spec": {"name": "Title model",
                "constraints": {"aspectRatios": ["16:9"]}},
        }]}
        video_response = Mock(ok=True)
        video_response.json.return_value = {"data": [{
            "id": "scene-text-to-video", "model_spec": {"name": "Scene model", "constraints": {
                "model_type": "text-to-video", "durations": ["10s"],
            }},
        }]}
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"VENICE_CREDENTIAL_SOURCE": "environment", "VENICE_API_KEY": "test"}), \
                patch.object(self.project["requests"], "get", side_effect=[image_response, video_response]) as get:
            settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.tabs.setCurrentWidget(window.project_tab)
            self.assertTrue(window.refresh_models_button.isVisibleTo(window.project_tab))
            window.refresh_models_button.click()
            self.assertFalse(window.refresh_models_button.isEnabled())
            self.assertFalse(window.refresh_models_action.isEnabled())
            finished = QEventLoop()
            window.model_thread.finished.connect(finished.quit)
            QTimer.singleShot(3000, finished.quit)
            finished.exec()
            self.assertIsNone(window.model_thread)
            self.assertTrue(window.refresh_models_button.isEnabled())
            self.assertTrue(window.refresh_models_action.isEnabled())
            self.assertEqual([call.kwargs["params"]["type"] for call in get.call_args_list], ["image", "video"])
            self.assertEqual(window.current_model_id(), "scene-text-to-video")
            self.assertEqual(window.title_video.selection()[0], "scene-text-to-video")
            self.assertEqual(window.title_image_model.itemData(0)[0], "title-model")

    def test_reference_generation_requires_images_only_for_pending_scenes(self):
        """Catch missing reference images before billing while allowing cached clips and image chains."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.api_key = ""
            option = self.project["video"].VideoModelOption(
                "happywan-reference-to-video", "HappyWan Reference", durations=("5s",), max_reference_images=1
            )
            image_model = self.project["video"].VideoModelOption("happywan-image-to-video", "HappyWan", durations=("5s",))
            window.models_loaded([(option, "reference"), (image_model, "image")], "Loaded")
            scenes = [Scene(1, 5, "Opening"), Scene(2, 5, "Crossing"), Scene(3, 5, "Closing", ["Mara"])]
            window._apply_project(root / "Test.json", {"version": 2, "project_name": "Test",
                                  "video_model": option.model_id, "video_model_kind": "reference"}, scenes)
            window.characters = [Character("Mara", "Red coat")]
            self.assertTrue(window.project_form.isRowVisible(window.reference_note))
            paths = window.project_paths(create=True)
            self.project["scene_clip_path"](paths, "Test", 1).touch()
            with patch.dict(window_class.__init__.__globals__, {"probe_video_duration": lambda _: 5}), \
                    patch.object(window, "ensure_api_key", return_value=True), \
                    patch.object(QMessageBox, "warning") as warning:
                window.generate_button.click()
                warning.assert_called_once()
                self.assertIn("Scenes 2, 3 need a reference image", warning.call_args.args[2])
                self.assertIn("Image-to-video", warning.call_args.args[2])
                self.assertIsNone(window.thread)
                with self.assertRaisesRegex(ValueError, "Scenes 2, 3 need a reference image"):
                    window.render_estimate_plan()()
            window.model_combo.setCurrentIndex(1)
            self.assertFalse(window.project_form.isRowVisible(window.reference_note))
            self.assertEqual(window.validate_generation()[3], "image")
            self.assertEqual(window.render_estimate_plan()()[1][0][0], "opening image")

    def test_generated_still_uses_selected_image_model_and_cache(self):
        """The wizard, reopened project, generation payload and estimate use the selected still model."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings, "load_characters": list}):
                window = window_class()
                reopened = window_class()
            window.api_key = reopened.api_key = ""
            scene_model = self.project["video"].VideoModelOption(
                "scene-model", "Scene model", durations=("10s",), resolutions=("720p",), aspect_ratios=("16:9",),
            )
            image_models = [
                TextImageModel("venice-sd35", "Venice SD3.5"),
                TextImageModel("title-model", "Title model", {"aspectRatios": ["16:9", "9:16"],
                               "resolutions": ["1K", "2K"], "defaultResolution": "2K"},
                               {"resolutions": {"2K": {"usd": 0.25}}}),
            ]
            video_models = [(scene_model, "text")]
            window.models_loaded(video_models, "Test video models")
            window.image_models_loaded(image_models)
            wizard = self.project["NewProjectWizard"](window, str(root), scene_model, window.create_wizard_project)
            wizard.set_models(video_models)
            wizard.set_image_models(image_models)
            wizard.name.setText("Model Title")
            wizard.show()
            self.app.processEvents()
            wizard.next()
            wizard.style.setPlainText("A painted mountain at dawn.")
            wizard.next()
            wizard.next()
            wizard.title_enabled.setChecked(True)
            self.assertTrue(wizard.media.isRowVisible(wizard.title_image_model))
            wizard.title_image_model.setCurrentIndex(1)
            wizard.button(wizard.WizardButton.FinishButton).click()
            self.assertEqual(wizard.result(), QDialog.Accepted)
            saved = json.loads(window.current_project_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["music_video"]["title_image_model"], "title-model")
            self.assertTrue(window.render_form.isRowVisible(window.title_image_model))
            cache_path, payload = window.title_still_request(window.project_paths(), "Model-Title")
            self.assertEqual(payload["model"], "title-model")
            self.assertEqual(payload["resolution"], "2K")
            self.assertEqual(payload["aspect_ratio"], "16:9")
            self.assertNotIn("width", payload)

            price_session = Mock()
            price_session.get.return_value.json.return_value = {"data": [{
                "id": "title-model", "model_spec": {"pricing": image_models[1].pricing},
            }]}
            cost = self.project["ProjectCostWorker"]("unused", None)
            self.assertEqual(cost.estimate_images(price_session, [("title image", payload)]), (0.25, []))

            card = QImage(32, 32, QImage.Format_RGB32)
            card.fill(0xFF000000)
            png = root / "response.png"
            self.assertTrue(card.save(str(png)))
            asset = self.project["TitleAsset"](cache_path, 5, payload)
            worker = self.project["ProjectTitleWorker"]("unused", asset)
            with patch.object(worker, "post_json", return_value={"images": [base64.b64encode(png.read_bytes()).decode("ascii")]}) as post:
                self.assertEqual(worker.render_title_asset(asset), cache_path)
                self.assertEqual(worker.render_title_asset(asset), cache_path)
            post.assert_called_once_with(self.project["IMAGE_GENERATE_URL"], payload)
            worker.session.close()

            # Restore the saved ID before catalog discovery and hydrate it on refresh.
            reopened.models_loaded(video_models, "Test video models")
            reopened._apply_project(window.current_project_file, saved, window.scenes)
            self.assertEqual(reopened.title_image_model.selection(), ("title-model", None))
            reopened.image_models_loaded(image_models)
            self.assertEqual(reopened.title_still_request(reopened.project_paths(), "Model-Title"), (cache_path, payload))
            reopened.rendered_title_edit.setText(str(cache_path))
            reopened.title_image_model.setCurrentIndex(0)
            self.assertEqual(reopened.rendered_title_edit.text(), "")
            other_path, other_payload = reopened.title_still_request(reopened.project_paths(), "Model-Title")
            self.assertNotEqual(other_path, cache_path)
            self.assertEqual(other_payload["model"], "venice-sd35")
            self.assertEqual(reopened.project_payload()["music_video"]["title_image_model"], "venice-sd35")
            reopened.close()
            window.close()

    def test_prepare_title_on_open_and_from_render(self):
        """Prepare an enabled title on open and preview a new image generated from Render."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            project_file = root / "title.json"
            data = {
                "version": 2, "project_name": "Preview Test", "output_directory": str(root),
                "overall_style": "A watercolor landscape", "scenes": [{"duration_seconds": 5}],
                "music_video": {"title_source": "generate_image", "title_duration_seconds": 5},
            }
            project_file.write_text(json.dumps(data), encoding="utf-8")
            response_path = root / "mock.png"
            card = QImage(16, 16, QImage.Format_RGB32)
            card.fill(0xFF808080)
            self.assertTrue(card.save(str(response_path)))
            response = {"images": [base64.b64encode(response_path.read_bytes()).decode("ascii")]}
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {
                "QSettings": lambda *_: settings, "load_characters": list,
            }):
                window = window_class()
            window.api_key = "unused"
            window.models_loaded([(self.project["video"].VideoModelOption(
                "test-model", "Test", durations=("5s",),
            ), "text")], "Test models")

            finished = QEventLoop()
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(project_file), "")), patch.object(
                self.project["ProjectTitleWorker"], "post_json", return_value=response,
            ) as post, patch.object(window, "refresh_balance"), patch.object(
                self.project["OrganizeProjectDialog"], "exec", return_value=QDialog.Rejected,
            ):
                window.load_project_dialog()
                self.assertIsNotNone(window.title_thread)
                window.title_thread.finished.connect(finished.quit)
                QTimer.singleShot(3000, finished.quit)
                finished.exec()
                self.assertIsNone(window.title_thread)
                title = Path(window.rendered_title_edit.text())
                self.assertEqual(title.parent, root / "images")
                self.assertTrue(title.is_file())
                self.assertFalse(window.still_title_preview.source.isNull())
                saved = json.loads(project_file.read_text(encoding="utf-8"))
                self.assertEqual(saved["music_video"]["title_image_path"], f"images/{title.name}")
                self.assertEqual(saved["music_video"]["title_source"], "generate_image")
                with patch.object(QDesktopServices, "openUrl", return_value=True) as open_url:
                    window.preview_title_button.click()
                self.assertEqual(open_url.call_args.args[0].toLocalFile(), str(title))

                window.load_project_dialog()
                self.assertIsNone(window.title_thread)
                self.assertEqual(window.rendered_title_edit.text(), str(title))
                post.assert_called_once()
                self.assertEqual(post.call_args.args[1]["prompt"], data["overall_style"])

                window.title_source_combo.setCurrentIndex(window.title_source_combo.findData("none"))
                window.title_source_combo.setCurrentIndex(window.title_source_combo.findData("generate_image"))
                window.style_edit.setPlainText("A watercolor harbor")
                window.tabs.setCurrentWidget(window.render_tab)
                self.assertTrue(window.render_form.isRowVisible(window.generate_title_image_button))
                self.assertFalse(window.preview_title_button.isEnabled())
                self.assertTrue(window.still_title_preview.source.isNull())
                self.assertIsNone(window.title_thread)
                window.generate_title_image_button.click()
                self.assertIsNotNone(window.title_thread)
                window.title_thread.finished.connect(finished.quit)
                QTimer.singleShot(3000, finished.quit)
                finished.exec()

                self.assertIsNone(window.title_thread)
                new_title = Path(window.rendered_title_edit.text())
                self.assertNotEqual(new_title, title)
                self.assertTrue(new_title.is_file())
                self.assertFalse(window.still_title_preview.source.isNull())
                self.assertEqual(post.call_count, 2)
                self.assertEqual(post.call_args.args[1]["prompt"], "A watercolor harbor")
                with patch.object(QDesktopServices, "openUrl", return_value=True) as open_url:
                    window.preview_title_button.click()
                self.assertEqual(open_url.call_args.args[0].toLocalFile(), str(new_title))
            window.close()

    def test_render_displays_selected_still_title_image(self):
        """Preview imported still titles and clear the preview for missing files and videos."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {
                "QSettings": lambda *_: settings, "load_characters": list,
            }):
                window = window_class()
            window.api_key = ""
            image = QImage(640, 360, QImage.Format_RGB32)
            image.fill(0xFF4080AF)
            title = root / "title.png"
            self.assertTrue(image.save(str(title)))
            window._apply_project(root / "Title.json", {
                "project_name": "Title", "output_directory": str(root), "music_video": {
                    "title_source": "image", "title_image_path": "title.png",
                },
            }, [self.project["Scene"](1, 5)])
            window.tabs.setCurrentWidget(window.render_tab)
            window.show()
            self.app.processEvents()
            self.assertTrue(window.still_title_panel.isVisible())
            self.assertEqual(window.still_title_preview.source.size(), image.size())
            preview = window.still_title_preview.pixmap()
            self.assertAlmostEqual(preview.width() / preview.height(), 640 / 360, delta=0.02)
            self.assertEqual(window.title_alignment_combo.currentData(), 2)
            if shutil.which("ffmpeg"):
                window.title_caption_edit.setPlainText("First line\nSecond line")
                window.title_alignment_combo.setCurrentIndex(window.title_alignment_combo.findData(8))
                for _ in range(120):
                    if not window.still_title_preview.captioned.isNull():
                        break
                    QTest.qWait(25)
                self.assertFalse(window.still_title_preview.captioned.isNull(), window.title_preview_status.text())
                self.assertEqual(window.project_payload()["music_video"]["title_caption_alignment"], 8)
                saved = window.project_payload()
                window._apply_project(root / "Title.json", saved, window.scenes)
                self.assertEqual(window.title_alignment_combo.currentData(), 8)
                self.assertEqual(window.title_caption_edit.toPlainText(), "First line\nSecond line")
                window.title_alignment_combo.setCurrentIndex(window.title_alignment_combo.findData(5))
                for _ in range(120):
                    if not window.still_title_preview.captioned.isNull():
                        break
                    QTest.qWait(25)
                self.assertFalse(window.still_title_preview.captioned.isNull(), window.title_preview_status.text())
                window.title_caption_edit.clear()
                self.assertTrue(window.still_title_preview.captioned.isNull())

            window.title_image_edit.setText(str(root / "missing.png"))
            self.assertTrue(window.still_title_preview.source.isNull())
            self.assertIn("could not be loaded", window.still_title_preview.text())
            window.title_source_combo.setCurrentIndex(window.title_source_combo.findData("generate"))
            self.assertTrue(window.still_title_panel.isHidden())
            window.title_source_combo.setCurrentIndex(window.title_source_combo.findData("none"))
            self.assertTrue(window.still_title_panel.isHidden())
            window.close()

    def test_tabs_can_be_opened_during_vocal_extraction(self):
        """Keep the tab bar usable until the vocal worker finishes."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            overrides = {"QSettings": lambda *_: settings, "load_characters": list}
            with patch.dict(window_class.__init__.__globals__, overrides):
                window = window_class()
            window.project_name_edit.setText("Vocal Test")
            window.output_dir_edit.setText(str(root / "project"))
            audio = root / "song.wav"
            audio.touch()
            window.audio_edit.setText(str(audio))
            paths = window.project_paths(create=True)
            (paths.images / "title.png").write_bytes(b"existing")
            (paths.audio / "song.wav").write_bytes(b"existing")
            cover = root / "cover.png"
            cover.write_bytes(b"new title")
            window.title_image_edit.setText(str(cover))
            window.title_source_combo.setCurrentIndex(window.title_source_combo.findData("image"))
            window.prepare_project_assets()
            self.assertEqual(Path(window.title_image_edit.text()), paths.images / "title-2.png")
            self.assertEqual(Path(window.audio_edit.text()), paths.audio / "song-2.wav")
            self.assertEqual((paths.images / "title.png").read_bytes(), b"existing")
            self.assertEqual((paths.audio / "song.wav").read_bytes(), b"existing")
            window.audio_edit.setText(str(audio))
            window.title_image_edit.setText(str(cover))
            window.prepare_project_assets()
            self.assertEqual(Path(window.title_image_edit.text()), paths.images / "title-2.png")
            self.assertEqual(Path(window.audio_edit.text()), paths.audio / "song-2.wav")
            pending = paths.temporary / "slideshow" / "vocals.wav"
            pending.parent.mkdir()
            pending.touch()
            window.show()
            self.app.processEvents()

            release_extraction = threading.Event()

            def extract_vocals(_audio, temporary, *_args):
                release_extraction.wait(timeout=2)
                output = temporary / "test-vocals.wav"
                output.touch()
                return output

            worker = self.project["MusicPreparationWorker"]
            finished = QEventLoop()
            with patch.dict(worker.run.__globals__, {"extract_vocals": extract_vocals}):
                window.start_music_preparation("vocals")
                window.music_thread.finished.connect(finished.quit)
                try:
                    self.assertIs(window.tabs.currentWidget(), window.status_tab)
                    self.assertTrue(window.cancel_button.isEnabled())
                    tab_bar = window.tabs.tabBar()
                    for index in range(window.tabs.count()):
                        QTest.mouseClick(tab_bar, Qt.LeftButton, pos=tab_bar.tabRect(index).center())
                        self.assertEqual(window.tabs.currentIndex(), index)
                    self.assertFalse(window.audio_edit.isEnabled())
                finally:
                    release_extraction.set()
                    QTimer.singleShot(3000, finished.quit)
                    finished.exec()

            self.assertIsNone(window.music_thread)
            self.assertTrue(window.audio_edit.isEnabled())
            self.assertTrue(window.vocal_edit.text().endswith("song-2-vocals.wav"))
            self.assertTrue(pending.is_file())
            self.assertEqual(list(paths.temporary.iterdir()), [pending.parent])
            window.close()

    def test_open_vocal_stem_in_audacity(self):
        """Pass the existing stem to Audacity as a single file argument."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            overrides = {"QSettings": lambda *_: settings, "load_characters": list}
            with patch.dict(window_class.__init__.__globals__, overrides):
                window = window_class()
            self.assertFalse(window.open_vocal_button.isEnabled())
            path = root / "song vocals.wav"
            path.touch()
            window.vocal_edit.setText(str(path))
            self.assertTrue(window.open_vocal_button.isEnabled())
            with patch.dict(window.open_vocals_in_audacity.__globals__, {
                "audacity_command": lambda: ["/usr/bin/audacity"],
            }), patch.object(QProcess, "startDetached", return_value=(True, 42)) as launch:
                window.open_vocal_button.click()
            launch.assert_called_once_with("/usr/bin/audacity", [str(path)])

            with patch.dict(window.open_vocals_in_audacity.__globals__, {
                "audacity_command": list,
            }), patch.object(QMessageBox, "information") as notice, patch.object(QProcess, "startDetached") as launch:
                window.open_vocal_button.click()
            notice.assert_called_once()
            launch.assert_not_called()
            window.close()

    def test_plan_scene_prompts_from_edited_subtitles(self):
        """Replan all scenes, honor the title offset and persist the complete result."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings,
                                                               "load_characters": list}):
                window = window_class()
            self.addCleanup(window.close)
            window.api_key = ""
            file = root / "Test.venice-video-project.json"
            data = {"version": 2, "project_name": "Test", "output_directory": ".", "audio_seconds": 14.5,
                    "overall_style": "Night photography", "music_video": {"title_source": "generate_image",
                    "title_duration_seconds": 5, "srt_offset_seconds": 5, "lyrics_text": "A distant call"}}
            scenes = [self.project["Scene"](1, 5, "Over 45s, show a harbor"), self.project["Scene"](2, 5),
                      self.project["Scene"](3, 5, "Old ending")]
            window._apply_project(file, data, scenes)
            cached = self.project["scene_clip_path"](window.project_paths(), "Test", 1)
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.touch()
            window.ready_scene_paths[1] = cached
            window.tabs.setCurrentWidget(window.scenes_tab)
            with patch.object(QMessageBox, "information") as notice:
                window.plan_scene_button.click()
            notice.assert_called_once()
            self.assertIs(window.tabs.currentWidget(), window.music_tab)
            window.srt_edit.setPlainText("1\n00:00:09,000 --> 00:00:12,000\nA distant call")
            response = Mock(headers={"X-Request-Id": "test"})
            reply = {"prompts": [{"scene": 3, "prompt": "The camera rises"}, {"scene": 2, "prompt": "A boat turns"},
                                 {"scene": 1, "prompt": "A boat enters the harbor"}]}
            response.json.return_value = {"choices": [{"message": {"content": json.dumps(reply)}}],
                                          "usage": {"total_tokens": 98}, "cost": {"usd": 0.002}}

            def accept(dialog):
                self.assertEqual(dialog.timing.currentData(), 5)
                dialog.brief.setPlainText("Follow the boat")
                return QDialog.Accepted

            # Keep the request independent of local credentials and expose worker errors in headless CI.
            with patch.object(self.project["ScenePlanningDialog"], "exec", accept), \
                    patch.object(window, "ensure_api_key", return_value=True), \
                    patch("modules.venice_songwriting.get_venice_api_key", return_value="test"), \
                    patch.object(QMessageBox, "critical") as error, \
                    patch.object(QMessageBox, "warning") as warning, \
                    patch("modules.scene_planning.fetch_songwriting_models", return_value=[SongwritingModel("test", "Test")]), \
                    patch("modules.venice_songwriting.requests.post", return_value=response) as post:
                window.plan_scene_button.click()
                finished = QEventLoop()
                window.thread.finished.connect(finished.quit)
                QTimer.singleShot(3000, finished.quit)
                finished.exec()
                self.assertIsNone(window.thread)
                error.assert_not_called()
                warning.assert_not_called()
                post.assert_called_once()
            context = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
            self.assertEqual(context["requested_scenes"], [1, 2, 3])
            self.assertTrue(all("direction" not in w and "fixed_media" not in w for w in context["timeline"]))
            self.assertEqual(context["overall_style"], "Night photography")
            self.assertEqual([w["lyrics"] for w in context["timeline"]], [["A distant call"], ["A distant call"], []])
            self.assertEqual(context["timeline"][-1]["end_seconds"], 14.5)
            self.assertIs(window.tabs.currentWidget(), window.scenes_tab)
            saved = json.loads(file.read_text())
            self.assertEqual(saved["planning_brief"], "Follow the boat")
            self.assertEqual([s["prompt"] for s in saved["scenes"]],
                             ["A boat enters the harbor", "A boat turns", "The camera rises"])
            self.assertTrue(saved["scene_plan_id"])
            self.assertTrue(cached.is_file())
            self.assertFalse(window.ready_scene_paths)
            window._apply_project(file, saved, [Scene.from_dict(s) for s in saved["scenes"]])
            self.assertFalse(window.ready_scene_paths)
            self.assertEqual(window.independent_scene_framing()[-1], saved["scene_plan_id"])
            self.assertEqual([s["duration_seconds"] for s in saved["scenes"]], [5, 5, 5])
            self.assertEqual(read_budget(root)[0].total_tokens, 98)

    def test_generated_srt_is_saved_and_reopens_without_saving_project_edits(self):
        """Save the SRT immediately and persist only its path in the project JSON."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            audio = root / "audio"
            audio.mkdir()
            (audio / "song.wav").touch()
            (audio / "vocals.wav").touch()
            project_file = root / "Subtitles.venice-video-project.json"
            original = {
                "version": 2, "project_name": "Subtitles", "output_directory": str(root),
                "audio_path": "audio/song.wav", "overall_style": "Saved style",
                "scenes": [{"duration_seconds": 5}],
                "music_video": {"lyrics_text": "Hello world", "vocals_path": "audio/vocals.wav"},
            }
            project_file.write_text(json.dumps(original), encoding="utf-8")
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {
                "QSettings": lambda *_: settings, "load_characters": list,
            }):
                window = window_class()
                reopened = window_class()
            window.api_key = reopened.api_key = ""

            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(project_file), "")), patch.object(
                self.project["OrganizeProjectDialog"], "exec", return_value=QDialog.Rejected,
            ):
                window.load_project_dialog()
            window.style_edit.setPlainText("Unsaved style")
            worker = self.project["MusicPreparationWorker"]
            words = [TimedWord(1.25, 1.5, "Hello"), TimedWord(1.5, 2, "world")]
            finished = QEventLoop()
            with patch.dict(worker.run.__globals__, {"transcribe_words": lambda *_: words}):
                window.start_music_preparation("subtitles")
                window.music_thread.finished.connect(finished.quit)
                QTimer.singleShot(3000, finished.quit)
                finished.exec()

            self.assertIsNone(window.music_thread)
            out = root / "metadata/Subtitles.srt"
            subtitles = out.read_text(encoding="utf-8")
            self.assertIn("00:00:01,250 --> 00:00:02,000", subtitles)
            self.assertEqual(window.srt_edit.toPlainText(), subtitles)
            original["music_video"]["srt_path"] = "metadata/Subtitles.srt"
            self.assertEqual(json.loads(project_file.read_text(encoding="utf-8")), original)
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(project_file), "")):
                reopened.load_project_dialog()
            self.assertEqual(reopened.srt_edit.toPlainText(), subtitles)
            reopened.close()
            window.close()

    def test_open_offers_organization_with_editable_destinations(self):
        """Review default choices, skip a file, and organize it later without losing edits."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project_file = root / "Demo.venice-video-project.json"
            soundtrack = root / "song.wav"
            lyrics = root / "lyrics.txt"
            subtitles = root / "Demo.srt"
            notes = root / "notes.md"
            soundtrack.touch()
            lyrics.write_text("Hello", encoding="utf-8")
            subtitles.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
            notes.write_text("Notes", encoding="utf-8")
            project_file.write_text(json.dumps({
                "version": 2, "project_name": "Demo", "output_directory": str(root), "scenes": [{}],
                "audio_path": "song.wav", "music_video": {"lyrics_text": "Hello", "lyrics_path": "lyrics.txt",
                                                          "srt_path": "Demo.srt"},
            }), encoding="utf-8")
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {"QSettings": lambda *_: settings, "load_characters": list}):
                window = window_class()
            window.api_key = ""

            def review(dialog):
                self.assertEqual(dialog.destinations[soundtrack].currentText(), "audio/")
                self.assertEqual(dialog.destinations[lyrics].currentText(), "metadata/")
                self.assertEqual(dialog.destinations[subtitles].currentText(), "metadata/")
                dialog.destinations[soundtrack].setCurrentIndex(dialog.destinations[soundtrack].findText("metadata/"))
                dialog.destinations[subtitles].setCurrentIndex(0)
                dialog.destinations[notes].setCurrentIndex(0)
                return QDialog.Accepted

            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(project_file), "")), patch.object(
                self.project["OrganizeProjectDialog"], "exec", return_value=QDialog.Rejected,
            ):
                window.load_project_dialog()
            self.assertTrue(soundtrack.exists())
            self.assertEqual(window.audio_edit.text(), str(soundtrack))
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(project_file), "")), patch.object(
                self.project["OrganizeProjectDialog"], "exec", review,
            ):
                window.load_project_dialog()
            self.assertEqual(window.audio_edit.text(), str(root / "metadata/song.wav"))
            self.assertEqual(window.lyrics_path, str(root / "metadata/lyrics.txt"))

            def review_remaining(dialog):
                self.assertEqual(dialog.destinations[subtitles].currentText(), "metadata/")
                dialog.destinations[notes].setCurrentIndex(0)
                dialog.destinations[root / "metadata/song.wav"].setCurrentIndex(0)
                return QDialog.Accepted

            window.style_edit.setPlainText("Unsaved style")
            with patch.object(self.project["OrganizeProjectDialog"], "exec", review_remaining):
                window.organize_action.trigger()
            self.assertEqual(window.style_edit.toPlainText(), "Unsaved style")
            self.assertEqual(window.audio_edit.text(), str(root / "metadata/song.wav"))
            self.assertEqual(window.srt_path_edit.text(), str(root / "metadata/Demo.srt"))
            self.assertEqual(window.project_payload()["music_video"]["lyrics_path"], "metadata/lyrics.txt")
            self.assertTrue(notes.is_file())
            self.assertFalse(soundtrack.exists())
            self.assertEqual(json.loads(project_file.read_text())["audio_path"], "metadata/song.wav")
            window.save_project_dialog()
            self.assertEqual(json.loads(project_file.read_text())["audio_path"], "metadata/song.wav")
            self.assertTrue((root / "tmp").is_dir())
            window.close()

    def test_status_bar_refreshes_balance_and_quotes_after_scene_changes(self):
        """Quote equal-length clips once, price the title still, and refresh after a duration edit."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            window_class = self.project["ProjectWindow"]
            with patch.dict(window_class.__init__.__globals__, {
                "QSettings": lambda *_: settings, "load_characters": list,
            }):
                window = window_class()
            option = self.project["video"].VideoModelOption("scene-model", "Scene model", durations=("5s", "10s"))
            window.models_loaded([(option, "text")], "Models loaded")
            window._apply_project(root / "Status.json", {
                "project_name": "Status Test", "output_directory": str(root), "video_model": option.model_id,
                "overall_style": "A landscape", "music_video": {"title_source": "generate_image"},
            }, [self.project["Scene"](1, 5), self.project["Scene"](2, 5)])
            window.api_key = "mock-key"
            window.estimate_timer.setInterval(10)
            balance_response = Mock()
            balance_response.json.return_value = {"data": {"balances": {"USD": 12.5, "DIEM": 3, "BUNDLED_CREDITS": 2}}}
            session = Mock()
            session.get.return_value.json.return_value = {"data": [{
                "id": self.project["PROJECT_IMAGE_MODEL"], "model_spec": {"pricing": {"generation": {"USD": 0.05}}},
            }]}

            def quote(_url, *, json, timeout):
                response = Mock(ok=True)
                response.json.return_value = {"quote": int(json["duration"][:-1]) * 0.1}
                return response

            session.post.side_effect = quote

            def wait_for_status(condition):
                loop = QEventLoop()
                timer = QTimer()
                timer.timeout.connect(lambda: loop.quit() if condition() else None)
                timer.start(10)
                QTimer.singleShot(3000, loop.quit)
                loop.exec()
                timer.stop()
                self.assertTrue(condition(), window.estimate_label.toolTip())

            with patch.object(self.project["requests"], "get", return_value=balance_response) as get_balance, patch.object(
                self.project["requests"], "Session", return_value=session,
            ):
                window.refresh_balance()
                window.schedule_estimate_refresh()
                wait_for_status(lambda: window.balance_thread is None and "$1.0500" in window.estimate_label.text())
                self.assertIn("$12.50 USD", window.balance_label.text())
                self.assertIn("3.0000 DIEM", window.balance_label.text())
                self.assertIn("2.0000 bundled credits", window.balance_label.text())
                get_balance.assert_called_once()
                self.assertEqual(session.post.call_count, 1)
                self.assertTrue(window.generate_button.isEnabled())

                window.duration_combo.setCurrentIndex(window.duration_combo.findData(10))
                self.assertIn("updating", window.estimate_label.text())
                wait_for_status(lambda: window.cost_thread is None and "$1.5500" in window.estimate_label.text())
                self.assertEqual([call.kwargs["json"]["duration"] for call in session.post.call_args_list],
                                 ["5s", "10s", "5s"])

                started, release = threading.Event(), threading.Event()

                def delayed_quote(url, **kwargs):
                    started.set()
                    release.wait(timeout=2)
                    return quote(url, **kwargs)

                session.post.side_effect = delayed_quote
                window.duration_combo.setCurrentIndex(window.duration_combo.findData(5))
                try:
                    wait_for_status(started.is_set)
                    self.assertTrue(window.generate_button.isEnabled())
                    window.duration_combo.setCurrentIndex(window.duration_combo.findData(10))
                finally:
                    release.set()
                wait_for_status(lambda: window.cost_thread is None and "$1.5500" in window.estimate_label.text())
                self.assertEqual([call.kwargs["json"]["duration"] for call in session.post.call_args_list],
                                 ["5s", "10s", "5s", "5s", "10s", "5s"])
            window.close()
