"""Select MediaMan resources and transfer them through the installed MediaMan CLI."""

import json
import re
import shutil
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from PySide6.QtCore import QProcess, QProcessEnvironment
from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QVBoxLayout


def remote(value):
    """Recognize a MediaMan reference in a field that also accepts local paths."""
    return isinstance(value, str) and value.startswith("mediaman:")


def _reference(server, path, filename):
    """Keep the display filename separate from the stable resource address."""
    return f"mediaman:{server}/{quote(path)}#{quote(filename, safe='')}"


def parse(value, *, output=False):
    """Validate a saved reference and return its origin, resource ID or folder, and filename."""
    parts = urlsplit(value.removeprefix("mediaman:"))
    path = unquote(parts.path).removeprefix("/")
    name = unquote(parts.fragment)
    if (not remote(value) or parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username is not None or parts.query or not name.strip() or not name.isprintable()
            or name in (".", "..") or "/" in name or "\\" in name):
        raise ValueError("Invalid MediaMan reference.")
    if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Use HTTPS for remote MediaMan servers.")
    if output:
        if (not name.lower().endswith(".mp4") or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}",
                                                                 path.partition("/")[0])
                or any(not part or not part.isprintable() or part in (".", "..") or "\\" in part
                       for part in path.split("/"))):
            raise ValueError("Choose a MediaMan folder and an MP4 filename.")
    else:
        if not re.fullmatch(r"v1/resources/[0-9a-f]{32}", path):
            raise ValueError("Invalid MediaMan resource ID.")
        path = path.rsplit("/", 1)[-1]
    return f"{parts.scheme}://{parts.netloc}", path, name


class _Transfer(QDialog):
    """Run one CLI operation while Qt continues processing events and progress updates."""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle("MediaMan")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        self.label = QLabel(title)
        self.label.setWordWrap(True)
        layout.addWidget(self.label)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        layout.addWidget(self.bar)
        self.process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.remove("MEDIAMAN_TOKEN")
        self.process.setProcessEnvironment(environment)
        self.process.readyReadStandardError.connect(self._progress)
        self.process.finished.connect(self.accept)
        self.process.errorOccurred.connect(self._error)
        self.error = ""
        self.partial = b""

    def reject(self):
        """Keep the transfer visible until its result is known."""
        if self.process.state() == QProcess.NotRunning:
            super().reject()

    def _error(self, error):
        if error == QProcess.FailedToStart:
            self.error = self.process.errorString()
            self.done(QDialog.Rejected)

    def _progress(self):
        self.partial += bytes(self.process.readAllStandardError())
        while b"\n" in self.partial:
            line, self.partial = self.partial.split(b"\n", 1)
            match = re.fullmatch(rb"progress (\d+) (\d+)", line.strip())
            if not match:
                self.error = line.decode(errors="replace")
                continue
            done, total = map(int, match.groups())
            if total:
                self.bar.setRange(0, 100)
                self.bar.setValue(min(100, done * 100 // total))
                if done == total:
                    self.label.setText("Waiting for MediaMan to confirm the transfer…")

    def run(self, arguments):
        """Read the CLI result only after the process exits successfully."""
        executable = shutil.which("mediaman") or str(Path.home() / ".local/bin/mediaman")
        self.process.start(executable, arguments)
        result = self.exec()
        self._progress()
        if result != QDialog.Accepted or self.process.exitStatus() != QProcess.NormalExit or self.process.exitCode():
            raise RuntimeError(self.error or "MediaMan could not complete the operation.")
        return bytes(self.process.readAllStandardOutput())


def _run(parent, title, arguments):
    dialog = _Transfer(parent, title)
    try:
        result = dialog.run(arguments)
        return json.loads(result) if result.strip() else None
    finally:
        dialog.deleteLater()


def pick(parent, *, limit=1, filename="", current=""):
    """Open the MediaMan browser for images or an MP4 destination, returning references."""
    output = bool(filename)
    args = ["browser", "--pick", "output" if output else "input"]
    if remote(current):
        server, path, name = parse(current, output=output)
        args.extend(["--url", server])
        if output:
            args.extend(["--location", path])
            filename = name
    if output:
        args.extend(["--filename", filename])
    else:
        args.extend(["--kind", "image", "--limit", str(limit)])
        for suffix in (".png", ".jpg", ".jpeg", ".webp"):
            args.extend(["--extension", suffix])
    try:
        result = _run(parent, "Choose in the MediaMan browser", args)
        if result is None:
            return []
        server = result["server"]
        if output:
            path = "/".join(filter(None, (result["container"], result["folder"])))
            references = [_reference(server, path, result["filename"])]
        else:
            references = [_reference(server, "v1/resources/" + item["id"], item["filename"])
                          for item in result["resources"]]
        if not 1 <= len(references) <= limit:
            raise ValueError("Unexpected number of files.")
        for value in references:
            parse(value, output=output)
        return references
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Invalid MediaMan selection: {exc}") from exc


def download(parent, value, directory):
    """Stage a selected image under a safe local name, reusing it within one job."""
    server, resource_id, filename = parse(value)
    local = directory / (resource_id + Path(filename).suffix)
    if not local.is_file():
        _run(parent, f"Downloading {filename}", [
            "download", "--progress", "--url", server, resource_id, str(local),
        ])
    return str(local)


def upload(parent, destination, source):
    """Publish the staged MP4 and return its permanent reference with the assigned name."""
    server, path, filename = parse(destination, output=True)
    container, _, folder = path.partition("/")
    try:
        receipt = _run(parent, f"Uploading {filename}", [
            "upload", "--progress", "--url", server, "--folder", folder,
            "--filename", filename, container, str(source),
        ])
        result = _reference(server, "v1/resources/" + receipt["id"], receipt["filename"])
        parse(result)
        return result
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("MediaMan did not confirm the upload.") from exc
