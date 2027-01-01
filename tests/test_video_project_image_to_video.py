"""Regression tests for the Project Builder's Image-to-video scene chain."""

import base64
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

try:
    from PySide6.QtGui import QImage
except ImportError:
    QImage = None


@unittest.skipUnless(QImage and shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "requires PySide6 and FFmpeg")
class ImageToVideoProjectTests(unittest.TestCase):
    """Exercise Venice request payloads and restart behavior with real frames."""

    def test_wan_previous_frame_is_an_ordered_reference(self):
        """Use the last decoded frame as @Image1 without sending an unsupported image_url."""
        script = Path(__file__).resolve().parents[1] / "venice-ai-video-project.py"
        spec = importlib.util.spec_from_file_location("wan_reference_project", script)
        project = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(project)
        metadata = {"id": "wan-3-0-reference-to-video", "type": "video", "model_spec": {
            "uncensored": True, "constraints": {"model_type": "image-to-video", "durations": ["2s", "5s"],
                                               "resolutions": ["720p"], "aspect_ratios": ["16:9"]},
        }}
        option = project.video.model_option(metadata)
        self.assertTrue(option.uncensored)
        self.assertEqual(project.model_kind(metadata), "reference")
        self.assertEqual(project.reference_limit(option), 10)
        scenes = [project.Scene(1, 5, "Opening"), project.Scene(2, 5, "Walk", ["Mara"], use_previous_frame=True)]
        with tempfile.TemporaryDirectory() as directory:
            paths = project.ProjectPaths(Path(directory)).create()
            first = project.scene_clip_path(paths, "Test", 1)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=432x244:r=10:d=4.8",
                            "-f", "lavfi", "-i", "color=blue:s=432x244:r=10:d=0.2", "-filter_complex",
                            "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "mpeg4", str(first)], check=True)
            portrait = paths.images / "front.png"
            Image.new("RGB", (320, 320), "red").save(portrait)
            cast = [project.Character("Mara", image_path=str(portrait))]
            worker = project.ProjectGenerationWorker(
                "unused", scenes, cast, "", paths, "Test", "", True, option, "reference", "720p", "16:9")
            self.addCleanup(worker.session.close)
            failures = []
            worker.failed.connect(failures.append)
            with patch.object(worker, "post_json", side_effect=[{"quote": 1}, {"queue_id": "mock"}]) as post, \
                    patch.object(worker, "poll_video_job", side_effect=lambda **kw: shutil.copyfile(first, kw["output_path"])), \
                    patch.object(worker, "stitch_segments"), patch.object(project, "normalize_video_1080p"), \
                    patch.object(project, "mux_project_audio", side_effect=lambda *_a, **_k: shutil.copyfile(first, worker.output_file)):
                worker.run()
            self.assertEqual(failures, [])
            self.assertEqual(post.call_count, 2)
            payload = post.call_args.args[1]
            self.assertNotIn("image_url", payload)
            self.assertNotIn("exact first frame", payload["prompt"])
            self.assertIn("from @Image1", payload["prompt"])
            self.assertIn("Mara. Match identity and appearance to @Image2", payload["prompt"])
            frame, character = payload["reference_image_urls"]
            image = QImage.fromData(base64.b64decode(frame.split(",", 1)[1]))
            self.assertGreater(image.pixelColor(0, 0).blue(), 240)
            self.assertEqual(character, worker.image_to_data_url(portrait))
            quotes, images, reusable = project.render_quote_requests(
                paths, "Test", scenes, cast, "", worker.scene_renderers, "", None)
            self.assertEqual((quotes, images), ([], []))
            self.assertEqual(set(reusable), {1, 2})
            scenes[1].use_previous_frame = False
            self.assertNotIn("from @Image1", project.project_scene_prompt("", scenes[1], cast, option.model_id, "reference"))
            scenes[1].use_previous_frame = True
            cast.extend(project.Character(str(n), image_path=str(portrait)) for n in range(9))
            scenes[1].character_names = [character.name for character in cast]
            with self.assertRaisesRegex(ValueError, "at most 9"):
                project.reference_scene_characters(scenes[1:], cast, option)

    def test_reference_continuation_sends_frame_and_ordered_character_views(self):
        """Send the saved clip's last frame alongside separate Kling elements and track their cache identity."""
        script = Path(__file__).resolve().parents[1] / "venice-ai-video-project.py"
        spec = importlib.util.spec_from_file_location("reference_continuation", script)
        project = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(project)
        option = project.video.VideoModelOption("kling-o3-standard-reference-to-video", "Kling", durations=("3s",),
                                                max_reference_images=4)
        scenes = [project.Scene(1, 3, "Opening"), project.Scene(2, 3, "Walk", ["Mara", "Ivo"],
                                                               use_previous_frame=True)]
        with tempfile.TemporaryDirectory() as directory:
            paths = project.ProjectPaths(Path(directory)).create()
            first = project.scene_clip_path(paths, "Test", 1)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x64:r=10:d=2.8",
                            "-f", "lavfi", "-i", "color=blue:s=64x64:r=10:d=0.2", "-filter_complex",
                            "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "mpeg4", str(first)], check=True)
            front, side, other = [paths.images / f"{name}.png" for name in ("front", "side", "other")]
            for path, color in zip((front, side, other), ("red", "green", "yellow")):
                Image.new("RGB", (320, 320), color).save(path)
            cast = [project.Character("Ivo", image_path=str(other)),
                    project.Character("Mara", image_path=str(front), side_image_path=str(side))]
            worker = project.ProjectGenerationWorker(
                "unused", scenes, cast, "", paths, "Test", "", True, option, "reference", None, None)
            self.addCleanup(worker.session.close)
            failures = []
            worker.failed.connect(failures.append)
            with patch.object(worker, "post_json", side_effect=[{"quote": 1}, {"queue_id": "mock"}]) as post, \
                    patch.object(worker, "poll_video_job", side_effect=lambda **kw: shutil.copyfile(first, kw["output_path"])), \
                    patch.object(worker, "stitch_segments"), patch.object(project, "normalize_video_1080p"), \
                    patch.object(project, "mux_project_audio", side_effect=lambda *_a, **_k: shutil.copyfile(first, worker.output_file)):
                worker.run()
            self.assertEqual(failures, [])
            self.assertEqual(post.call_count, 2)
            payload = post.call_args.args[1]
            frame = QImage.fromData(base64.b64decode(payload["image_url"].split(",", 1)[1]))
            self.assertGreater(frame.pixelColor(0, 0).blue(), 240)
            self.assertNotIn("reference_image_urls", payload)
            self.assertEqual(payload["elements"], [
                {"frontal_image_url": worker.image_to_data_url(front),
                 "reference_image_urls": [worker.image_to_data_url(side)]},
                {"frontal_image_url": worker.image_to_data_url(other)},
            ])
            self.assertIn("Mara. Match identity and appearance to @Element1", payload["prompt"])
            self.assertIn("Ivo. Match identity and appearance to @Element2", payload["prompt"])
            self.assertNotIn("@Image", payload["prompt"])
            self.assertIn("exact first frame", payload["prompt"])
            def estimate():
                return project.render_quote_requests(paths, "Test", scenes, cast, "", worker.scene_renderers, "", None)

            self.assertEqual(estimate()[0], [])
            Image.new("RGB", (320, 320), "blue").save(side)
            self.assertEqual(estimate()[2], {1: first})
            self.assertEqual(estimate()[0], [{"model": option.model_id, "duration": "3s"}])
            first.unlink()
            prompts = project.scene_prompts(scenes, cast, "", worker.scene_renderers)
            reusable, _, _ = project.inventory_scene_clips(
                paths, "Test", scenes, worker.scene_renderers, prompts, characters=cast)
            self.assertEqual(reusable, {})

    def test_append_image_scene_to_saved_reference_clip(self):
        """Reuse a 30-second opening and pass its final frame to a different model exactly once."""
        script = Path(__file__).resolve().parents[1] / "venice-ai-video-project.py"
        spec = importlib.util.spec_from_file_location("mixed_video_project", script)
        project = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(project)
        reference = project.video.VideoModelOption("test-reference", "Reference", durations=("30s",))
        image = project.video.VideoModelOption("test-image", "Image", durations=("5s",))
        scenes = [project.Scene(1, 30, "Opening"), project.Scene(2, 5, "Continue walking")]
        renderers = {
            1: project.SceneRenderer(reference.model_id, "reference", None, None,
                                     (reference.model_id, None, None), reference, (30,)),
            2: project.SceneRenderer(image.model_id, "image", None, None, None, image, (5,)),
        }
        with tempfile.TemporaryDirectory() as directory:
            paths = project.ProjectPaths(Path(directory)).create()
            first = project.scene_clip_path(paths, "Test", 1, renderers[1].cache_framing)
            first.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x64:r=10:d=29.8",
                            "-f", "lavfi", "-i", "color=blue:s=64x64:r=10:d=0.2", "-filter_complex",
                            "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "mpeg4", str(first)], check=True)
            original = first.read_bytes()
            second = paths.root / "new.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=128x96:r=15:d=5",
                            "-c:v", "libx264", str(second)], check=True)
            quotes, images, reusable = project.render_quote_requests(
                paths, "Test", scenes, [], "", renderers, "", None)
            self.assertEqual(quotes, [{"model": "test-image", "duration": "5s"}])
            self.assertEqual(images, [])
            self.assertEqual(reusable, {1: first})
            requests = []

            def post(url, payload):
                requests.append((url, payload))
                return {"quote": 0.1} if url == project.video.VIDEO_QUOTE_URL else {"queue_id": "mock"}

            def run():
                worker = project.ProjectGenerationWorker(
                    "unused", scenes, [], "", paths, "Test", "", True, reference, "reference", None, None,
                    scene_renderers=renderers)
                failures = []
                worker.failed.connect(failures.append)
                with patch.object(worker, "post_json", side_effect=post), patch.object(
                        worker, "poll_video_job", side_effect=lambda **kw: shutil.copyfile(second, kw["output_path"])):
                    worker.run()
                worker.session.close()
                self.assertEqual(failures, [])
                self.assertEqual(first.read_bytes(), original)
                self.assertAlmostEqual(project.probe_video_duration(worker.output_file), 35, delta=0.2)

            run()
            self.assertEqual([url for url, _ in requests], [project.video.VIDEO_QUOTE_URL, project.video.VIDEO_QUEUE_URL])
            payload = requests[-1][1]
            self.assertEqual(payload["model"], "test-image")
            self.assertNotIn("reference_image_urls", payload)
            frame = QImage.fromData(base64.b64decode(payload["image_url"].split(",", 1)[1]))
            self.assertGreater(frame.pixelColor(0, 0).blue(), 240)
            self.assertIn("first frame", payload["prompt"].lower())
            requests.clear()
            run()
            self.assertEqual(requests, [])
            first.unlink()
            prompts = project.scene_prompts(scenes, [], "", renderers)
            self.assertEqual(project.inventory_scene_clips(paths, "Test", scenes, renderers, prompts)[0], {})

    def test_resume_uses_last_frame_of_validated_predecessor(self):
        """A failed scene resumes from its predecessor and rebuilds its suffix."""
        self._verify_resume(supply_starting_image=True)

    def test_blank_starting_image_is_generated_and_reused(self):
        """Generate one opening image, reuse it on resume, and refresh it after an edit."""
        self._verify_resume(supply_starting_image=False)

    def test_overlong_clips_are_trimmed_and_reused(self):
        """Trim provider surplus footage and use the trimmed final frame on resume."""
        self._verify_resume(supply_starting_image=True, overlong=True)

    def test_longcat_prompt_preserves_authored_content_within_limit(self):
        """Fit auto-generated continuity guidance into LongCat's queue prompt limit."""
        script = Path(__file__).resolve().parents[1] / "venice-ai-video-project.py"
        spec = importlib.util.spec_from_file_location("prompt_limit_project_app", script)
        project = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(project)
        for model_id in ("longcat-image-to-video", "longcat-distilled-image-to-video",
                         "longcat-text-to-video", "longcat-distilled-text-to-video"):
            self.assertEqual(project.project_prompt_limit(project.video.VideoModelOption(model_id, "LongCat")), 2500)
        model = project.video.VideoModelOption("longcat-image-to-video", "LongCat", durations=("5s",))
        scene = project.Scene(1, 5, "a" * 899)
        style = "s" * 1334
        description = project.project_scene_prompt(style, scene, [], model.model_id, "image")
        with tempfile.TemporaryDirectory() as directory:
            paths = project.ProjectPaths(Path(directory))
            worker = project.ProjectGenerationWorker(
                "unused", [scene], [], style, paths, "Test", "", True, model, "image", "720p", None,
                starting_image=str(paths.images / "opening.png"),
            )
            self.addCleanup(worker.session.close)
            segment = project.video.Segment(scene.number, scene.duration_seconds, description)
            original = project.video.VeniceVideoWorker.video_prompt_for_segment(worker, segment)
            self.assertGreater(project.prompt_character_count(original), 2500)
            worker.validate_pending_scenes([scene], {scene.number: description})
            with patch.object(worker, "queue_video_segment") as queue:
                worker.generate_video_segment(segment, paths.scenes / "scene.mp4", source_data_url="data:image/png;base64,test")
            payload = queue.call_args.args[2]
            self.assertLessEqual(project.prompt_character_count(payload["prompt"]), 2500)
            self.assertIn(description, payload["prompt"])
            self.assertIn("exact first frame", payload["prompt"])
            with self.assertRaisesRegex(ValueError, "Scene 1:.*2,500"):
                worker.validate_pending_scenes([scene], {scene.number: "x" * 2501})
            model.constraints["prompt_character_limit"] = 3500
            self.assertEqual(worker.video_prompt_for_segment(segment), original)

    def test_reference_model_uses_one_turnaround_sheet(self):
        """A character's three views occupy one video model reference slot."""
        script = Path(__file__).resolve().parents[1] / "venice-ai-video-project.py"
        spec = importlib.util.spec_from_file_location("reference_sheet_project_app", script)
        project = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(project)
        model = project.video.VideoModelOption("seedance-reference-to-video", "Seedance",
                                               durations=("5s",), max_reference_images=1)
        with tempfile.TemporaryDirectory() as directory:
            paths = project.ProjectPaths(Path(directory))
            views = [Path(directory) / f"{view}.png" for view in ("front", "side", "back")]
            for view, color in zip(views, ("red", "green", "blue")):
                Image.new("RGB", (192, 320), color).save(view)
            character = project.Character("Mara", "Red coat", str(views[0]),
                                          side_image_path=str(views[1]), back_image_path=str(views[2]))
            scene = project.Scene(1, 5, "Walk", ["Mara"])
            prompt = project.project_scene_prompt("", scene, [character], model.model_id, "reference")
            worker = project.ProjectGenerationWorker(
                "unused", [scene], [character], "", paths, "Test", "", True, model, "reference", None, None,
            )
            self.addCleanup(worker.session.close)
            references = worker.validate_pending_scenes([scene], {1: prompt})
            self.assertEqual(references, {"Mara": character.reference_image()})
            # A valid first scene must not start billing if a later one lacks an image.
            worker.scenes.append(project.Scene(2, 5, "Empty street"))
            failures = []
            worker.failed.connect(failures.append)
            with patch.object(worker, "post_json") as post:
                worker.run()
            post.assert_not_called()
            self.assertEqual(len(failures), 1)
            self.assertIn("Scene 2 needs a reference image", failures[0])
            worker.reference_files = list(references.values())
            urls = [worker.image_to_data_url(path) for path in worker.reference_files]
            with patch.object(worker, "queue_video_segment") as queue:
                worker.generate_video_segment(project.video.Segment(1, 5, prompt), paths.scenes / "scene.mp4",
                                              reference_data_urls=urls)
            payload = queue.call_args.args[2]
            self.assertEqual(payload["reference_image_urls"], urls)
            self.assertEqual(len(urls), 1)
            self.assertIn("<Image 1>", payload["prompt"])
            self.assertIn("front, side, back, left to right", payload["prompt"])

    def test_queue_retries_explicit_prompt_length_rejection(self):
        """Learn a stricter server limit even when the selected model omits it from its metadata."""
        script = Path(__file__).resolve().parents[1] / "venice-ai-video-project.py"
        spec = importlib.util.spec_from_file_location("prompt_limit_retry", script)
        project = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(project)
        model = project.video.VideoModelOption("other-image-to-video", "Other Model", durations=("5s",))
        description = "a" * 2420
        scene = project.Scene(1, 5, "Scene")
        with tempfile.TemporaryDirectory() as directory:
            paths = project.ProjectPaths(Path(directory))
            worker = project.ProjectGenerationWorker(
                "unused", [scene], [], "Style", paths, "Test", "", True, model, "image", "720p", None,
                starting_image=str(paths.images / "opening.png"),
            )
            self.addCleanup(worker.session.close)
            segment = project.video.Segment(1, 5, description)
            error = project.video.VeniceAPIError(400, project.video.VIDEO_QUEUE_URL, json.dumps({
                "issues": [{"code": "too_big", "maximum": 2500, "inclusive": True, "path": ["prompt"]}],
            }))
            with patch.object(project.video.VeniceVideoWorker, "queue_video_segment", side_effect=[error, None]) as queue:
                worker.generate_video_segment(segment, paths.scenes / "scene.mp4", source_data_url="data:image/png;base64,test")
            self.assertEqual(queue.call_count, 2)
            first, second = (call.args[2]["prompt"] for call in queue.call_args_list)
            self.assertGreater(len(first), 2500)
            self.assertLessEqual(len(second), 2500)
            self.assertIn(description, second)
            self.assertEqual(project.project_prompt_limit(worker.video_option), 2500)
            self.assertIsNone(project.project_prompt_limit(model))

            # A rejection from retrieval may follow a billed submission, so it must never requeue.
            retrieval_error = project.video.VeniceAPIError(400, project.video.VIDEO_RETRIEVE_URL, error.body)
            with patch.object(project.video.VeniceVideoWorker, "queue_video_segment", side_effect=retrieval_error) as queue:
                with self.assertRaises(project.video.VeniceAPIError):
                    worker.generate_video_segment(segment, paths.scenes / "scene.mp4")
            self.assertEqual(queue.call_count, 1)

    def _verify_resume(self, supply_starting_image, overlong=False):
        script = Path(__file__).resolve().parents[1] / "venice-ai-video-project.py"
        spec = importlib.util.spec_from_file_location("test_video_project_app", script)
        project = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(project)
        model = project.video.VideoModelOption("test-i2v", "Test Image-to-video", durations=("2s",))
        character = project.Character("Mara", "Wears a red coat", "unused-reference.png")
        scenes = [project.Scene(n, 2, f"Action {n}", [character.name]) for n in range(1, 4)]

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = project.ProjectPaths(root / "project").create()
            pending = paths.temporary / "other-job" / "vocals.wav"
            pending.parent.mkdir()
            pending.touch()
            opening = root / "opening.png"
            image = QImage(64, 64, QImage.Format_RGB32)
            image.fill(0xFF000000)
            self.assertTrue(image.save(str(opening)))
            clip = root / "generated.mp4"
            command = ["ffmpeg", "-loglevel", "error",
                       "-f", "lavfi", "-i", "color=red:s=64x64:r=25:d=1.8",
                       "-f", "lavfi", "-i", "color=blue:s=64x64:r=25:d=0.2"]
            if overlong:
                command.extend(["-f", "lavfi", "-i", "color=green:s=64x64:r=25:d=1.2",
                                "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0"])
            else:
                command.extend(["-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0"])
            command.extend(["-c:v", "mpeg4", "-pix_fmt", "yuv420p", str(clip)])
            subprocess.run(command, check=True)

            def run(expected_reuse, expected_submissions, quote_count, fail_scene=None, generate_opening=False):
                worker = project.ProjectGenerationWorker(
                    "unused", scenes, [character], "Low-key lighting", paths, "test", "", True,
                    model, "image", None, "16:9",
                    starting_image=str(opening) if supply_starting_image else "",
                )
                ready, submissions, quotes, failures, finished, image_requests = [], [], [], [], [], []
                worker.scene_ready.connect(lambda *args: ready.append(args))
                worker.failed.connect(failures.append)
                worker.finished.connect(finished.append)

                def post_json(url, payload):
                    if url == project.IMAGE_GENERATE_URL:
                        self.assertFalse(quotes or submissions)
                        image_requests.append(payload)
                        encoded_png = base64.b64encode(opening.read_bytes()).decode("ascii")
                        return {"images": [encoded_png]}
                    if url == project.video.VIDEO_QUOTE_URL:
                        quotes.append(payload)
                        return {"quote": 0.1}
                    self.assertEqual(url, project.video.VIDEO_QUEUE_URL)
                    submissions.append(payload)
                    return {"queue_id": "mock-job"}

                def complete(*, output_path, segment, **_):
                    if segment.number == fail_scene:
                        output_path.write_bytes(b"incomplete")
                        raise RuntimeError("simulated interruption")
                    shutil.copyfile(clip, output_path)

                with (
                    patch.object(worker, "post_json", side_effect=post_json),
                    patch.object(worker, "poll_video_job", side_effect=complete),
                    patch.object(worker, "stitch_segments"),
                    patch.object(project, "normalize_video_1080p"),
                    patch.object(project, "mux_project_audio", side_effect=lambda *_args, **_: shutil.copyfile(clip, worker.output_file)),
                ):
                    worker.run()
                self.assertTrue(pending.is_file())
                self.assertEqual(list(paths.temporary.iterdir()), [pending.parent])
                if fail_scene is None:
                    self.assertEqual(failures, [])
                    self.assertEqual(finished, [str(worker.output_file)])
                else:
                    self.assertEqual(failures, ["RuntimeError: simulated interruption"])
                self.assertEqual([number for number, _, reused, _ in ready if reused], expected_reuse)
                self.assertEqual(len(submissions), len(expected_submissions))
                self.assertEqual(len(quotes), quote_count)
                self.assertEqual(len(image_requests), int(generate_opening))
                if overlong:
                    for _number, _path, _reused, duration in ready:
                        self.assertAlmostEqual(duration, 2, delta=0.1)
                if generate_opening:
                    request = image_requests[0]
                    self.assertIn(scenes[0].prompt, request["prompt"])
                    self.assertIn("Low-key lighting", request["prompt"])
                    self.assertIn(character.description, request["prompt"])
                    self.assertEqual((request["width"], request["height"]), (1024, 576))
                for number, payload in zip(expected_submissions, submissions):
                    self.assertIn(character.description, payload["prompt"])
                    self.assertNotIn("@Image", payload["prompt"])
                    self.assertNotIn("reference_image_urls", payload)
                    frame = base64.b64decode(payload["image_url"].split(",", 1)[1])
                    if number == 1:
                        self.assertEqual(frame, opening.read_bytes())
                    else:
                        pixel = QImage.fromData(frame).pixelColor(0, 0)
                        # Only the final 0.2 seconds are blue.
                        self.assertGreater(pixel.blue(), 220)
                        self.assertLess(pixel.red(), 30)
                return {number: Path(path) for number, path, _, _ in ready}

            interrupted = run([], [1, 2], 3, fail_scene=2, generate_opening=not supply_starting_image)
            self.assertEqual(list(interrupted), [1])
            self.assertEqual(list(paths.scenes.rglob("*.mp4")), [interrupted[1]])
            if overlong:
                # Simulate a completed download retained on disk after a failed local trim.
                shutil.copyfile(clip, interrupted[1])
                self.assertGreater(project.probe_video_duration(interrupted[1]), 3)
            completed = run([1], [2, 3], 2)
            run([1, 2, 3], [], 0)
            completed[2].unlink()
            rebuilt = run([1], [2, 3], 2)
            self.assertNotEqual(rebuilt[3], completed[3])
            if not supply_starting_image:
                scenes[0].prompt = "A different opening composition"
                run([], [1, 2, 3], 3, generate_opening=True)
                self.assertEqual(len(list(paths.images.glob("*-generated-starting-image-*.png"))), 2)
