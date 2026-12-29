"""Offline production regression tests for take selection, publication and relocation."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication

from modules.audio_post_processing import AudioProject
from modules.production_project import ProductionProject, import_editor_media, owned_path, read_suno_takes
from modules.production_project_gui import ProductionWindow
from modules.project_browser import inspect_project
from modules.shared_project import available_resources
from modules.story_project import ChatEntry, StoryProject
from modules.tts_project import TtsProject
from modules.suno_music_project import MusicProject
from modules.video_editor import Clip, VideoEditorProject, render_project
from modules.video_editor_gui import VideoEditorWindow


def make_song(parent):
    """Create a local Suno project with one downloaded take and a distinct current draft."""
    project = MusicProject.create(parent, "Northern Lights")
    audio = project.paths.audio / "take.wav"
    samples = (5000 * np.sin(2 * np.pi * 440 * np.arange(44100) / 44100)).astype("<i2")
    with wave.open(str(audio), "wb") as output:
        output.setparams((1, 2, 44100, len(samples), "NONE", "not compressed"))
        output.writeframes(samples.tobytes())
    project.data["draft"].update(mode="custom", lyrics="An unrelated draft")
    project.data["generations"] = [
        {"number": 1, "request": {"lyrics": "[Verse]\nUnder northern lights"},
         "clips": [{"id": "fixture-clip", "title": "Northern Lights",
                    "outputs": {"wav": {"path": "audio/take.wav"}}},
                   {"id": "not-downloaded", "outputs": {"wav": {"status": "requires_credit"}}}]},
    ]
    project.save()
    return project


class ProductionProjectTests(unittest.TestCase):
    """Verify the production handoff with native formats and no remote requests."""

    def test_shared_story_and_narration_survive_relocation(self):
        """Merge independent app saves, preserve native records and reopen the moved project."""
        with tempfile.TemporaryDirectory() as directory:
            project = ProductionProject.create(directory, "Harbor")
            original = json.loads(project.file.read_text())
            del original["apps"], original["resources"]
            original["future"] = {"keep": True}
            project.file.write_text(json.dumps(original))
            story = StoryProject.load(project.root)
            speech = TtsProject.load(project.file)
            stale_speech = TtsProject.load(project.file)
            stale = StoryProject.load(project.root)
            story.entries.append(ChatEntry("10:00", "Begin", "A boat appeared."))
            story.save(render_html=str)
            source = story.output_dir / "Harbor-1.md"
            speech.add_files([source], model="local", voice="voice", response_format="mp3", review_html=False)
            speech.save(project.file)
            job = speech.jobs[0]
            job.output.parent.mkdir(parents=True)
            job.output.write_bytes(b"fixture")
            job.status = "done"
            speech.save(project.file)
            story.draft = "Continue"
            story.save()
            with self.assertRaises(OSError):
                stale.save()
            with self.assertRaises(OSError):
                stale_speech.save(project.file)
            song = make_song(directory)
            take = project.import_take(read_suno_takes(song.file)[0])
            moved = project.root.rename(Path(directory) / "Moved")
            file = moved / project.file.name
            self.assertEqual(ProductionProject.load(file).takes, (take,))
            self.assertEqual(json.loads(file.read_text())["future"], {"keep": True})
            self.assertEqual(StoryProject.load(moved).draft, "Continue")
            restored, = TtsProject.load(file).jobs
            self.assertEqual(restored.source, moved / "story/output/Harbor-1.md")
            self.assertEqual(restored.output, moved / "tts/audio/Harbor-1.mp3")
            resources = available_resources(file)
            self.assertEqual(resources["tts/audio/Harbor-1.mp3"]["source"], "story/output/Harbor-1.md")
            self.assertEqual(len(resources), 3)
            restored.output.unlink()
            self.assertEqual(len(available_resources(file)), 2)

    def test_relative_manifest_paths_preserve_production_boundaries(self):
        """Open a production through a parent-directory path without following manifest links."""
        from modules.character_editor import character_project_paths
        from modules.image_project import generator_settings
        from modules.image_to_text_project import ImageToTextProject
        from modules.shared_project import VIDEO_GENERATOR
        from modules.video_production import VideoSection

        with tempfile.TemporaryDirectory() as directory:
            project = ProductionProject.create(directory, "Harbor")
            file = project.root / ".." / project.root.name / project.file.name
            self.assertEqual(StoryProject.load_production(file).file, project.file)
            self.assertEqual(ImageToTextProject.load_production(file).file, project.file)
            self.assertEqual(TtsProject.load(file).output_dir, project.root / "tts/audio")
            self.assertEqual(generator_settings(file)[1], project.root / "image-generator/images")
            self.assertEqual(VideoSection(file, VIDEO_GENERATOR).file, project.file)
            link = project.root / "alias.json"
            link.symlink_to(project.file)
            with self.assertRaises(ValueError):
                ProductionProject.load(link)
            with self.assertRaises(ValueError):
                character_project_paths(link)

    def test_production_narration_copies_external_documents(self):
        """Keep imported documents distinct, deduplicate rescans and reopen without the originals."""
        from modules.document_queue import scan_directories

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            production = ProductionProject.create(root, "Harbor")
            queue = TtsProject.load(production.file)
            inputs = root / "sources"
            for folder in ("first", "second"):
                source = inputs / folder / "chapter.md"
                source.parent.mkdir(parents=True)
                source.write_text("Same text", encoding="utf-8")
            settings = dict(model="local", voice="voice", response_format="mp3", review_html=False)
            self.assertEqual(queue.add_directory(inputs, **settings), 2)
            queue.save(production.file)
            data = json.loads(production.file.read_text())["apps"]["text_to_speech"]
            self.assertEqual([item["source"] for item in data["files"]],
                             ["tts/documents/chapter.md", "tts/documents/chapter-2.md"])
            moved = production.root.rename(root / "Moved")
            queue = TtsProject.load(moved / production.file.name)
            self.assertEqual(scan_directories(queue), [])
            self.assertEqual(queue.add_directory(inputs, **settings), 0)
            for job in queue.jobs:
                self.assertFalse(job.source.samefile(job.origin))
                job.origin.unlink()
                self.assertEqual(job.source.read_text(), "Same text")
            inputs.rename(root / "Offline")
            self.assertEqual(scan_directories(queue, skip_missing=True), [])

    def test_image_revisions_and_descriptions_follow_a_moved_production(self):
        """Keep the generated source, edited image, description, and browser links together."""
        from modules.image_catalog import read_production_catalog, scan_directory
        from modules.image_project import load_revision, save_generation, save_revision
        from modules.image_to_text import ImageDescription, load_image
        from modules.image_to_text_project import ImageToTextProject

        with tempfile.TemporaryDirectory() as directory:
            project = ProductionProject.create(directory, "Harbor")
            source = project.root / "image-generator/images/boat.png"
            source.parent.mkdir(parents=True)
            Image.new("RGB", (128, 128), "blue").save(source)
            save_generation(project.file, None, "boat", [source])
            original, session, ids = load_revision(project.file, "image-generator/images/boat.png")
            session.add(session.current.image, "Blue sky", "fixture")
            session.add(session.current.image, "Evening light", "fixture")
            ids = save_revision(project.file, session, original, ids)
            edited = project.root / ids[2]
            describe = ImageToTextProject.load(project.root)
            stale = ImageToTextProject.load(project.root)
            _, report, _ = describe.record_description(
                edited, load_image(edited), ImageDescription("A boat.", False),
                prompt="Describe", model="fixture", max_tokens=100)
            self.assertTrue(edited.is_file())
            self.assertTrue(source.is_file())
            with self.assertRaises(OSError):
                stale.save()
            moved = project.root.rename(Path(directory) / "Moved")
            file = moved / project.file.name
            _, history, restored = load_revision(file, ids[2])
            self.assertEqual(restored, ids)
            self.assertEqual(history.current.prompt, "Evening light")
            self.assertEqual(history.current.parent, 1)
            resources = available_resources(file)
            self.assertEqual(resources["image-to-text/" + report.export_path]["source"], ids[2])
            _, records = read_production_catalog(file)
            self.assertEqual(len(records), 3)
            self.assertEqual(next(row.description for row in records if row.image_path == ids[2]), "A boat.")
            self.assertTrue((moved / "image-to-text" / report.export_path).is_file())
            with self.assertRaises(ValueError):
                scan_directory(moved / "image-generator")
            self.assertEqual(scan_directory(directory), ())

    def test_video_sections_preserve_independent_saves_and_reject_stale_edits(self):
        """Save both video apps from concurrent snapshots and reject an escaping asset path."""
        from modules.shared_project import VIDEO_BUILDER, VIDEO_GENERATOR
        from modules.video_production import VideoSection

        with tempfile.TemporaryDirectory() as directory:
            project = ProductionProject.create(directory, "Harbor")
            builder = VideoSection(project.file, VIDEO_BUILDER)
            stale = VideoSection(project.file, VIDEO_BUILDER)
            generator = VideoSection(project.file, VIDEO_GENERATOR)
            payload = {"version": 2, "output_directory": str(builder.root), "project_name": "Harbor",
                       "scenes": [{"number": 1, "duration_seconds": 5}], "music_video": {}}
            builder.save(payload)
            generator.save({"version": 1, "output_directory": str(generator.root), "renders": []})
            with self.assertRaises(OSError):
                stale.save(payload)
            self.assertEqual(set(json.loads(project.file.read_text())["apps"]), {VIDEO_GENERATOR, VIDEO_BUILDER})
            with self.assertRaises(ValueError):
                builder.save({**payload, "audio_path": "../outside.wav"})
            self.assertEqual(builder.load(), payload)

    def test_shared_output_paths_cannot_escape_the_production(self):
        """Reject links and catalog paths that would open files outside the project."""
        with tempfile.TemporaryDirectory() as directory:
            project = ProductionProject.create(directory, "Harbor")
            (project.root / "story").symlink_to(directory, target_is_directory=True)
            with self.assertRaises(ValueError):
                StoryProject.load(project.root)
            data = json.loads(project.file.read_text())
            data["resources"]["../outside.md"] = {"app": "story_writer", "type": "markdown"}
            project.file.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                available_resources(project.file)

    def test_suno_import_is_read_only_and_uses_generation_lyrics(self):
        """Read matching lyrics from the generation export and fall back to its original request."""
        with tempfile.TemporaryDirectory() as directory:
            song = make_song(directory)
            record = song.data["generations"][0]
            lyric_file = song.file.parent / record["lyrics_path"]
            lyric_file.write_text("Corrected generation lyrics\n", encoding="utf-8")
            before = song.file.read_bytes()
            take, = read_suno_takes(song.file)
            self.assertEqual(take.lyrics, "Corrected generation lyrics")
            self.assertEqual(take.audio.name, "take.wav")
            self.assertEqual(song.file.read_bytes(), before)
            self.assertEqual(lyric_file.read_text(encoding="utf-8"), "Corrected generation lyrics\n")
            lyric_file.unlink()
            take, = read_suno_takes(song.file)
            self.assertEqual(take.lyrics, "Under northern lights")
            self.assertFalse(lyric_file.exists())
            self.assertEqual(song.file.read_bytes(), before)

    def test_publication_keeps_existing_production_records(self):
        """Preserve updates from a second view and clean up an unsuccessful mix."""
        with tempfile.TemporaryDirectory() as directory:
            song = make_song(directory)
            source, = read_suno_takes(song.file)
            project = ProductionProject.create(directory, "Production")
            second_view = ProductionProject.load(project.file)
            first = project.import_take(source)
            second = second_view.import_take(source)
            self.assertEqual(ProductionProject.load(project.file).takes, (first, second))
            with patch("modules.production_project.render_mix", side_effect=RuntimeError("render failed")):
                with self.assertRaisesRegex(RuntimeError, "render failed"):
                    project.publish_mix(first.id)
            self.assertEqual(ProductionProject.load(project.file).mixes, ())
            self.assertEqual(list((project.root / "media/mixes").iterdir()), [])
            with self.assertRaises(ValueError):
                owned_path(project.root, "../Northern-Lights/audio/take.wav")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_production_window_launches_the_mix_with_its_lyrics(self):
        """Pass the chosen WAV timeline and the matching read-only lyrics to NLVE."""
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            song = make_song(directory)
            production = ProductionProject.create(directory, "Production")
            take = production.import_take(read_suno_takes(song.file)[0])
            mix = production.publish_mix(take.id)
            manager = ProductionWindow(production)
            app.processEvents()
            with patch("modules.qt_menus.QProcess.startDetached",
                       return_value=(True, 0)) as start:
                manager.audio_button.click()
                audio_args = start.call_args.args[1]
                manager.editor_button.click()
            self.assertEqual(Path(audio_args[0]).name, "venice-ai-audio-post-processing.py")
            self.assertEqual(audio_args[1:], [str(production.audio_document(take))])
            args = start.call_args.args[1]
            document = production.timeline_document(mix.id)
            lyrics = owned_path(production.root, take.lyrics)
            self.assertEqual(Path(args[0]).name, "venice-ai-nlve.py")
            self.assertEqual(args[1:], [str(document), "--production-root", str(production.root),
                                        "--lyrics", str(lyrics)])
            entries = inspect_project(production.root).documents
            cut, = [entry for entry in entries if entry.command == "venice-ai-nlve"]
            self.assertEqual(list(map(str, cut.arguments)), args[1:])
            editor = VideoEditorWindow(document, production_root=production.root, lyrics_path=lyrics)
            self.assertEqual(editor.project_file, document)
            self.assertEqual(editor.lyrics_path, lyrics)
            self.assertEqual(editor.project.assets[0].path, str(owned_path(production.root, mix.audio)))
            self.assertIn("View Production Lyrics…", [action.text() for action in editor.findChildren(QAction)])
            editor.close()
            manager.close()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_publish_and_render_after_moving_the_whole_production(self):
        """Render a cut with its original mix, lyric cue and copied still after relocation."""
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            inputs = parent / "external sources"
            inputs.mkdir()
            song = make_song(inputs)
            source, = read_suno_takes(song.file)
            production = ProductionProject.create(parent, "Northern Lights Film")
            take = production.import_take(source)
            audio = AudioProject.load(production.audio_document(take))
            first = production.publish_mix(take.id)
            first_file = owned_path(production.root, first.audio)
            original_mix = hashlib.sha256(first_file.read_bytes()).hexdigest()

            document = production.timeline_document(first.id)
            timeline = VideoEditorProject.load(document)
            self.assertEqual(timeline.assets[0].path, str(first_file))
            timeline.width, timeline.height = 320, 180
            cover = inputs / "cover.png"
            Image.new("RGB", (320, 180), "#305079").save(cover)
            still = timeline.add_asset(import_editor_media(production.root, cover))
            still_track = next(track for track in timeline.tracks if track.kind == "still")
            timeline.put_clip(Clip(still_track.id, 0, timeline.duration, asset_id=still.id))
            subtitle = next(track for track in timeline.tracks if track.kind == "subtitle")
            timeline.put_clip(Clip(subtitle.id, 0, timeline.duration,
                                   text=production.lyrics_text(take).strip()))
            timeline.save(document)
            saved_timeline = document.read_bytes()

            audio.master_gain = -8
            audio.save()
            second = production.publish_mix(take.id)
            self.assertEqual((first.revision, second.revision), (1, 2))
            self.assertNotEqual(first_file.read_bytes(), owned_path(production.root, second.audio).read_bytes())
            self.assertEqual(document.read_bytes(), saved_timeline)
            self.assertNotEqual(production.timeline_document(second.id), document)

            shutil.rmtree(inputs)
            moved_root = production.root.rename(parent / "Moved share")
            relocated = ProductionProject.load(moved_root / production.file.name)
            self.assertEqual(relocated.lyrics_text(take), "Under northern lights\n")
            self.assertEqual(AudioProject.load(relocated.audio_document(take)).master_gain, -8)
            self.assertEqual(hashlib.sha256(owned_path(moved_root, first.audio).read_bytes()).hexdigest(),
                             original_mix)
            reopened = VideoEditorProject.load(relocated.timeline_document(first.id))
            self.assertEqual(reopened.assets[0].path, str(owned_path(moved_root, first.audio)))
            self.assertTrue(all(Path(asset.path).is_relative_to(moved_root) for asset in reopened.assets))
            self.assertTrue(any(clip.text == "Under northern lights" for clip in reopened.clips))
            mp4 = render_project(reopened, moved_root / "exports" / "finished.mp4")
            result = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(mp4)],
                                    check=True, capture_output=True, text=True)
            streams = json.loads(result.stdout)["streams"]
            self.assertEqual({stream["codec_name"] for stream in streams}, {"h264", "aac"})
            self.assertGreater(float(streams[0]["duration"]), 0.9)
