"""Look up Merriam-Webster entries and match American English pronunciations locally."""

from dataclasses import dataclass
from functools import lru_cache
import os
from urllib.parse import quote

import cmudict
import requests

from modules.venice_credentials import env_file_candidates, read_env_file_value


@dataclass(frozen=True)
class WordEntry:
    """One headword with its part of speech, homograph number and ordered senses."""

    word: str
    part: str
    number: int | None
    definitions: tuple[str, ...]
    synonyms: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class LookupResult:
    """Independent results from each reference, including suggestions and partial failures."""

    entries: tuple[WordEntry, ...] = ()
    suggestions: tuple[str, ...] = ()
    error: str = ""


def reference_key(name):
    """Read a named reference key from the environment or the suite's local env files."""
    key = os.environ.get(name, "").strip()
    if key:
        return key
    for path in env_file_candidates():
        try:
            key = read_env_file_value(path, name)
        except (OSError, UnicodeError):
            continue
        if key:
            return key.strip()
    return ""


def _parse_entries(data):
    if not isinstance(data, list):
        raise ValueError
    if all(isinstance(item, str) for item in data):
        return LookupResult(suggestions=tuple(data))

    entries = []
    for item in data:
        meta = item["meta"]
        word = item.get("hwi", {}).get("hw") or meta["id"].split(":")[0]
        part = item.get("fl", "")
        number = item.get("hom")
        definitions = item.get("shortdef", [])
        synonyms = meta.get("syns", [])
        if not isinstance(word, str) or not isinstance(part, str):
            raise ValueError
        if number is not None and not isinstance(number, int):
            raise ValueError
        if not isinstance(definitions, list) or not all(isinstance(s, str) for s in definitions):
            raise ValueError
        if not isinstance(synonyms, list) or not all(
            isinstance(group, list) and all(isinstance(s, str) for s in group) for group in synonyms
        ):
            raise ValueError
        entries.append(WordEntry(word.replace("*", ""), part, number, tuple(definitions),
                                 tuple(tuple(group) for group in synonyms)))
    return LookupResult(entries=tuple(entries))


def lookup_reference(word, reference, key):
    """Query collegiate or thesaurus and return entries, spelling suggestions or a safe error."""
    if reference not in ("collegiate", "thesaurus"):
        raise ValueError("Unknown reference")
    if not key:
        return LookupResult(error="Enter an API key for this reference and select Look up.")
    term = quote(word.strip(), safe="")
    url = f"https://www.dictionaryapi.com/api/v3/references/{reference}/json/{term}"
    try:
        # The key travels in the query string. Never display URLs or raw request errors.
        response = requests.get(url, params={"key": key}, timeout=(4, 10), allow_redirects=False)
        if response.status_code in (401, 403):
            return LookupResult(error="Check the API key for this reference.")
        if response.status_code == 429:
            return LookupResult(error="Request limit reached. Try again later.")
        if response.status_code != 200:
            return LookupResult(error=f"Service unavailable (HTTP {response.status_code}).")
        return _parse_entries(response.json())
    except (ValueError, TypeError, KeyError, AttributeError):
        return LookupResult(error="Unexpected response. Check the API key for this reference.")
    except requests.RequestException:
        return LookupResult(error="Could not reach Merriam-Webster. Check your connection.")


@lru_cache(maxsize=1)
def _pronunciation_index():
    # Index once, on the worker thread. Preserve stress and alternate pronunciations.
    words = cmudict.dict()
    index = {}
    for spelling, pronunciations in words.items():
        for sounds in pronunciations:
            index.setdefault(tuple(sounds), []).append(spelling)
    return words, index


def homophones(word):
    """Return other spellings with a matching CMU pronunciation, including stress."""
    words, index = _pronunciation_index()
    spelling = word.strip().casefold()
    matches = set()
    for sounds in words.get(spelling, ()):
        matches.update(index[tuple(sounds)])
    matches.discard(spelling)
    return tuple(sorted(matches))
