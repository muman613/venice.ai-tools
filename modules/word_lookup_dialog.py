"""Story Writer's modeless dictionary, thesaurus and homonym lookup window."""

from html import escape
from pathlib import Path
from urllib.parse import quote, unquote

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from modules.qt_worker import RequestWorker
from modules.word_lookup import homophones, lookup_free_dictionary, lookup_reference, reference_key


def _links(words):
    return ", ".join(f'<a href="word:{quote(word, safe="")}">{escape(word)}</a>' for word in words)


def _entry_html(entry, synonyms=False):
    number = f" <sup>{entry.number}</sup>" if entry.number else ""
    heading = f"<h3>{escape(entry.word)}{number} <i>{escape(entry.part)}</i></h3>"
    if entry.source_entry is not None:
        heading = (f"<h3>{escape(entry.word)} · Entry {entry.source_entry} "
                   f"{escape(entry.phonetic)} <i>{escape(entry.part)}</i></h3>")
    if not synonyms and entry.definitions:
        return heading + "".join(f"<p>{escape(text)}</p>" for text in entry.definitions)
    if not synonyms:
        return ""
    senses = []
    for index, group in enumerate(entry.synonyms):
        if group:
            meaning = entry.definitions[index] if index < len(entry.definitions) else ""
            senses.append(f"<p>{escape(meaning)}<br>{_links(group)}</p>")
    if entry.part_synonyms:
        senses.append(f"<p>Other synonyms for this {escape(entry.part)}<br>{_links(entry.part_synonyms)}</p>")
    return heading + "".join(senses) if senses else ""


def _reference_html(result, synonyms=False):
    if result.error:
        return escape(result.error)
    if result.suggestions:
        return f"<p>Did you mean {_links(result.suggestions)}?</p>"
    entries = "".join(_entry_html(entry, synonyms) for entry in result.entries)
    return entries or ("No synonyms found." if synonyms else "No definitions found.")


def _homographs_html(entries):
    numbered = [entry for entry in entries if entry.number]
    if numbered:
        return "".join(_entry_html(entry) for entry in numbered)
    # Free Dictionary groups parts of speech under each source entry. Only
    # distinct entries with the same spelling belong in this comparison.
    groups = {}
    for entry in entries:
        if entry.source_entry is not None:
            groups.setdefault(entry.word.casefold(), set()).add(entry.source_entry)
    matches = [entry for entry in entries if len(groups.get(entry.word.casefold(), ())) > 1]
    if matches:
        return "<p>Separate dictionary entries for the same spelling</p>" + "".join(
            _entry_html(entry) for entry in matches
        )
    return "No separate entries for the same spelling found."


def _attribution_html(result):
    links = [f'<a href="{escape(url)}">Wiktionary</a>' for url in result.source_urls]
    if result.license_url:
        links.append(f'<a href="{escape(result.license_url)}">{escape(result.license_name or "License")}</a>')
    return " · ".join(links)


