"""Store a portable Illustrated Story draft, original Markdown inputs and images."""

from contextlib import contextmanager
import json
from pathlib import Path
import re
from urllib.parse import quote, unquote, urlsplit

from bs4 import BeautifulSoup
from PySide6.QtCore import QIODevice, QLockFile, QSaveFile

from modules.document_queue import RESOURCE_FOLDERS, find_project_document, project_creation, write_new_file
from modules.illustrated_story import image_markdown
from modules.markdown_converter import markdown_body
from modules.video_project import project_asset


PROJECT_FILE = "project.venice-illustrated-story-project.json"
PROJECT_TYPE = "venice-illustrated-story"


def _write_file(path, data):
    output = QSaveFile(str(path))
    if not output.open(QIODevice.WriteOnly) or output.write(data) != len(data) or not output.commit():
        raise OSError(output.errorString())


def _image_links(text):
    document = BeautifulSoup(markdown_body(text), "html.parser")
    return [tag["src"] for tag in document.find_all("img", src=True)]


def _rewrite_links(text, replacements):
    # Preserve Markdown formatting, titles and layout attributes. Match only image
    # destinations and reference definitions, then check the rendered links.
    pattern = r'(!\[[^\n]*?\]\(\s*<?|^\s*\[[^\n]+?\]:\s*<?|<img\b[^>]*?\bsrc=["\'])'
    for original, target in replacements.items():
        if original != target:
            text = re.sub(pattern + re.escape(original) + r'(?=[>\s)"\'])',
                          lambda match: match[1] + target, text, flags=re.MULTILINE)
    return text


