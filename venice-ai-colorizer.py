#!/usr/bin/env python3
"""Launch the offline Venice AI Text Colorizer desktop application."""

import sys

from PySide6.QtWidgets import QApplication

from modules.colorizer_gui import ColorizerWindow


def main():
    """Run the desktop event loop and return its exit status."""
    app = QApplication(sys.argv)
    window = ColorizerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
