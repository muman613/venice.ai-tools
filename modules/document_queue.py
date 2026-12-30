"""Share document discovery, project paths and output allocation across batch tools."""

from contextlib import contextmanager
import json
import os
from pathlib import Path


SOURCE_SUFFIXES = {".txt", ".md", ".html", ".htm"}
RESOURCE_FOLDERS = ("video", "audio", "images", "markdown", "html", "text")


def write_new_file(path, data):
    """Write a new file exclusively, removing a partial file if writing fails."""
    with path.open("xb") as output:
        try:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        except BaseException:
            output.close()
            path.unlink(missing_ok=True)
            raise


def scan_directory(directory, *, exclude=None):
    """Return supported documents in relative path order without following links."""
    root = Path(directory).resolve(strict=True)
    excluded = Path(exclude).resolve() if exclude else None
    files = []

    def report_error(error):
        raise error

    for folder, subfolders, names in os.walk(root, onerror=report_error):
        if excluded and Path(folder).is_relative_to(excluded):
            subfolders.clear()
            continue
        for name in names:
            path = Path(folder) / name
            if path.suffix.lower() in SOURCE_SUFFIXES and not path.is_symlink() and path.is_file():
                files.append(path)
    return sorted(files, key=lambda path: (str(path).casefold(), str(path)))


def add_directory(project, directory, add_files, *, exclude=None):
    """Import a folder and remember its root even if it has no new documents yet."""
    root = Path(directory).resolve(strict=True)
    count = add_files(scan_directory(root, exclude=exclude))
    if root not in project.directories:
        project.directories.append(root)
    return count


def scan_directories(project, *, exclude=None):
    """Find new documents in saved folders, including overlapping trees only once."""
    known = _sources(project)
    files = []
    for root in project.directories:
        for path in scan_directory(root, exclude=exclude):
            if path not in known:
                known.add(path)
                files.append(path)
    return files


def read_directories(data, root):
    """Restore scan roots from a manifest, accepting older projects without roots."""
    directories = data.get("directories", [])
    if not isinstance(directories, list):
        raise ValueError("Invalid project directories.")
    return list(dict.fromkeys(read_path(value, root) for value in directories))


def stored_path(path, root):
    """Store internal paths relative to the project and external paths as absolute."""
    # Paths inside the project move with it. External documents keep their original locations.
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def read_path(value, root):
    """Resolve a stored project path, rejecting invalid paths and relative traversal."""
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError("Invalid project path.")
    path = Path(value)
    if not path.is_absolute() and ".." in path.parts:
        raise ValueError("Relative paths must stay inside the project folder.")
    return root / path


def project_type(data):
    """Identify a suite manifest by its declared type or its legacy document fields."""
    if not isinstance(data, dict):
        return None
    if "project_type" in data:
        return data["project_type"]
    if data.get("format") == "venice-nlve":
        return "venice-nlve"
    if "scenes" in data and ("project_name" in data or "video_model" in data):
        return "venice-video-project"
    if "renders" in data and "model" in data and "output_directory" in data:
        return "venice-video-generator"
    if "tracks" in data and "source" in data and "model" in data:
        return "venice-audio-post-processing"
    if "filename_prefix" in data and "output_dir" in data:
        return "venice-image-generator"
    return None


def project_root(parent, name):
    """Resolve a named project folder without creating it or following a child symlink."""
    name = name.strip()
    if not name or not name.isprintable() or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError("Enter a project name without directory separators.")
    root = Path(parent).expanduser().resolve(strict=True) / name
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError(f"The project folder cannot be used: {root}")
    return root


def check_project_file(path, *, suffix=None, matches=None):
    """Reject an existing manifest, including one whose folder has since been renamed."""
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"Project already exists: {path}. Open it instead.")
    if not path.parent.is_dir():
        return
    if suffix and suffix != ".json":
        for candidate in path.parent.iterdir():
            if candidate.name.endswith(suffix):
                raise FileExistsError(f"Project already exists: {candidate}. Open it instead.")
    if matches:
        existing = find_project_document(path.parent, matches)
        if existing:
            raise FileExistsError(f"Project already exists: {existing}. Open it instead.")


