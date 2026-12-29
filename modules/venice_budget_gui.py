"""Display the shared Venice request history for a selected project."""

import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from modules.qt_window import fit_window_to_available_screen
from modules.venice_budget import read_budget, summarize


def _money(value):
    if value is None:
        return "—"
    return f"${value:,.10f}".rstrip("0").rstrip(".") if value else "$0.00"


def _count(value):
    return f"{value:,}" if value is not None else "—"


class BudgetDialog(QDialog):
    """Show project totals and individual requests without contacting Venice."""

    def __init__(self, root, parent=None):
        super().__init__(parent)
        self.root = Path(root)
        self.setWindowTitle(f"Project Budget — {self.root.name}")
        self.resize(1050, 520)
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.summary)
        self.history = QTreeWidget()
        self.history.setRootIsDecorated(False)
        self.history.setAlternatingRowColors(True)
        self.history.setHeaderLabels(["Time (UTC)", "Application", "Request", "Model", "Tokens", "USD", "DIEM", "Cost"])
        self.history.header().setStretchLastSection(False)
        self.history.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(self.history)
        controls = QDialogButtonBox(QDialogButtonBox.Close)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        controls.addButton(refresh, QDialogButtonBox.ActionRole)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        self.refresh()
        fit_window_to_available_screen(self, center=True)

    def refresh(self):
        """Reload the project record, including requests from other running apps."""
        self.history.clear()
        try:
            entries = read_budget(self.root)
        except (OSError, sqlite3.Error) as exc:
            self.summary.setText(f"Cannot read this project’s budget. {exc}")
            return
        if not entries:
            self.summary.setText("No Venice requests recorded for this project yet.")
            return
        totals = summarize(entries)
        self.summary.setText(
            f"{totals.requests:,} requests   ·   {totals.total_tokens:,} reported tokens "
            f"({_count(totals.input_tokens)} input, {_count(totals.output_tokens)} output)\n"
            f"Reported {_money(totals.reported_usd)}   ·   Estimated {_money(totals.estimated_usd)}   ·   "
            f"Combined {_money(totals.reported_usd + totals.estimated_usd)}   ·   "
            f"{totals.diem:f} DIEM   ·   {totals.unpriced} unpriced"
        )
        for entry in entries:
            status = "Estimated" if entry.estimated else "Reported"
            if entry.usd is None and entry.diem is None:
                status = "Unknown"
            row = QTreeWidgetItem([
                entry.timestamp[:19].replace("T", " "), entry.application, entry.endpoint, entry.model,
                _count(entry.total_tokens), _money(entry.usd), str(entry.diem) if entry.diem is not None else "—",
                status,
            ])
            for column in (4, 5, 6):
                row.setTextAlignment(column, Qt.AlignRight | Qt.AlignVCenter)
            row.setToolTip(4, f"Input {_count(entry.input_tokens)} · Output {_count(entry.output_tokens)}")
            if entry.request_id:
                row.setToolTip(2, entry.request_id)
            self.history.addTopLevelItem(row)
