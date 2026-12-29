"""Share document discovery, project paths and output allocation across batch tools."""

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


def create_project_root(parent, name):
    """Create a new named project with its standard resource directories."""
    name = name.strip()
    if not name or not name.isprintable() or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError("Enter a project name without directory separators.")
    root = Path(parent).resolve(strict=True) / name
    root.mkdir()
    try:
        for folder in RESOURCE_FOLDERS:
            (root / folder).mkdir()
    except OSError:
        remove_empty_project(root)
        raise
    return root


def remove_empty_project(root):
    """Roll back an unfinished project without deleting any populated folders."""
    for folder in RESOURCE_FOLDERS:
        path = root / folder
        if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
            path.rmdir()
    if not any(root.iterdir()):
        root.rmdir()


def create_project(project_class, parent, name, directory, filename, *, copy_sources=False):
    """Create the project folder, output directory and initial manifest together."""
    root = create_project_root(parent, name)
    project = project_class(root / directory)
    if copy_sources:
        project.source_root = root
    try:
        project.output_dir.mkdir(exist_ok=True)
        project.save(root / filename)
    except (OSError, ValueError):
        if project.output_dir.is_dir():
            project.output_dir.rmdir()
        remove_empty_project(root)
        raise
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


def add_documents(project, files, extension, make_job, *, exclude_output=False):
    """Append distinct documents with stable, collision-free output names."""
    sources = _sources(project)
    excluded = project.output_dir.resolve() if exclude_output or project.source_root else None
    added = []
    for filename in files:
        source = Path(filename).resolve(strict=True)
        if excluded and source.is_relative_to(excluded):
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
        if project.source_root and not source.is_relative_to(project.source_root):
            from modules.video_project import project_asset

            origin = source
            folder = document_folder(origin, html_reports=exclude_output)
            source = project_asset(project.source_root, origin, folder, reuse=False)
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
