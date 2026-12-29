"""Regression tests for soundtrack slides, Venice image requests, and local rendering."""

import base64
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from modules.image_edit import EditModel
from modules.music_video import OperationCancelled, SubtitleCue, TimedWord, format_srt, parse_srt
from modules.slideshow_planning import plan_image_prompts, slide_windows
from modules.venice_songwriting import SongwritingModel
from modules.slideshow_project import (
    Slide, SlideshowProject, TextImageModel, frame_size, generate_still,
    image_plan, plan_slides, prepare_music, render_slideshow, timeline_frames, title_plan,
)
from modules.video_project import Character


class SlideshowProjectTests(unittest.TestCase):
    """Check project persistence and still generation without consuming Venice credits."""

    def setUp(self):
        catalog = patch("modules.venice_budget._catalog", return_value={})
        catalog.start()
        self.addCleanup(catalog.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.project = SlideshowProject.create(self.root, "Song Test")
        self.cancel = threading.Event()
        self.source = self.root / "source.png"
        Image.new("RGB", (256, 256), "red").save(self.source)

    def test_timeline_and_project_round_trip(self):
        """The final slide covers exactly the remaining song frames after editing."""
        project = self.project
        project.slides = plan_slides(10.3, 4)
        self.assertEqual([slide.duration_seconds for slide in project.slides], [4, 4, 2.3])
        project.slides[0].duration_seconds = 3
        self.assertEqual(timeline_frames(project.slides, 10.3), [90, 120, 99])
        project.slides[0].duration_seconds = 9
        with self.assertRaisesRegex(ValueError, "Shorten"):
            timeline_frames(project.slides, 10.3)
        project.slides[0].duration_seconds = 3
        project.slides[0].prompt = "An opening image"
        project.slides[0].image_path = project.import_asset(self.source, project.paths.images)
        project.settings.update(lyrics_text="First line\nSecond line", audio_seconds=10.3,
                                transition="wipeleft", fade_seconds=0.8)
        project.save()
        loaded = SlideshowProject.load(project.file)
        self.assertEqual(project.payload(), loaded.payload())
        self.assertEqual(loaded.resolve(loaded.slides[0].image_path).read_bytes(), self.source.read_bytes())
        self.assertEqual((project.paths.metadata / "slideshow-lyrics.txt").read_text(), "First line\nSecond line\n")
        legacy = json.loads(project.file.read_text(encoding="utf-8"))
        legacy["settings"].pop("transition")
        project.file.write_text(json.dumps(legacy), encoding="utf-8")
        loaded = SlideshowProject.load(project.file)
        self.assertEqual(loaded.settings["transition"], "fade_in_out")
        self.assertEqual(loaded.settings["fade_seconds"], 0.8)
        with self.assertRaises(FileExistsError):
            SlideshowProject.create(self.root, "Song Test")

    def test_planning_uses_full_slide_windows_not_subtitle_boundaries(self):
        """Keep one scene per slide and include only the lyrics that overlap its display time."""
        project = self.project
        project.slides = [Slide(4), Slide(6), Slide(9), Slide(20)]
        project.settings.update(audio_seconds=21.5, title_enabled=True, title_seconds=8,
                                srt_text=format_srt([
                                    SubtitleCue(1, 4, "First line"),
                                    SubtitleCue(4, 6, "Second line"),
                                    SubtitleCue(9, 11, "Across the cut"),
                                ]))
        windows = slide_windows(project, [])
        self.assertEqual([(w["start_seconds"], w["end_seconds"]) for w in windows],
                         [(0, 4), (4, 10), (10, 19), (19, 21.5)])
        self.assertEqual([w["lyrics"] for w in windows],
                         [["First line"], ["Second line", "Across the cut"], ["Across the cut"], []])
        self.assertEqual([slide.duration_seconds for slide in project.slides], [4, 6, 9, 20])

    def test_planner_preserves_anchors_and_local_media(self):
        """Use saved directions as context and match returned prompts by number, not order."""
        project = self.project
        project.slides = [Slide(5, "Lighthouse"), Slide(5), Slide(5, image_path="video/intro.mp4"), Slide(5)]
        project.settings.update(audio_seconds=20, planning_brief="A keeper returns home", overall_style="Woodcut")
        before = project.payload()
        reply = {"prompts": [{"slide": 4, "prompt": "A boat at dawn"}, {"slide": 2, "prompt": "A lantern"}]}
        with patch("modules.slideshow_planning.fetch_songwriting_models",
                   return_value=[SongwritingModel("test-model", "Test", True)]), \
                patch("modules.slideshow_planning.request_text_completion", return_value=json.dumps(reply)) as request:
            prompts = plan_image_prompts(project, [], "key", self.cancel, lambda _: None)
        self.assertEqual(prompts, {2: "A lantern", 4: "A boat at dawn"})
        context = json.loads(request.call_args.args[3])
        self.assertEqual(context["requested_slides"], [2, 4])
        self.assertEqual(context["timeline"][0]["direction"], "Lighthouse")
        self.assertEqual(context["brief"], "A keeper returns home")
        self.assertEqual(context["overall_style"], "Woodcut")
        self.assertEqual(project.payload(), before)

    def test_planning_rejects_incomplete_results_and_cancellation(self):
        """A missing, duplicate or canceled response cannot leave a partial plan."""
        project = self.project
        project.slides = plan_slides(12, 6)
        project.settings.update(audio_seconds=12, overall_style="Monochrome")
        with patch("modules.slideshow_planning.fetch_songwriting_models",
                   return_value=[SongwritingModel("test-model", "Test")]), \
                patch("modules.slideshow_planning.request_text_completion") as request:
            entry = {"slide": 1, "prompt": "The shore"}
            for entries in ([entry], [entry, entry], [entry, {"slide": 2, "prompt": " "}]):
                request.return_value = json.dumps({"prompts": entries})
                with self.assertRaises(ValueError):
                    plan_image_prompts(project, [], "key", self.cancel, lambda _: None)
            self.cancel.set()
            with self.assertRaises(OperationCancelled):
                plan_image_prompts(project, [], "key", self.cancel, lambda _: None)
        self.assertTrue(all(not slide.prompt for slide in project.slides))

    def test_text_image_payload_and_reusable_cache(self):
        """A generated still is reused until its prompt or generation revision changes."""
        project = self.project
        project.settings["overall_style"] = "Film photography"
        project.settings["text_model"] = "test-model"
        slide = Slide(prompt="A red sunrise")
        project.settings.update(title_enabled=True, title_prompt="A blue sky")
        inherited = image_plan(project, slide, [])[0]
        title = title_plan(project)[0]
        project.settings["safe_mode"] = False
        plan = image_plan(project, slide, [])
        self.assertNotEqual(plan[0], inherited)
        self.assertNotEqual(title_plan(project)[0], title)
        self.assertIn("Film photography", plan[1])
        response = Mock(ok=True, headers={"content-type": "application/json"})
        response.json.return_value = {"images": [base64.b64encode(self.source.read_bytes()).decode()]}
        models = [TextImageModel("test-model", "Test", {"aspectRatios": ["16:9"]})]
        with (patch("modules.venice_credentials.keyring_enabled", return_value=True),
              patch("modules.venice_credentials.read_keyring_api_key", return_value="test-key") as read_key,
              patch("modules.slideshow_project.requests.post", return_value=response) as post):
            path = generate_still(project, plan, None, models, [], self.cancel)
            again = generate_still(project, plan, None, models, [], self.cancel)
        self.assertEqual(path, again)
        self.assertEqual(path.read_bytes(), self.source.read_bytes())
        read_key.assert_called_once_with(unlock=True)
        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertTrue(args[0].endswith("/image/generate"))
        self.assertEqual(kwargs["json"]["aspect_ratio"], "16:9")
        self.assertIs(kwargs["json"]["safe_mode"], False)
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")
        project.settings["safe_mode"] = True
        self.assertNotEqual(image_plan(project, slide, [])[0], path)
        project.settings["safe_mode"] = False
        slide.revision += 1
        self.assertNotEqual(image_plan(project, slide, [])[0], path)

    def test_numbered_scenes_survive_reopen_and_regeneration(self):
        """Keep the active scene until a validated replacement and its project record are saved."""
        project = self.project
        project.slides = [Slide(prompt="A harbor"), Slide(prompt="A ship")]
        models = [TextImageModel(project.settings["text_model"], "Test")]
        response = Mock(ok=True, headers={"content-type": "image/png"}, content=self.source.read_bytes())
        slide = project.slides[0]
        plan = image_plan(project, slide, [])
        self.assertEqual(plan[0], project.paths.images / "Song-Test-slide-1.png")
        with patch("modules.slideshow_project.requests.post", return_value=response) as post:
            generate_still(project, plan, "key", models, [], self.cancel)
            project = SlideshowProject.load(project.file)
            slide = project.slides[0]
            self.assertEqual(slide.generated_path, "images/Song-Test-slide-1.png")
            slide.prompt = "A different view"
            project.settings.update(safe_mode=False, overall_style="Watercolor")
            saved = image_plan(project, slide, [])
            self.assertEqual(saved[0], plan[0])
            generate_still(project, saved, "key", models, [], self.cancel)
            post.assert_called_once()
            replacement = image_plan(project, slide, [], regenerate=True)
            self.assertIn("A different view", replacement[1])
            original = saved[0].read_bytes()
            Image.new("RGB", (256, 256), "black").save(self.source)
            response.content = self.source.read_bytes()
            with self.assertRaisesRegex(ValueError, "black"):
                generate_still(project, replacement, "key", models, [], self.cancel, regenerate=True)
            self.assertEqual(saved[0].read_bytes(), original)
            self.assertFalse((project.paths.images / "archive").exists())
            for color in ("blue", "green"):
                Image.new("RGB", (256, 256), color).save(self.source)
                response.content = self.source.read_bytes()
                generate_still(project, replacement, "key", models, [], self.cancel, regenerate=True)
            archived = sorted((project.paths.images / "archive").glob("*.png"))
            self.assertEqual(len(archived), 2)
            self.assertEqual(archived[0].read_bytes(), original)
            self.assertEqual(saved[0].read_bytes(), response.content)
            with patch("modules.slideshow_project.save_project", side_effect=OSError("Disk full")):
                response.content = original
                with self.assertRaisesRegex(OSError, "Disk full"):
                    generate_still(project, replacement, "key", models, [], self.cancel, regenerate=True)
            self.assertEqual(saved[0].read_bytes(), self.source.read_bytes())
            self.assertEqual(slide.revision, 2)

    def test_legacy_scenes_survive_safe_mode_change_and_reorder(self):
        """Recover original hash-based images, then keep each image with its slide through a swap."""
        project = self.project
        project.slides = [Slide(prompt="Harbor"), Slide(prompt="Sailboat")]
        legacy = [image_plan(project, Slide.from_dict(vars(slide)), [])[0] for slide in project.slides]
        for path, color in zip(legacy, ("red", "blue")):
            Image.new("RGB", (256, 256), color).save(path)
        project.settings["safe_mode"] = False
        project.save()
        project = SlideshowProject.load(project.file)
        for index, slide in enumerate(project.slides):
            self.assertEqual(image_plan(project, slide, [])[0].read_bytes(), legacy[index].read_bytes())
        project.slides.reverse()
        project.save()
        loaded = SlideshowProject.load(project.file)
        self.assertEqual(loaded.slides[0].prompt, "Sailboat")
        self.assertEqual(loaded.scene_path(1).read_bytes(), legacy[1].read_bytes())
        self.assertEqual(loaded.scene_path(2).read_bytes(), legacy[0].read_bytes())
        loaded.archive_scene(loaded.slides.pop(0))
        loaded.save()
        self.assertEqual(loaded.scene_path(1).read_bytes(), legacy[0].read_bytes())

    def test_character_reference_order_and_model_limit(self):
        """Reference prompts correspond to ordered character images and validate model limits."""
        project = self.project
        project.settings.update(reference_model="edit-model", aspect_ratio="9:16")
        second = self.root / "second.png"
        Image.new("RGB", (256, 256), "blue").save(second)
        characters = [Character("Alice", "Red hair", str(self.source)), Character("Bob", "Blue shirt", str(second))]
        slide = Slide(prompt="Walking together", character_names=["Bob", "Alice"], mode="reference")
        project.settings["safe_mode"] = False
        plan = image_plan(project, slide, characters)
        self.assertEqual(plan[2], [second, self.source])
        self.assertIn("Bob (reference image 1): Blue shirt", plan[1])
        model = EditModel("edit-model", "Test", constraints={"maxInputImages": 2, "aspectRatios": ["9:16"]})
        response = Mock(ok=True, content=self.source.read_bytes())
        with patch("modules.slideshow_project.requests.post", return_value=response) as post:
            generate_still(project, plan, "test-key", [], [model], self.cancel)
            url, = post.call_args.args
            self.assertTrue(url.endswith("/image/multi-edit"))
            payload = post.call_args.kwargs["json"]
            self.assertEqual(payload["modelId"], "edit-model")
            self.assertIs(payload["safe_mode"], False)
            self.assertEqual(payload["aspect_ratio"], "9:16")
            self.assertEqual(base64.b64decode(payload["images"][0]), second.read_bytes())
        slide.revision += 1
        limited = EditModel("edit-model", "Test", constraints={"maxInputImages": 1})
        with self.assertRaisesRegex(ValueError, "at most 1"):
            generate_still(project, image_plan(project, slide, characters), "test-key", [], [limited], self.cancel)
        slide.mode = "text"
        text_plan = image_plan(project, slide, characters)
        self.assertEqual(text_plan[2], [])
        self.assertIn("Red hair", text_plan[1])

    def test_turnaround_uses_one_model_reference(self):
        """Send a three-view sheet through the single-image edit endpoint and refresh its cache."""
        side, back = self.root / "side.png", self.root / "back.png"
        Image.new("RGB", (256, 256), "green").save(side)
        Image.new("RGB", (256, 256), "blue").save(back)
        character = Character("Alice", "Red hair", str(self.source),
                              side_image_path=str(side), back_image_path=str(back))
        self.project.settings.update(reference_model="edit-model", safe_mode=True)
        slide = Slide(prompt="Walking", character_names=["Alice"], mode="reference")
        plan = image_plan(self.project, slide, [character])
        self.assertEqual(len(plan[2]), 1)
        model = EditModel("edit-model", "Test", constraints={"maxInputImages": 1})
        response = Mock(ok=True, headers={"content-type": "image/png"}, content=self.source.read_bytes())
        with patch("modules.slideshow_project.requests.post", return_value=response) as post:
            generate_still(self.project, plan, "test-key", [], [model], self.cancel)
            self.assertTrue(post.call_args.args[0].endswith("/image/edit"))
            payload = post.call_args.kwargs["json"]
            self.assertIs(payload["safe_mode"], True)
            self.assertEqual(base64.b64decode(payload["image"]), plan[2][0].read_bytes())
            self.assertIn("reference sheet shows one character", payload["prompt"])
        Image.new("RGB", (256, 256), "yellow").save(back)
        self.assertNotEqual(image_plan(self.project, slide, [character])[0], plan[0])

    def test_vocal_and_lyric_alignment_sidecars(self):
        """The extracted vocal stem, text and song-relative SRT survive reopening."""
        project = self.project
        audio = project.paths.audio / "test.wav"
        audio.write_bytes(b"test audio")
        vocals = self.root / "vocals.wav"
        vocals.write_bytes(b"test vocal stem")
        project.settings.update(audio_path=project.import_asset(audio, project.paths.audio), lyrics_text="Hello world")
        words = [TimedWord(0.2, 0.5, "Hello"), TimedWord(0.6, 0.9, "world")]
        with patch("modules.slideshow_project.extract_vocals", return_value=vocals) as extract, \
             patch("modules.slideshow_project.transcribe_words", return_value=words):
            prepare_music(project, "vocals", self.cancel, lambda message: None)
            prepare_music(project, "subtitles", self.cancel, lambda message: None)
        extract.assert_called_once()
        loaded = SlideshowProject.load(project.file)
        self.assertTrue(loaded.resolve(loaded.settings["vocal_path"]).is_file())
        self.assertEqual(parse_srt(loaded.settings["srt_text"])[0].text, "Hello world")
        self.assertTrue((project.paths.metadata / "slideshow-song.srt").is_file())

    def test_shared_folder_rollback_preserves_preexisting_resources(self):
        """A failed creation only removes the directories it added."""
        folder = self.root / "Existing"
        (folder / "video").mkdir(parents=True)
        (folder / "images").mkdir()
        manifest = folder / "Existing.venice-render.json"
        manifest.write_text("{}")
        with patch("modules.slideshow_project.write_new_file", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                SlideshowProject.create(self.root, folder.name)
        self.assertEqual(set(folder.iterdir()), {manifest, folder / "video", folder / "images"})
        self.assertEqual(list((folder / "video").iterdir()), [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_generated_video_as_slide(self):
        """Use an existing MP4, preserve its motion and hold its last frame until the cut."""
        project = self.project
        clip = project.paths.root / "video" / "Song-Test-1.mp4"
        audio = project.paths.audio / "song.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=blue:s=128x128:d=0.2:r=30", "-f", "lavfi", "-i",
                        "color=green:s=128x128:d=0.2:r=30", "-filter_complex",
                        "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", str(clip)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=1.2", str(audio)], check=True)
        original = clip.read_bytes()
        path = project.import_asset(clip, clip.parent)
        self.assertEqual(path, "video/Song-Test-1.mp4")
        project.slides = [Slide(0.5, image_path=project.import_asset(self.source, project.paths.images)),
                          Slide(0.7, image_path=path)]
        project.settings.update(audio_path=project.import_asset(audio, project.paths.audio),
                                transition="fade", fade_seconds=0.1)
        project.save()
        project = SlideshowProject.load(project.file)
        images = [image_plan(project, slide, [])[0] for slide in project.slides]
        with patch("modules.slideshow_project.frame_size", return_value=(128, 128)):
            output = render_slideshow(project, images, None, self.cancel, lambda _: None)
        self.assertEqual(clip.read_bytes(), original)
        self.assertEqual(output, project.output_path)
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(output), "-vf", "scale=8:8",
                                       "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        self.assertEqual(len(raw), 36 * 8 * 8 * 3)
        self.assertGreater(raw[16 * 8 * 8 * 3 + 2], 220)
        self.assertGreater(raw[23 * 8 * 8 * 3 + 1], 100)
        self.assertGreater(raw[35 * 8 * 8 * 3 + 1], 100)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_video_title_fades_before_soundtrack(self):
        """Render a silent MP4 title at full length and align the first slide, music and SRT."""
        project = self.project
        title = project.paths.root / "video" / "intro.mp4"
        audio = project.paths.audio / "song.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=128x128:d=1.125:r=24",
                        "-f", "lavfi", "-i", "sine=frequency=880:duration=1.125", "-c:v", "libx264",
                        "-c:a", "aac", str(title)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=0.6", str(audio)], check=True)
        project.settings.update(audio_path="audio/song.wav", title_enabled=True, title_image_path="video/intro.mp4",
                                title_seconds=5, transition="fade_in_out", fade_seconds=0.2,
                                srt_text="1\n00:00:00,100 --> 00:00:00,500\nFirst line\n")
        project.save()
        project = SlideshowProject.load(project.file)
        self.assertEqual(title_plan(project), (title, "", []))
        with patch("modules.slideshow_project.frame_size", return_value=(128, 128)):
            output = render_slideshow(project, [self.source], title, self.cancel, lambda _: None)
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(output), "-vf", "scale=8:8",
                                       "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        frame_size_bytes = 8 * 8 * 3
        # 27 frames at 24 fps need 34 frames at 30 fps, followed by 18 song frames.
        self.assertEqual(len(raw), 52 * frame_size_bytes)
        self.assertGreater(raw[15 * frame_size_bytes + 2], 220)
        self.assertLess(raw[33 * frame_size_bytes + 2], 60)
        self.assertLess(raw[34 * frame_size_bytes], 20)
        self.assertGreater(raw[40 * frame_size_bytes], 220)
        samples = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(output), "-vn",
                                           "-ar", "48000", "-ac", "1", "-f", "s16le", "-"])
        pcm = memoryview(samples).cast("h")
        boundary = 34 * 48000 // 30
        self.assertLess(max(map(abs, pcm[:boundary - 480])), 100)
        self.assertGreater(max(map(abs, pcm[boundary + 480:boundary + 4800])), 1000)
        cue = parse_srt((project.paths.metadata / f"{project.slug}-rendered.srt").read_text())[0]
        self.assertAlmostEqual(cue.start, 1.233)
        self.assertAlmostEqual(cue.end, 1.633)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_local_render_with_title_and_subtitles(self):
        """A local render uses the original song, fades and title-shifted lyric times."""
        project = self.project
        audio = project.paths.audio / "song.wav"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=1.2", str(audio)], check=True)
        local_path = project.import_asset(self.source, project.paths.images)
        project.slides = [Slide(0.6, image_path=local_path), Slide(0.6, image_path=local_path)]
        project.settings.update(audio_path=project.import_asset(audio, project.paths.audio), audio_seconds=1.2,
                                video_resolution="720p", title_enabled=True, title_image_path=local_path,
                                title_seconds=0.4, title_caption="Song\nTest", title_alignment=5,
                                fade_seconds=0.15, burn_subtitles=True,
                                srt_text="1\n00:00:00,100 --> 00:00:00,800\nHello world\n")
        project.save()
        images = [image_plan(project, slide, [])[0] for slide in project.slides]
        output = render_slideshow(project, images, title_plan(project)[0], self.cancel, lambda message: None)
        self.assertEqual(output, project.paths.output / "Song-Test-slideshow.mp4")
        result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                                 "-of", "json", str(output)], check=True, capture_output=True, text=True)
        media = json.loads(result.stdout)
        self.assertAlmostEqual(float(media["format"]["duration"]), 1.6, delta=0.06)
        self.assertEqual({stream["codec_type"] for stream in media["streams"]}, {"video", "audio"})
        video = next(stream for stream in media["streams"] if stream["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"]), frame_size(project.settings))
        srt = parse_srt((project.paths.metadata / f"{project.slug}-rendered.srt").read_text())
        self.assertAlmostEqual(srt[0].start, 0.5)
        self.assertAlmostEqual(srt[0].end, 1.2)
        self.assertAlmostEqual(parse_srt(project.settings["srt_text"])[0].start, 0.1)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_transitions_keep_slide_boundaries_and_original_soundtrack(self):
        """Inspect actual blended and cut frames, including a very short closing slide."""
        project = self.project
        audio = project.paths.audio / "song.wav"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=1.233333", str(audio)], check=True)
        blue = self.root / "blue.png"
        green = self.root / "green.png"
        Image.new("RGB", (128, 128), "blue").save(blue)
        Image.new("RGB", (256, 256), "lime").save(green)
        project.slides = [Slide(0.6), Slide(0.6), Slide(1 / 30)]
        project.settings.update(audio_path=project.import_asset(audio, project.paths.audio),
                                aspect_ratio="1:1", title_seconds=0.4, title_caption="Song",
                                fade_seconds=0.3, srt_text="1\n00:00:00,100 --> 00:00:00,800\nHello\n")
        for effect, duration in (("fade", 0.3), ("wipeleft", 0.3), ("fade", 0), ("cut", 0.3)):
            with self.subTest(effect=effect, duration=duration):
                project.settings.update(transition=effect, fade_seconds=duration)
                with patch("modules.slideshow_project.frame_size", return_value=(128, 128)):
                    output = render_slideshow(project, [self.source, blue, green], green, self.cancel, lambda _: None)
                result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                                         "-of", "json", str(output)], check=True, capture_output=True, text=True)
                media = json.loads(result.stdout)
                self.assertAlmostEqual(float(media["format"]["duration"]), 1.633333, delta=0.04)
                self.assertEqual({stream["codec_type"] for stream in media["streams"]}, {"audio", "video"})
                raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(output), "-vf", "scale=8:8",
                                               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
                frame_bytes = 8 * 8 * 3
                self.assertEqual(len(raw), 49 * frame_bytes)

                def frame(index):
                    return Image.frombytes("RGB", (8, 8), raw[index * frame_bytes:(index + 1) * frame_bytes])

                self.assertGreater(frame(12).getpixel((4, 4))[0], 220)  # first song frame is red
                self.assertGreater(frame(30).getpixel((4, 4))[2], 220)  # second slide starts on time
                self.assertGreater(frame(48).getpixel((4, 4))[1], 220)  # one-frame final slide
                left, right = (frame(26).getpixel((x, 4)) for x in (1, 6))
                if effect == "fade" and duration:
                    self.assertGreater(min(left[0], left[2]), 70)
                    self.assertGreater(min(right[0], right[2]), 70)
                elif effect == "wipeleft" and duration:
                    self.assertGreater(max(left[0], right[0]), 220)
                    self.assertGreater(max(left[2], right[2]), 220)
                else:
                    self.assertGreater(min(left[0], right[0]), 220)
                    self.assertLess(max(left[2], right[2]), 30)
                cue = parse_srt((project.paths.metadata / f"{project.slug}-rendered.srt").read_text())[0]
                self.assertAlmostEqual(cue.start, 0.5)
                self.assertAlmostEqual(cue.end, 1.2)


if __name__ == "__main__":
    unittest.main()
