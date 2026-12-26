#!/usr/bin/env python3
"""Export the two Markdown manuals as editable Word documents using Pandoc."""

import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


DOCS = Path(__file__).resolve().parent
MANUALS = {"creator": "Creator User Manual", "programming": "Programming User Manual"}
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"


def format_styles(data):
    """Size the cover title, body text and code, and start each chapter on a new page."""
    styles = ET.fromstring(data)
    sizes = {"Title": 56, "BodyText": 21, "Compact": 21, "SourceCode": 17, "VerbatimChar": 17}
    for style in styles.findall(WORD + "style"):
        identifier = style.get(WORD + "styleId")
        if identifier == "Heading1":
            paragraph = style.find(WORD + "pPr")
            paragraph.insert(1, ET.Element(WORD + "pageBreakBefore"))
        if identifier not in sizes:
            continue
        properties = style.find(WORD + "rPr")
        if properties is None:
            properties = ET.SubElement(style, WORD + "rPr")
        size = properties.find(WORD + "sz")
        if size is None:
            size = ET.SubElement(properties, WORD + "sz")
        size.set(WORD + "val", str(sizes[identifier]))
        if identifier in ("SourceCode", "VerbatimChar"):
            fonts = properties.find(WORD + "rFonts")
            if fonts is None:
                fonts = ET.Element(WORD + "rFonts")
                properties.insert(0, fonts)
            fonts.set(WORD + "ascii", "Liberation Mono")
            fonts.set(WORD + "hAnsi", "Liberation Mono")
    return ET.tostring(styles, encoding="utf-8")


def options(description):
    """Parse the common manual selector and output directory."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("manual", choices=["all", *MANUALS], nargs="?", default="all")
    parser.add_argument("-o", "--output-dir", type=Path, default=DOCS.parent / "dist" / "manuals")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    names = list(MANUALS.values()) if args.manual == "all" else [MANUALS[args.manual]]
    return names, args.output_dir.resolve()


def reference_document(directory):
    """Adapt Pandoc's installed Word template to the manuals' page and type sizes."""
    template = directory / "reference.docx"
    data = subprocess.check_output(["pandoc", "--print-default-data-file=reference.docx"])
    template.write_bytes(data)
    reference = directory / "manual.docx"
    ET.register_namespace("w", WORD[1:-1])
    ET.register_namespace("r", RELATIONSHIPS)
    ET.register_namespace("", PACKAGE_RELATIONSHIPS)
    with ZipFile(template) as original, ZipFile(reference, "w", ZIP_DEFLATED) as book:
        # Pandoc carries footer relationships and section settings into the output.
        book.writestr("word/footer1.xml", f"""<w:ftr xmlns:w="{WORD[1:-1]}">
          <w:p><w:pPr><w:jc w:val="right"/></w:pPr>
          <w:fldSimple w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p>
        </w:ftr>""")
        for name in original.namelist():
            data = original.read(name)
            if name == "word/styles.xml":
                data = format_styles(data)
            elif name == "word/_rels/document.xml.rels":
                relationships = ET.fromstring(data)
                ET.SubElement(relationships, f"{{{PACKAGE_RELATIONSHIPS}}}Relationship", {
                    "Type": RELATIONSHIPS + "/footer", "Id": "manualFooter", "Target": "footer1.xml"
                })
                data = ET.tostring(relationships, encoding="utf-8")
            elif name == "word/document.xml":
                document = ET.fromstring(data)
                section = document.find(".//" + WORD + "sectPr")
                section.clear()
                ET.SubElement(section, WORD + "footerReference", {
                    WORD + "type": "default", "{" + RELATIONSHIPS + "}id": "manualFooter"
                })
                ET.SubElement(section, WORD + "pgSz", {WORD + "w": "12240", WORD + "h": "15840"})
                ET.SubElement(section, WORD + "pgMar", {
                    **{WORD + side: "1152" for side in ("top", "bottom", "left", "right")},
                    WORD + "footer": "600",
                })
                data = ET.tostring(document, encoding="utf-8")
            book.writestr(name, data)
    return reference


def export_docx(name, destination):
    """Build one manual beside its destination and publish it after successful conversion."""
    with TemporaryDirectory(dir=destination.parent) as work:
        directory = Path(work)
        output = directory / destination.name
        subprocess.run([
            "pandoc", "--from=markdown+gfm_auto_identifiers", "--to=docx",
            "--fail-if-warnings", "--resource-path=.", "--lua-filter=manuals.lua",
            f"--reference-doc={reference_document(directory)}",
            f"--metadata=title:{name}", "--output", str(output), f"{name}.md",
        ], cwd=DOCS, check=True)
        output.replace(destination)


def main():
    """Export one manual or both, printing the paths of completed files."""
    names, output = options(__doc__)
    if not shutil.which("pandoc"):
        raise SystemExit("Install Pandoc 2.9 or later and put pandoc on PATH.")
    for name in names:
        destination = output / f"{name}.docx"
        export_docx(name, destination)
        print(destination)


if __name__ == "__main__":
    main()
