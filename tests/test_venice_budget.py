"""Exercise shared project usage records without calling a live service."""

import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from modules.slideshow_project import SlideshowProject, TextImageModel, generate_still, image_plan
from modules.venice_budget import DATABASE, ProjectBudget, read_budget, summarize
from modules.venice_songwriting import SongwritingModel, request_text_completion


class BudgetTests(unittest.TestCase):
    """Check persistence, metering and concurrency across different project applications."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_shared_project_history(self):
        """One chat and one still share the same record after reopening or moving a project."""
        project = SlideshowProject.create(self.root, "Harbor")
        root = project.paths.root
        self.assertEqual(read_budget(root), [])
        self.assertFalse((root / DATABASE).exists())
        response = Mock(ok=True, headers={"X-Inference-Request-Id": "abc"})
        response.json.return_value = {
            "usage": {"prompt_tokens": 42, "completion_tokens": 8, "total_tokens": 50},
            "cost": {"usd": 0.00042, "diem": 0},
            "choices": [{"message": {"content": "Example"}}],
        }
        with patch("modules.venice_songwriting.requests.post", return_value=response):
            budget = ProjectBudget(root, "Suno Music Project")
            for _ in range(2):
                request_text_completion("key", SongwritingModel("text", "Text"), "Private", "Prompt",
                                        "draft", {}, budget=budget)
        project.slides[0].prompt = "A scene"
        project.settings["text_model"] = "image"
        model = TextImageModel("image", "Image", pricing={"generation": {"usd": 0.03}})
        fixture = self.root / "fixture.png"
        Image.new("RGB", (128, 128), "red").save(fixture)
        image = Mock(ok=True, headers={"content-type": "image/png"}, content=fixture.read_bytes())
        with patch("modules.slideshow_project.requests.post", return_value=image) as post:
            for _ in range(2):
                plan = image_plan(project, project.slides[0], [])
                generate_still(project, plan, "key", [model], [], threading.Event())
            post.assert_called_once()
        moved = root.rename(self.root / "Moved")
        entries = read_budget(moved)
        self.assertEqual([entry.application for entry in entries], ["Music Slideshow", "Suno Music Project"])
        totals = summarize(entries)
        self.assertEqual((totals.input_tokens, totals.output_tokens, totals.total_tokens), (42, 8, 50))
        self.assertEqual(totals.reported_usd, Decimal("0.00042"))
        self.assertEqual(totals.estimated_usd, Decimal("0.03"))
        self.assertEqual(totals.unpriced, 0)
        self.assertNotIn(b"Private", (moved / DATABASE).read_bytes())
        self.assertFalse((self.root / DATABASE).exists())

    def test_concurrent_requests_and_unknown_prices(self):
        """Independent writers must retain every request even when Venice omits an identifier."""
        def record(index):
            budget = ProjectBudget(self.root, f"Editor {index % 2}")
            budget.record(Mock(headers={}), "chat/completions", "text",
                          data={"usage": {"prompt_tokens": 2, "completion_tokens": 1}})

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(record, range(24)))
        totals = summarize(read_budget(self.root))
        self.assertEqual((totals.requests, totals.total_tokens, totals.unpriced), (24, 72, 24))

    def test_estimates_and_reported_currency(self):
        """Separate DIEM, zero-dollar reports, per-variant charges and speech chunks."""
        budget = ProjectBudget(self.root, "Editor")
        response = Mock(headers={})
        budget.record(response, "chat/completions", "chat", data={"cost": {"usd": 0, "diem": 0.25}},
                      estimate=1)
        budget.image(response, "image/generate", {"model": "one", "variants": 3}, {"generation": {"usd": 0.02}})
        budget.image(response, "image/multi-edit", {"modelId": "two", "images": ["a", "b"]},
                     {"inpaint": {"usd": 0.1}, "inputImages": {"included": 1, "additional": {"usd": 0.01}}})
        with patch("modules.venice_budget._price", return_value={"input": {"usd": 3.5}}):
            budget.speech(response, "voice", 1000)
        totals = summarize(read_budget(self.root))
        self.assertEqual(totals.diem, Decimal("0.25"))
        self.assertEqual(totals.reported_usd, 0)
        self.assertEqual(totals.estimated_usd, Decimal("0.1735"))
        self.assertEqual(totals.unpriced, 0)