def find_project_document(root, matches):
    """Find a legacy or renamed manifest by its JSON fields, ignoring unrelated files."""
    for candidate in sorted(root.glob("*.json")):
        if candidate.is_symlink() or not candidate.is_file():
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and matches(payload):
            return candidate
    return None


@contextmanager
def project_creation(parent, name, *, filename=None, suffix=None, folders=(), matches=None):
    """Prepare a shared folder and roll back only directories created by this attempt.

    Use a fixed filename or an app-specific suffix to check for a duplicate.
    A JSON predicate can also identify legacy filenames. Callers publish
    their first manifest exclusively.
    """
    root = project_root(parent, name)
    if filename or suffix:
        manifest = filename or (root.name + suffix)
        if Path(manifest).name != manifest:
            raise ValueError("Choose a manifest filename inside the project folder.")
        check_project_file(root / manifest, suffix=suffix, matches=matches)
    created = []
    try:
        for directory in ("", *RESOURCE_FOLDERS, *folders):
            relative = Path(directory)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Project directories must stay inside the project folder.")
            path = root / relative
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError(f"Project directories cannot be symbolic links: {path}")
            try:
                path.mkdir()
            except FileExistsError:
                if not path.is_dir():
                    raise
            else:
                created.append(path)
        yield root
    except BaseException:
        for path in reversed(created):
            # Another app may already be using this directory.
            try:
                path.rmdir()
            except OSError:
                pass
        raise


def create_project_root(parent, name):
    """Create or reuse a named folder and ensure its standard resource directories exist."""
    with project_creation(parent, name) as root:
        return root


def create_project(project_class, parent, name, directory, filename, *, copy_sources=False):
    """Create the app's initial manifest inside a new or shared project folder."""
    with project_creation(parent, name, filename=filename, folders=(directory,)) as root:
        project = project_class(root / directory)
        if copy_sources:
            project.source_root = root
        project.save(root / filename, new=True)
        return project, root / filename


def _sources(project):
    return {path for job in project.jobs for path in (job.source, job.origin) if path}


def document_folder(source, *, html_reports=False):
    """Choose a folder for a local document copy, separating HTML inputs from reports."""
    suffix = Path(source).suffix.lower()
    if suffix == ".md":
        return "markdown"
    if suffix in (".html", ".htm"):
        return "html/sources" if html_reports else "html"
    return "text"


def add_documents(project, files, extension, make_job, *, exclude_output=False, copy_shared_html=False):
    """Append distinct documents, optionally copying shared HTML inputs away from reports."""
    sources = _sources(project)
    excluded = project.output_dir.resolve() if exclude_output or project.source_root else None
    added = []
    for filename in files:
        source = Path(filename).resolve(strict=True)
        if excluded and source.is_relative_to(excluded) and not copy_shared_html:
            continue
        if source in sources or not source.is_file() or source.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        sources.add(source)
        added.append(source)
    if not added:
        return 0
    if project.output_dir is None:
        project.output_dir = added[0].parent
    reserved = {job.output.name.casefold() for job in project.jobs}
    if project.output_dir.is_dir():
        reserved.update(path.name.casefold() for path in project.output_dir.iterdir())
    jobs = []
    for source in added:
        origin = None
        shared = copy_shared_html and source.is_relative_to(project.output_dir)
        if shared or (project.source_root and not source.is_relative_to(project.source_root)):
            from modules.video_project import project_asset

            origin = source
            folder = document_folder(origin, html_reports=exclude_output)
            root = project.output_dir.parent if shared else project.source_root
            source = project_asset(root, origin, folder, reuse=False, copy_local=shared)
        name = f"{source.stem}{extension}"
        number = 2
        while name.casefold() in reserved:
            name = f"{source.stem}-{number}{extension}"
            number += 1
        reserved.add(name.casefold())
        job = make_job(source, project.output_dir / name)
        job.origin = origin
        jobs.append(job)
    project.jobs.extend(jobs)
    return len(jobs)
