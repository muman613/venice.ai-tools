#!/usr/bin/env python3
"""Export the Markdown manuals as PDFs using Pandoc and headless LibreOffice."""

from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from export_docx import export_docx, options


def main():
    """Render fresh Word intermediates in an isolated LibreOffice profile."""
    names, output = options(__doc__)
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if not shutil.which("pandoc") or not office:
        raise SystemExit("Install Pandoc 2.9 or later and LibreOffice Writer and put them on PATH.")
    with TemporaryDirectory(dir=output) as work:
        directory = Path(work)
        for name in names:
            document = directory / f"{name}.docx"
            export_docx(name, document)
            subprocess.run([
                office, f"-env:UserInstallation={(directory / 'profile').as_uri()}",
                "--headless", "--convert-to", "pdf:writer_pdf_Export",
                "--outdir", str(directory), str(document),
            ], check=True)
            pdf = document.with_suffix(".pdf")
            if not pdf.is_file() or not pdf.stat().st_size:
                raise SystemExit(f"LibreOffice failed to export {name}.")
            destination = output / pdf.name
            pdf.replace(destination)
            print(destination)


if __name__ == "__main__":
    main()
