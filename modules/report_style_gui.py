"""Shared Qt controls for the appearance of document previews and reports."""

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSpinBox, QWidget

from modules.report_style import ReportStyle


class ReportStyleControls(QWidget):
    """Select a font, size and light or dark page with a single change notification."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.font_combo = QComboBox()
        self.font_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.font_combo.setMinimumContentsLength(18)
        self.font_combo.addItem("Default")
        for family in QFontDatabase.families():
            self.font_combo.addItem(family, family)
        self.font_size = QSpinBox()
        self.font_size.setRange(0, 144)
        self.font_size.setSpecialValueText("Default")
        self.font_size.setSuffix(" pt")
        self.background_combo = QComboBox()
        self.background_combo.addItem("Light", "light")
        self.background_combo.addItem("Dark", "dark")
        for label, widget in (("Font", self.font_combo), ("Size", self.font_size),
                              ("Background", self.background_combo)):
            caption = QLabel(label)
            caption.setBuddy(widget)
            layout.addWidget(caption)
            layout.addWidget(widget)
        layout.addStretch()
        self.font_combo.currentIndexChanged.connect(self.changed)
        self.font_size.valueChanged.connect(self.changed)
        self.background_combo.currentIndexChanged.connect(self.changed)

    def value(self):
        """Return the selected settings, mapping the two Default choices to None."""
        return ReportStyle(self.font_combo.currentData(), self.font_size.value() or None,
                           self.background_combo.currentData())

    def set_value(self, style):
        """Restore a project's preferences without emitting an edit."""
        with QSignalBlocker(self):
            family = style.font_family
            if family and self.font_combo.findData(family) < 0:
                self.font_combo.addItem(family, family)
            self.font_combo.setCurrentIndex(self.font_combo.findData(family) if family else 0)
            self.font_size.setValue(style.font_size or 0)
            self.background_combo.setCurrentIndex(self.background_combo.findData(style.background))