class IllustratedStoryProject:
    """Manage the editable draft and the original resources in a named story folder."""

    def __init__(self, root, name, *, version=3):
        self.root = root
        self.name = name
        self.version = version
        self._manifest = PROJECT_FILE if version == 1 else f"{name}.json"
        self.inputs = []
        self.images = []
        self._snapshot = None
        self._draft = b""

    @property
    def file(self):
        """Return the project JSON path."""
        return self.root / self._manifest

    @property
    def _text_folder(self):
        return {1: "input", 2: "text", 3: "markdown"}[self.version]

    @property
    def draft(self):
        """Return the working Markdown path."""
        return self.root / self._text_folder / f"{self.name}.md"

    @property
    def output_dir(self):
        """Return the default PDF directory for this project's layout."""
        return self.root / {1: "input", 2: "output", 3: "text"}[self.version]

    @classmethod
    def create(cls, parent, name):
        """Create a project folder, empty working Markdown and manifest."""
        with project_creation(parent, name, filename=PROJECT_FILE,
                              matches=lambda data: data.get("project_type") == PROJECT_TYPE) as root:
            project = cls(root, root.name)
            # Older Image Generator projects can already own the plain name.json.
            if project.file.exists() or project.file.is_symlink():
                project._manifest = PROJECT_FILE
            write_new_file(project.draft, b"")
            try:
                project._save_manifest(new=True)
            except BaseException:
                project.draft.unlink(missing_ok=True)
                raise
            return project

    @classmethod
    def load(cls, directory):
        """Reopen a project using only paths inside the selected directory."""
        root = Path(directory).resolve(strict=True)
        manifest = root / PROJECT_FILE
        if not manifest.exists() and not manifest.is_symlink():
            # A moved story can share its folder with other apps' manifests.
            manifest = find_project_document(root, lambda data: data.get("project_type") == PROJECT_TYPE)
            if manifest is None:
                raise ValueError("Choose an Illustrated Story project directory.")
        if manifest.is_symlink():
            raise ValueError("The project manifest must be a local file.")
        snapshot = manifest.read_bytes()
        data = json.loads(snapshot)
        if (not isinstance(data, dict) or data.get("project_type") != PROJECT_TYPE
                or data.get("version") not in (1, 2, 3)):
            raise ValueError("Choose an Illustrated Story project directory.")
        name = data.get("name")
        if (not isinstance(name, str) or not name.strip() or not name.isprintable()
                or name in (".", "..") or "/" in name or "\\" in name):
            raise ValueError("Invalid project name.")
        project = cls(root, name, version=data["version"])
        if manifest.name == PROJECT_FILE:
            project._manifest = PROJECT_FILE
        if manifest != project.file:
            raise ValueError("Invalid Illustrated Story manifest name.")
        if data.get("draft") != project.draft.relative_to(root).as_posix():
            raise ValueError("Invalid working Markdown path.")
        for folder, field in ((project._text_folder, "inputs"), ("images", "images")):
            paths = data.get(field)
            if not isinstance(paths, list) or any(
                    not isinstance(path, str) or Path(path).parent != Path(folder)
                    or Path(path).name in ("", ".", "..") or "\\" in path for path in paths):
                raise ValueError(f"Invalid project {field}.")
            setattr(project, field, paths)
        project._check_paths()
        project._snapshot = snapshot
        project._draft = project.draft.read_bytes()
        project._draft.decode("utf-8-sig")
        return project

    def _check_paths(self):
        # Older layouts retain their original paths when reopened and saved.
        folders = {
            1: ("input", "images"),
            2: ("text", "images", "videos", "audio", "output"),
            3: RESOURCE_FOLDERS,
        }[self.version]
        for folder in folders:
            path = self.root / folder
            if path.is_symlink() or not path.is_dir():
                raise ValueError(f"Invalid project folder: {path}")
        if self.file.is_symlink() or self.draft.is_symlink():
            raise ValueError("Project files must be local files.")
        for relative in self.inputs + self.images:
            path = self.root / relative
            if path.is_symlink() or not path.is_file() or path == self.draft:
                raise ValueError(f"Invalid or missing project resource: {relative}")

    def _save_manifest(self, *, new=False):
        payload = {
            "project_type": PROJECT_TYPE, "version": self.version, "name": self.name,
            "draft": self.draft.relative_to(self.root).as_posix(),
            "inputs": self.inputs, "images": self.images,
        }
        data = json.dumps(payload, indent=2).encode("utf-8")
        if new:
            write_new_file(self.file, data)
        else:
            _write_file(self.file, data)
        self._snapshot = data

    @contextmanager
    def _editing(self):
        lock = QLockFile(str(self.root / ".illustrated-story.lock"))
        if not lock.tryLock(3000):
            raise OSError("Another window is updating this project.")
        try:
            self._check_paths()
            if self.file.read_bytes() != self._snapshot or self.draft.read_bytes() != self._draft:
                raise OSError("The project changed on disk. Reopen it before saving.")
            yield
        finally:
            lock.unlock()

    def _save_draft(self, text):
        data = text.encode("utf-8")
        _write_file(self.draft, data)
        self._draft = data

    def save(self, text):
        """Save the editor contents to the project's working Markdown file."""
        with self._editing():
            self._save_draft(text)

    def _install(self, source, folder, installed):
        source = Path(source).absolute()
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Choose a local file: {source}")
        source = source.resolve(strict=True)
        directory = self.root / folder
        if source == self.draft or source == self.file:
            raise ValueError("The working story and manifest cannot be imported.")
        if source.parent == directory:
            return source
        if source.is_relative_to(self.root):
            raise ValueError(f"Choose a file outside the project or in {folder}/.")
        destination = project_asset(self.root, source, folder, reuse=False)
        installed[source] = destination
        return destination

    @contextmanager
    def _importing(self):
        # Roll back only the copies created by this import.
        with self._editing():
            installed = {}
            inputs, images = self.inputs.copy(), self.images.copy()
            old_draft = self._draft
            try:
                yield installed
                self._save_manifest()
            except Exception:
                self.inputs, self.images = inputs, images
                if self._draft != old_draft:
                    _write_file(self.draft, old_draft)
                    self._draft = old_draft
                for destination in installed.values():
                    destination.unlink(missing_ok=True)
                raise

    def _image(self, source, installed):
        path = Path(source).resolve(strict=True)
        destination = installed.get(path)
        if destination is None:
            destination = self._install(source, "images", installed)
        relative = destination.relative_to(self.root).as_posix()
        if relative not in self.images:
            self.images.append(relative)
        return destination

    def add_image(self, source, **layout):
        """Copy an image into images/ and return its working Markdown reference."""
        with self._importing() as installed:
            image = self._image(source, installed)
            return image_markdown(self.draft, image, **layout)

    def import_markdown(self, source, text):
        """Archive a Markdown input and append its contents to the current draft.

        Copy linked local images into images/ and update only the working copy.
        """
        source = Path(source).absolute()
        if source.suffix.lower() not in (".md", ".markdown"):
            raise ValueError("Choose a Markdown file.")
        with self._importing() as installed:
            archive = self._install(source, self._text_folder, installed)
            relative = archive.relative_to(self.root).as_posix()
            if relative in self.inputs:
                raise ValueError("This Markdown file is already in the project.")
            self.inputs.append(relative)
            imported = archive.read_text(encoding="utf-8-sig")
            links = _image_links(imported)
            replacements = {}
            for link in dict.fromkeys(links):
                url = urlsplit(link)
                if url.scheme or url.netloc or not url.path:
                    raise ValueError(f"Choose a local image: {link}")
                image = self._image(source.parent / unquote(url.path), installed)
                image_markdown(self.draft, image)
                replacements[link] = "../images/" + quote(image.name)
            imported = _rewrite_links(imported, replacements)
            if _image_links(imported) != [replacements[link] for link in links]:
                raise ValueError("Unable to update the image paths in this Markdown file.")
            draft = text + ("\n\n" if text and imported else "") + imported
            self._save_draft(draft)
            return draft