class WordLookupDialog(QDialog):
    """Keep keys in memory for the window lifetime and run lookups off the GUI thread."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Dictionary & Thesaurus")
        self.resize(640, 540)
        self.worker = None
        layout = QVBoxLayout(self)
        self.source = QComboBox()
        self.source.addItem("Merriam-Webster", "webster")
        self.source.addItem("Free Dictionary API", "free")
        source_row = QFormLayout()
        source_row.addRow("Source", self.source)
        layout.addLayout(source_row)
        self.credentials = QWidget()
        header = QHBoxLayout(self.credentials)
        header.setContentsMargins(0, 0, 0, 0)
        logo = QLabel()
        pixmap = QPixmap(str(Path(__file__).with_name("merriam-webster.png")))
        pixmap.setDevicePixelRatio(2)
        logo.setPixmap(pixmap)
        header.addWidget(logo)
        credentials = QFormLayout()
        self.dictionary_key = self._key_field("MERRIAM_WEBSTER_DICTIONARY_KEY")
        self.thesaurus_key = self._key_field("MERRIAM_WEBSTER_THESAURUS_KEY")
        credentials.addRow("Dictionary key", self.dictionary_key)
        credentials.addRow("Thesaurus key", self.thesaurus_key)
        header.addLayout(credentials, 1)
        layout.addWidget(self.credentials)

        search = QHBoxLayout()
        self.term = QLineEdit()
        self.term.setPlaceholderText("Enter a word or phrase")
        self.term.setMaxLength(100)
        self.button = QPushButton("Look up")
        self.button.setDefault(True)
        self.button.clicked.connect(self.lookup)
        search.addWidget(self.term)
        search.addWidget(self.button)
        layout.addLayout(search)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        self.definitions = self._add_tab("Definitions")
        self.synonyms = self._add_tab("Synonyms")
        self.homonyms = self._add_tab("Homonyms")
        layout.addWidget(self.tabs)
        self.attribution = QLabel()
        self.attribution.setTextFormat(Qt.RichText)
        self.attribution.setOpenExternalLinks(True)
        self.attribution.setWordWrap(True)
        layout.addWidget(self.attribution)
        self.source.currentIndexChanged.connect(self._source_changed)
        self._source_changed()

    def _source_changed(self):
        free = self.source.currentData() == "free"
        self.credentials.setVisible(not free)
        self._clear_results()
        self.tabs.setCurrentWidget(self.definitions)
        self.status.setText("English lookup without an API key." if free else
                            "Enter either key or both. Keys entered here last for this session.")

    def _clear_results(self):
        for browser in (self.definitions, self.synonyms, self.homonyms):
            browser.clear()
        self.attribution.clear()
        self.attribution.hide()

    def _key_field(self, name):
        field = QLineEdit()
        field.setEchoMode(QLineEdit.Password)
        field.setPlaceholderText("Optional")
        field.setText(reference_key(name))
        return field

    def _add_tab(self, label):
        browser = QTextBrowser()
        browser.setOpenLinks(False)
        browser.anchorClicked.connect(self._follow)
        self.tabs.addTab(browser, label)
        return browser

    def _follow(self, url):
        if url.scheme() == "word" and not self.worker:
            self.term.setText(unquote(url.path()))
            self.lookup()

    def open_for(self, word):
        """Prefill the selected word and let the writer confirm the search."""
        if not self.worker:
            self.term.setText(word)
            self.term.selectAll()
        self.show()
        self.raise_()
        self.activateWindow()
        self.term.setFocus()

    def lookup(self):
        """Look up the current term with the selected provider and match homophones locally."""
        if self.worker:
            return
        word = self.term.text().strip()
        if not word:
            self.status.setText("Enter a word or phrase.")
            return
        free = self.source.currentData() == "free"
        if not free:
            dictionary = self.dictionary_key.text().strip()
            thesaurus = self.thesaurus_key.text().strip()
            if not dictionary and not thesaurus:
                self.status.setText("Enter a Dictionary or Thesaurus key to look up this word.")
                return
        self.status.setText(f"Looking up {word}…")
        self._clear_results()
        self._enable_inputs(False)

        def fetch():
            if free:
                result = lookup_free_dictionary(word)
                return result, result, homophones(word)
            return (
                lookup_reference(word, "collegiate", dictionary),
                lookup_reference(word, "thesaurus", thesaurus),
                homophones(word),
            )

        self.worker = RequestWorker(fetch, self)
        self.worker.result_ready.connect(self._display)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.start()

    def _enable_inputs(self, enabled):
        for widget in (self.source, self.term, self.dictionary_key, self.thesaurus_key, self.button):
            widget.setEnabled(enabled)

    def _display(self, results):
        dictionary, thesaurus, sounds = results
        self.definitions.setHtml(_reference_html(dictionary))
        self.synonyms.setHtml(_reference_html(thesaurus, synonyms=True))
        entries = dictionary.entries or thesaurus.entries
        attribution = _attribution_html(dictionary)
        if attribution:
            self.attribution.setText(attribution)
            self.attribution.show()
        self.homonyms.setHtml(
            "<h3>Homographs · Same spelling</h3>"
            + _homographs_html(entries)
            + "<h3>Homophones · Same pronunciation</h3>"
            + (_links(sounds) or "No matching pronunciations found.")
            + "<p><i>Carnegie Mellon Pronouncing Dictionary · American English</i></p>"
        )
        if dictionary.error and thesaurus.error:
            self.status.setText(dictionary.error)
        else:
            self.status.setText(f"Results for {self.term.text().strip()}")
        if dictionary.error and not thesaurus.error:
            self.tabs.setCurrentWidget(self.synonyms)
        elif thesaurus.error and not dictionary.error:
            self.tabs.setCurrentWidget(self.definitions)

    def _failed(self, _message):
        self.status.setText("Lookup failed. Try again.")

    def _finished(self):
        self.worker = None
        self._enable_inputs(True)
