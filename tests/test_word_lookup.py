"""Verify the reference API contract and local pronunciation matches offline."""

import unittest
from unittest.mock import Mock, patch

import requests

from modules.word_lookup import homophones, lookup_free_dictionary, lookup_reference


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

    @patch("modules.word_lookup.requests.get")
    def test_free_dictionary_groups(self, get):
        """Keep separate entries and distinguish sense synonyms from broader alternatives."""
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = [
            {"word": "lead", "phonetic": "/lɛd/", "meanings": [
                {"partOfSpeech": "noun", "definitions": [{"definition": "A metal."}]},
            ]},
            {"word": "lead", "phonetics": [{"text": "/liːd/"}], "meanings": [
                {"partOfSpeech": "verb", "definitions": [
                    {"definition": "To go first."},
                    {"definition": "To show the way.", "synonyms": ["guide"]},
                ], "synonyms": ["guide", "direct"]},
                {"partOfSpeech": "noun", "definitions": [{"definition": "A clue."}]},
            ], "sourceUrls": ["https://en.wiktionary.org/wiki/lead", "file:///unsafe"],
             "license": {"name": "CC BY-SA 3.0", "url": "https://creativecommons.org/licenses/by-sa/3.0"}},
        ]
        result = lookup_free_dictionary(" Lead ")
        self.assertEqual(get.call_args.args[0], "https://api.dictionaryapi.dev/api/v2/entries/en/lead")
        self.assertIsNone(get.call_args.kwargs["params"])
        self.assertEqual([entry.source_entry for entry in result.entries], [1, 2, 2])
        self.assertEqual(result.entries[1].phonetic, "/liːd/")
        self.assertEqual(result.entries[1].synonyms, ((), ("guide",)))
        self.assertEqual(result.entries[1].part_synonyms, ("direct",))
        self.assertEqual(result.source_urls, ("https://en.wiktionary.org/wiki/lead",))
        self.assertEqual(result.license_name, "CC BY-SA 3.0")

    @patch("modules.word_lookup.requests.get")
    def test_free_dictionary_errors(self, get):
        """Give unauthenticated lookups their own missing-word and service errors."""
        get.return_value = Mock(status_code=404)
        self.assertIn("No definitions", lookup_free_dictionary("unknown").error)
        get.return_value.status_code = 200
        get.return_value.json.return_value = [{"word": "unknown"}]
        self.assertIn("Unexpected response", lookup_free_dictionary("unknown").error)
        get.side_effect = requests.Timeout()
        self.assertIn("Free Dictionary API", lookup_free_dictionary("unknown").error)

    def test_homophones(self):
        """Match a different spelling, excluding the original and unknown phrases."""
        self.assertIn("see", homophones("Sea"))
        self.assertNotIn("sea", homophones("Sea"))
        self.assertEqual(homophones("a long unknown phrase"), ())
