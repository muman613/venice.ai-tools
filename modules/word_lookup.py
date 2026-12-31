"""Look up English dictionary entries and match American English pronunciations locally."""

from dataclasses import dataclass
from functools import lru_cache
import os
from urllib.parse import quote, urlsplit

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
    source_entry: int | None = None
    phonetic: str = ""
    part_synonyms: tuple[str, ...] = ()


@dataclass(frozen=True)
class LookupResult:
    """Independent results from each reference, including suggestions and partial failures."""

    entries: tuple[WordEntry, ...] = ()
    suggestions: tuple[str, ...] = ()
    error: str = ""
    source_urls: tuple[str, ...] = ()
    license_name: str = ""
    license_url: str = ""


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


def _strings(values):
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError
    return tuple(values)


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
        definitions = _strings(item.get("shortdef", []))
        synonyms = meta.get("syns", [])
        if not isinstance(word, str) or not isinstance(part, str):
            raise ValueError
        if number is not None and not isinstance(number, int):
            raise ValueError
        if not isinstance(synonyms, list):
            raise ValueError
        entries.append(WordEntry(word.replace("*", ""), part, number, definitions,
                                 tuple(_strings(group) for group in synonyms)))
    return LookupResult(entries=tuple(entries))


def _parse_free_entries(data):
    if not isinstance(data, list) or not data:
        raise ValueError
    entries = []
    sources = []
    license_name = license_url = ""
    for index, item in enumerate(data, 1):
        word = item["word"]
        phonetic = item.get("phonetic") or next(
            (sound["text"] for sound in item.get("phonetics", []) if sound.get("text")), ""
        )
        meanings = item["meanings"]
        if not isinstance(word, str) or not isinstance(phonetic, str) or not isinstance(meanings, list):
            raise ValueError
        for meaning in meanings:
            part = meaning["partOfSpeech"]
            senses = meaning["definitions"]
            if not isinstance(part, str) or not isinstance(senses, list):
                raise ValueError
            definitions = _strings([sense["definition"] for sense in senses])
            synonyms = tuple(_strings(sense.get("synonyms", [])) for sense in senses)
            # A meaning's synonym list can repeat words attached to specific definitions.
            specific = {term.casefold() for group in synonyms for term in group}
            broader = tuple(term for term in _strings(meaning.get("synonyms", []))
                            if term.casefold() not in specific)
            entries.append(WordEntry(word, part, None, definitions, synonyms,
                                     source_entry=index, phonetic=phonetic, part_synonyms=broader))
        for url in _strings(item.get("sourceUrls", [])):
            parsed = urlsplit(url)
            if parsed.scheme == "https" and parsed.netloc == "en.wiktionary.org" and url not in sources:
                sources.append(url)
        license_info = item.get("license", {})
        url = license_info.get("url", "")
        if isinstance(url, str) and url.startswith("https://creativecommons.org/licenses/"):
            license_url = url
            license_name = license_info.get("name", "")
            if not isinstance(license_name, str):
                raise ValueError
    if not entries:
        raise ValueError
    return LookupResult(entries=tuple(entries), source_urls=tuple(sources),
                        license_name=license_name, license_url=license_url)


def lookup_free_dictionary(word):
    """Fetch English definitions, synonyms and separate entries without an API key."""
    term = quote(word.strip().lower(), safe="")
    url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{term}"
    return _request(url, _parse_free_entries, "Free Dictionary API")


def lookup_reference(word, reference, key):
    """Query collegiate or thesaurus and return entries, spelling suggestions or a safe error."""
    if reference not in ("collegiate", "thesaurus"):
        raise ValueError("Unknown reference")
    if not key:
        return LookupResult(error="Enter an API key for this reference and select Look up.")
    term = quote(word.strip(), safe="")
    url = f"https://www.dictionaryapi.com/api/v3/references/{reference}/json/{term}"
    return _request(url, _parse_entries, "Merriam-Webster", key=key)


def _request(url, parse, provider, *, key=None):
    try:
        # The key travels in the query string. Never display URLs or raw request errors.
        params = {"key": key} if key else None
        response = requests.get(url, params=params, timeout=(4, 10), allow_redirects=False)
        if not key and response.status_code == 404:
            return LookupResult(error="No definitions found. Check the spelling or try another word.")
        if key and response.status_code in (401, 403):
            return LookupResult(error="Check the API key for this reference.")
        if response.status_code == 429:
            return LookupResult(error="Request limit reached. Try again later.")
        if response.status_code != 200:
            return LookupResult(error=f"Service unavailable (HTTP {response.status_code}).")
        return parse(response.json())
    except (ValueError, TypeError, KeyError, AttributeError):
        if key:
            return LookupResult(error="Unexpected response. Check the API key for this reference.")
        return LookupResult(error=f"Unexpected response from {provider}.")
    except requests.RequestException:
        return LookupResult(error=f"Could not reach {provider}. Check your connection.")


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
