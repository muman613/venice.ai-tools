"""Verify the reference API contract and local pronunciation matches offline."""

import unittest
from unittest.mock import Mock, patch

import requests

from modules.word_lookup import homophones, lookup_reference


class WordLookupTests(unittest.TestCase):
    """Exercise independent keys, spelling suggestions and safe failure messages."""

    @patch("modules.word_lookup.requests.get")
    def test_suggestions_and_missing_key(self, get):
        """Send only configured requests and encode a phrase as a single path segment."""
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = ["sea lion", "seal"]
        result = lookup_reference("sea/lion", "collegiate", "fixture")
        self.assertEqual(result.suggestions, ("sea lion", "seal"))
        self.assertTrue(get.call_args.args[0].endswith("/collegiate/json/sea%2Flion"))
        self.assertTrue(lookup_reference("sea", "thesaurus", "").error)
        self.assertEqual(get.call_count, 1)

    @patch("modules.word_lookup.requests.get")
    def test_errors_hide_keys(self, get):
        """Keep request URLs and malformed response text out of error messages."""
        get.side_effect = requests.Timeout("key=fixture")
        self.assertNotIn("fixture", lookup_reference("sea", "collegiate", "fixture").error)
        get.side_effect = None
        get.return_value = Mock(status_code=200)
        get.return_value.json.side_effect = ValueError("fixture")
        result = lookup_reference("sea", "thesaurus", "fixture")
        self.assertTrue(result.error)
        self.assertNotIn("fixture", result.error)

    def test_homophones(self):
        """Match a different spelling, excluding the original and unknown phrases."""
        self.assertIn("see", homophones("Sea"))
        self.assertNotIn("sea", homophones("Sea"))
        self.assertEqual(homophones("a long unknown phrase"), ())
