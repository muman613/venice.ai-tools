"""Modal group and regex editor adapted from the text-analysis-tool Word List Editor."""

import re

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)

from modules.colorizer import compile_config, find_matches, pattern_expression, render_html
from modules.qt_window import fit_window_to_available_screen


def _group(name):
    return {"name": name, "label": name.replace("_", " ").title(),
            "style": {"color": "#000000", "background": "#ffff99"}, "patterns": []}


class DictionaryEditor(QDialog):
    """Edit a dictionary draft and test individual patterns before committing the changes."""

    def __init__(self, parent, name, comment, config=None):
        super().__init__(parent)
        self.setWindowTitle("Dictionary Editor")
        self.resize(1100, 740)
        self.config = config if config is not None else {"groups": [_group("new_group")]}
        self.groups = self.config["groups"]
        self.name = QLineEdit(name)
        self.comment = QLineEdit(comment)
        self.group_list = QListWidget()
        self.name_edit = QLineEdit()
        self.label_edit = QLineEdit()
        self.color_edit = QLineEdit()
        self.background_edit = QLineEdit()
        self.bold_check = QCheckBox("Bold")
        self.italic_check = QCheckBox("Italic")
        self.underline_check = QCheckBox("Underline")
        self.style_preview = QLabel()
        self.style_preview.setTextFormat(Qt.TextFormat.RichText)
        self.pattern_table = QTableWidget(0, 1)
        self.pattern_table.setHorizontalHeaderLabels(["Regex"])
        self.pattern_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.sample_text = QPlainTextEdit()
        self.sample_text.setPlaceholderText("Enter sample text to test the selected regex.")
        self.regex_preview = QTextBrowser()
        self.regex_results = QLabel()
        self.regex_results.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self._build_layout()
        self.group_list.currentRowChanged.connect(self._select_group)
        for field in (self.name_edit, self.label_edit, self.color_edit, self.background_edit):
            field.textChanged.connect(self._update_group)
        for check in (self.bold_check, self.italic_check, self.underline_check):
            check.toggled.connect(self._update_group)
        self.pattern_table.itemChanged.connect(self._update_pattern)
        self.pattern_table.currentCellChanged.connect(self._test_regex)
        self.sample_text.textChanged.connect(self._test_regex)
        for group in self.groups:
            self.group_list.addItem(group.get("label") or group["name"])
        self.group_list.setCurrentRow(0)
        fit_window_to_available_screen(self, center=True)

    def _build_layout(self):
        layout = QVBoxLayout(self)
        metadata = QFormLayout()
        metadata.addRow("Short name", self.name)
        metadata.addRow("Comment", self.comment)
        layout.addLayout(metadata)

        left = QWidget()
        group_layout = QVBoxLayout(left)
        group_layout.addWidget(QLabel("Groups"))
        group_layout.addWidget(self.group_list)
        group_buttons = QHBoxLayout()
        group_buttons.addWidget(self._button("Add Group", self._add_group))
        group_buttons.addWidget(self._button("Delete Group", self._delete_group))
        group_layout.addLayout(group_buttons)

        self.details = QWidget()
        details = QVBoxLayout(self.details)
        form = QFormLayout()
        form.addRow("Name", self.name_edit)
        form.addRow("Label", self.label_edit)
        for title, field in (("Text Color", self.color_edit), ("Background", self.background_edit)):
            row = QHBoxLayout()
            row.addWidget(field)
            row.addWidget(self._button("Pick", lambda checked=False, target=field: self._pick_color(target)))
            form.addRow(title, row)
        attributes = QHBoxLayout()
        for check in (self.bold_check, self.italic_check, self.underline_check):
            attributes.addWidget(check)
        attributes.addStretch()
        form.addRow("Attributes", attributes)
        form.addRow("Preview", self.style_preview)
        details.addLayout(form)
        details.addWidget(QLabel("Patterns"))
        details.addWidget(self.pattern_table, 1)
        pattern_buttons = QHBoxLayout()
        pattern_buttons.addWidget(self._button("Add Pattern", self._add_pattern))
        pattern_buttons.addWidget(self._button("Delete Pattern", self._delete_pattern))
        pattern_buttons.addWidget(self._button("Test Selected Regex", self._test_regex))
        pattern_buttons.addStretch()
        details.addLayout(pattern_buttons)
        details.addWidget(QLabel("Regex Test"))
        test = QSplitter()
        test.addWidget(self.sample_text)
        test.addWidget(self.regex_preview)
        test.setSizes([400, 400])
        details.addWidget(test, 1)
        details.addWidget(self.regex_results)

        panes = QSplitter()
        panes.addWidget(left)
        panes.addWidget(self.details)
        panes.setSizes([250, 830])
        panes.setChildrenCollapsible(False)
        layout.addWidget(panes, 1)
        layout.addWidget(self.status_label)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.addButton("Validate", QDialogButtonBox.ActionRole).clicked.connect(self._validate)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _button(self, label, handler):
        button = QPushButton(label)
        button.setAutoDefault(False)
        button.clicked.connect(handler)
        return button

    def _select_group(self, row):
        self.details.setEnabled(row >= 0)
        if row < 0:
            self.style_preview.clear()
            self.regex_preview.clear()
            self.regex_results.clear()
            self.pattern_table.setRowCount(0)
            self.name_edit.clear()
            self.label_edit.clear()
            self.color_edit.clear()
            self.background_edit.clear()
            return
        group = self.groups[row]
        style = group.get("style", {})
        with (QSignalBlocker(self.name_edit), QSignalBlocker(self.label_edit), QSignalBlocker(self.color_edit),
              QSignalBlocker(self.background_edit), QSignalBlocker(self.bold_check), QSignalBlocker(self.italic_check),
              QSignalBlocker(self.underline_check), QSignalBlocker(self.pattern_table)):
            self.name_edit.setText(group["name"])
            self.label_edit.setText(group.get("label", group["name"]))
            self.color_edit.setText(style.get("color", ""))
            self.background_edit.setText(style.get("background", ""))
            self.bold_check.setChecked(bool(style.get("bold")))
            self.italic_check.setChecked(bool(style.get("italic")))
            self.underline_check.setChecked(bool(style.get("underline")))
            self.pattern_table.setRowCount(len(group["patterns"]))
            for index, pattern in enumerate(group["patterns"]):
                self.pattern_table.setItem(index, 0, QTableWidgetItem(pattern_expression(pattern)))
            if group["patterns"]:
                self.pattern_table.setCurrentCell(0, 0)
        self._test_regex()

    def _update_group(self):
        index = self.group_list.currentRow()
        if index < 0:
            return
        group = self.groups[index]
        group["name"] = self.name_edit.text().strip()
        group["label"] = self.label_edit.text().strip()
        group.setdefault("style", {}).update(
            color=self.color_edit.text().strip(), background=self.background_edit.text().strip(),
            bold=self.bold_check.isChecked(), italic=self.italic_check.isChecked(),
            underline=self.underline_check.isChecked())
        self.group_list.item(index).setText(group["label"] or group["name"])
        self._test_regex()

    def _pick_color(self, field):
        color = QColorDialog.getColor(QColor(field.text() or "#ffffff"), self)
        if color.isValid():
            field.setText(color.name())

    def _add_group(self):
        name, accepted = QInputDialog.getText(self, "Add Group", "Group name")
        if accepted and name.strip():
            group = _group(name.strip())
            self.groups.append(group)
            self.group_list.addItem(group["label"])
            self.group_list.setCurrentRow(len(self.groups) - 1)

    def _delete_group(self):
        row = self.group_list.currentRow()
        if row < 0 or QMessageBox.question(self, "Delete Group", f"Delete group {self.groups[row]['name']}?",
                                           QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.groups.pop(row)
        with QSignalBlocker(self.group_list):
            self.group_list.takeItem(row)
            self.group_list.setCurrentRow(min(row, len(self.groups) - 1))
        self._select_group(self.group_list.currentRow())

    def _add_pattern(self):
        patterns = self.groups[self.group_list.currentRow()]["patterns"]
        row = len(patterns)
        patterns.append("")
        self.pattern_table.insertRow(row)
        item = QTableWidgetItem("")
        self.pattern_table.setItem(row, 0, item)
        self.pattern_table.setCurrentCell(row, 0)
        self.pattern_table.editItem(item)

    def _delete_pattern(self):
        patterns = self.groups[self.group_list.currentRow()]["patterns"]
        rows = sorted({index.row() for index in self.pattern_table.selectedIndexes()}, reverse=True)
        with QSignalBlocker(self.pattern_table):
            for row in rows:
                patterns.pop(row)
                self.pattern_table.removeRow(row)
        self._test_regex()

    def _update_pattern(self, item):
        self.groups[self.group_list.currentRow()]["patterns"][item.row()] = item.text()
        self._test_regex()

    def _test_regex(self):
        index = self.group_list.currentRow()
        if index < 0:
            return
        group = self.groups[index]
        label = group.get("label") or group["name"] or "Sample"
        self.regex_preview.clear()
        self.regex_results.setToolTip("")
        self.status_label.clear()
        self.style_preview.clear()
        try:
            style = compile_config({"groups": [{**group, "patterns": [re.escape(label)]}]})
            sample = find_matches(label, style)
            self.style_preview.setText(render_html("", label, style, sample, None, font_size=10))
            row = self.pattern_table.currentRow()
            if row < 0 or not self.pattern_table.item(row, 0).text():
                self.regex_results.setText("Select a regex pattern to test.")
                return
            text = self.sample_text.toPlainText()
            selected = compile_config({"groups": [{**group, "patterns": [group["patterns"][row]]}]})
            if not text:
                self.regex_results.setText("Enter sample text to test.")
                return
            matches = find_matches(text, selected)
            self.regex_preview.setHtml(render_html("", text, selected, matches, None, font_size=10))
            self.regex_results.setText(f"Matches: {len(matches)}" if matches else "No matches.")
            self.regex_results.setToolTip("\n".join(
                f"[{match['start']}:{match['end']}] {match['text']}" for match in matches[:100]))
        except (ValueError, OverflowError, RecursionError) as exc:
            self.regex_results.setText(str(exc))

    def _validate(self):
        try:
            groups = compile_config(self.config)
            seen = {}
            for group in groups:
                for pattern in group["patterns"]:
                    key = pattern["value"].casefold()
                    if not key.strip():
                        raise ValueError(f"Enter a pattern in {group['name']}.")
                    if key in seen:
                        raise ValueError(f"Duplicate regex in {seen[key]} and {group['name']}: {pattern['value']}")
                    seen[key] = group["name"]
        except (ValueError, OverflowError, RecursionError) as exc:
            self.status_label.setText(str(exc))
            return False
        self.status_label.setText("All groups and patterns are valid.")
        return True

    def _save(self):
        if self._validate():
            self.accept()
