"""Story Writer's modeless dictionary, thesaurus and homonym lookup window."""

from html import escape
from pathlib import Path
from urllib.parse import quote, unquote

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTabWidget, QTextBrowser, QVBoxLayout,
)

from modules.qt_worker import RequestWorker
from modules.word_lookup import homophones, lookup_reference, reference_key


def _links(words):
    return ", ".join(f'<a href="word:{quote(word, safe="")}">{escape(word)}</a>' for word in words)


def _entry_html(entry, synonyms=False):
    number = f" <sup>{entry.number}</sup>" if entry.number else ""
    heading = f"<h3>{escape(entry.word)}{number} <i>{escape(entry.part)}</i></h3>"
    if not synonyms and entry.definitions:
        return heading + "".join(f"<p>{escape(text)}</p>" for text in entry.definitions)
    if not synonyms:
        return ""
    senses = []
    for index, group in enumerate(entry.synonyms):
        if group:
            meaning = entry.definitions[index] if index < len(entry.definitions) else ""
            senses.append(f"<p>{escape(meaning)}<br>{_links(group)}</p>")
    return heading + "".join(senses) if senses else ""


def _reference_html(result, synonyms=False):
    if result.error:
        return escape(result.error)
    if result.suggestions:
        return f"<p>Did you mean {_links(result.suggestions)}?</p>"
    entries = "".join(_entry_html(entry, synonyms) for entry in result.entries)
    return entries or ("No synonyms found." if synonyms else "No definitions found.")


class WordLookupDialog(QDialog):
    """Keep keys in memory for the window lifetime and run lookups off the GUI thread."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Dictionary & Thesaurus")
        self.resize(640, 540)
        self.worker = None
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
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
        layout.addLayout(header)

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
        self.status = QLabel("Enter either key or both. Keys entered here last for this session.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        self.definitions = self._add_tab("Definitions")
        self.synonyms = self._add_tab("Synonyms")
        self.homonyms = self._add_tab("Homonyms")
        layout.addWidget(self.tabs)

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
        """Look up the current term with either or both configured keys."""
        if self.worker:
            return
        word = self.term.text().strip()
        if not word:
            self.status.setText("Enter a word or phrase.")
            return
        dictionary = self.dictionary_key.text().strip()
        thesaurus = self.thesaurus_key.text().strip()
        if not dictionary and not thesaurus:
            self.status.setText("Enter a Dictionary or Thesaurus key to look up this word.")
            return
        self.status.setText(f"Looking up {word}…")
        for browser in (self.definitions, self.synonyms, self.homonyms):
            browser.clear()
        self._enable_inputs(False)

        def fetch():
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
        for widget in (self.term, self.dictionary_key, self.thesaurus_key, self.button):
            widget.setEnabled(enabled)

    def _display(self, results):
        dictionary, thesaurus, sounds = results
        self.definitions.setHtml(_reference_html(dictionary))
        self.synonyms.setHtml(_reference_html(thesaurus, synonyms=True))
        entries = dictionary.entries or thesaurus.entries
        numbered = [entry for entry in entries if entry.number]
        homographs = "".join(_entry_html(entry) for entry in numbered)
        self.homonyms.setHtml(
            "<h3>Homographs · Same spelling</h3>"
            + (homographs or "No numbered homographs found.")
            + "<h3>Homophones · Same pronunciation</h3>"
            + (_links(sounds) or "No matching pronunciations found.")
            + "<p><i>Carnegie Mellon Pronouncing Dictionary · American English</i></p>"
        )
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
