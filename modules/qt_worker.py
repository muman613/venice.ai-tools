"""Run blocking requests in a Qt worker and return results to the GUI."""

from PySide6.QtCore import QThread, Signal


class RequestWorker(QThread):
    """Run a synchronous operation in a background thread."""

    result_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, operation, parent=None):
        super().__init__(parent)
        self.operation = operation

    def run(self):
        """Execute the operation and signal the result or error to the GUI."""
        try:
            self.result_ready.emit(self.operation())
        except Exception as exc:
            self.failed.emit(str(exc))
