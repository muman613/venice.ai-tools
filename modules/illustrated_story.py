"""Prepare local Markdown illustrations and render paginated stories with WeasyPrint."""

from base64 import b64encode
from collections import deque
from io import BytesIO
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote, unquote, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag
from PIL import Image, ImageOps

from modules.colorizer import find_matches, style_rules
from modules.markdown_converter import markdown_body


# Page sizes and margins are in PostScript points.
PAGE_SIZES = {"Letter": (612, 792), "A4": (595, 842)}
MARGIN = 48
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_ALIGNMENTS = {"left", "center", "right"}


def _dimension(value, available):
    if value is None:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)\s*(%|pt|in|mm|cm|px)?", value.strip().lower())
    if not match or not 0 < float(match[1]) < float("inf"):
        raise ValueError(f"Invalid image dimension: {value}")
    units = {"%": available / 100, "pt": 1, "in": 72, "mm": 72 / 25.4, "cm": 72 / 2.54,
             "px": 0.75, None: 0.75}
    return float(match[1]) * units[match[2]]


def image_size(pixels, available, width=None, height=None):
    """Fit pixel dimensions into the requested bounds and printable area, in points."""
    w, h = pixels
    max_width, max_height = available
    target_width = _dimension(width, max_width)
    target_height = _dimension(height, max_height)
    scales = [max_width / w, max_height / h]
    if target_width is not None:
        scales.append(target_width / w)
    if target_height is not None:
        scales.append(target_height / h)
    if width is None and height is None:
        scales.append(0.75)
    scale = min(scales)
    if min(w, h) * scale < 1:
        raise ValueError("The fitted image is smaller than one point.")
    return w * scale, h * scale


def _available(page_size):
    if page_size not in PAGE_SIZES:
        raise ValueError(f"Unsupported page size: {page_size}")
    return tuple(length - 2 * MARGIN for length in PAGE_SIZES[page_size])


def _fit_image(path, available, width, height):
    try:
        with Image.open(path) as picture:
            oriented = ImageOps.exif_transpose(picture)
            return oriented, image_size(oriented.size, available, width, height)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError(f"{path} — {exc}") from exc


def image_markdown(source, image, *, align="center", wrap=False, width=None, height=None, page_size="Letter"):
    """Validate a local image and return its Markdown relative to the story path."""
    if align not in _ALIGNMENTS or (wrap and align == "center"):
        raise ValueError("Choose left or right alignment for wrapping.")
    image = Path(image).absolute()
    _fit_image(image, _available(page_size), width, height)

    try:
        path = Path(os.path.relpath(image, Path(source).absolute().parent)).as_posix()
    except ValueError:
        # A Windows image on another drive has no relative path.
        path = image.as_posix()
    alt = re.sub(r"([\\\[\]])", r"\\\1", image.stem)
    attributes = []
    if width:
        attributes.append(f'width="{width}"')
    if height:
        attributes.append(f'height="{height}"')
    if align != "center":
        attributes.append(f'align="{align}"')
    if wrap:
        attributes.append('wrap="true"')
    suffix = "{" + " ".join(attributes) + "}" if attributes else ""
    return f"![{alt}]({quote(path)}){suffix}"


def _illustration(tag, folder, available):
    source = tag.get("src", "")
    url = urlsplit(source)
    if not url.path or url.scheme or url.netloc:
        raise ValueError(f"Use a local image path: {source}")
    path = folder / unquote(url.path)
    align = tag.get("align", "center").lower()
    wrap = tag.get("wrap", "false").lower()
    if align not in _ALIGNMENTS or wrap not in ("true", "false"):
        raise ValueError(f"Invalid align or wrap attribute: {source}")
    if wrap == "true" and align == "center":
        raise ValueError(f"Choose left or right alignment for wrapping: {source}")
    oriented, (w, h) = _fit_image(path, available, tag.get("width"), tag.get("height"))
    data = BytesIO()
    oriented.convert("RGBA").save(data, format="PNG")
    # Use a single embedded copy so the renderer never needs filesystem or network access.
    encoded = b64encode(data.getvalue()).decode("ascii")
    tag.attrs = {"alt": tag.get("alt", ""), "src": "data:image/png;base64," + encoded}
    tag["class"] = align
    tag["style"] = f"width: {w}pt; height: {h}pt"
    if wrap == "true" and available[0] - w >= 96:
        tag["class"] += " wrap"
    if tag.parent.name == "p" and len(tag.parent.contents) == 1:
        tag.parent.unwrap()


def _colorize_run(document, nodes, groups):
    """Match across inline formatting and apply each range inside its original tags."""
    matches = deque(find_matches("".join(nodes), groups))
    offset = 0
    for node in nodes:
        if not matches:
            break
        end = offset + len(node)
        parts = []
        cursor = 0
        while matches and matches[0]["start"] < end:
            match = matches[0]
            start = max(0, match["start"] - offset)
            cursor_end = min(len(node), match["end"] - offset)
            if start > cursor:
                parts.append(NavigableString(node[cursor:start]))
            span = document.new_tag("span", attrs={"class": match["group"]["class_name"]})
            span.string = node[start:cursor_end]
            parts.append(span)
            cursor = cursor_end
            if match["end"] > end:
                break
            matches.popleft()
        if parts:
            if cursor < len(node):
                parts.append(NavigableString(node[cursor:]))
            node.replace_with(*parts)
        offset = end


def _colorize_story(document, groups):
    """Keep matches within a single block of prose, skipping code and illustration data."""
    inline = {"a", "b", "em", "i", "mark", "s", "span", "strong", "sub", "sup", "u"}
    nodes = []
    # Take a snapshot because replacing text adds new descendants to the tree.
    for item in list(document.descendants):
        if isinstance(item, Tag) and item.name not in inline:
            if nodes:
                _colorize_run(document, nodes, groups)
                nodes.clear()
        elif type(item) is NavigableString and not item.find_parent(["code", "pre"]):
            nodes.append(item)
    if nodes:
        _colorize_run(document, nodes, groups)


def _story_html(source, page_size, text, groups=None):
    available = _available(page_size)
    page = PAGE_SIZES[page_size]
    document = BeautifulSoup(markdown_body(text), "html.parser")
    # Keep story formatting while excluding embedded styles and external resources.
    for tag in document.find_all(["script", "style", "link", "iframe", "object", "embed", "svg"]):
        tag.decompose()
    for tag in document.find_all(True):
        if tag.name == "img":
            _illustration(tag, source.parent, available)
        else:
            align = tag.get("align", "").lower() if tag.name in _HEADINGS else ""
            tag.attrs = {}
            if align in _ALIGNMENTS:
                tag["style"] = f"text-align: {align}"
    if not document.get_text(strip=True) and not document.find("img"):
        raise ValueError("The story contains no text or illustrations.")
    if groups:
        _colorize_story(document, groups)
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
        @page {{ size: {page[0]}pt {page[1]}pt; margin: {MARGIN}pt; }}
        body {{ margin: 0; font: 12pt/1.45 "DejaVu Serif", serif; overflow-wrap: break-word; }}
        h1, h2, h3, h4, h5, h6 {{ break-after: avoid; margin: 0 0 12pt; line-height: 1.2; }}
        p {{ margin: 0 0 10pt; }}
        img {{ display: block; clear: both; margin: 0 auto; }}
        img.left {{ margin-left: 0; }}
        img.right {{ margin-right: 0; }}
        img.wrap {{ margin: 0 12pt 8pt; }}
        img.wrap.left {{ float: left; margin-left: 0; }}
        img.wrap.right {{ float: right; margin-right: 0; }}
        pre {{ white-space: pre-wrap; }}
        hr {{ clear: both; border: 0; margin: 0; break-after: page; }}
        {style_rules(groups) if groups else ""}
        span[class^="match-"] {{ padding: 0; }}
    </style></head><body>{document}</body></html>"""


def render_story(source, output, page_size="Letter", *, markdown_text=None, groups=None):
    """Render a Markdown file or an in-memory draft to PDF, replacing the output on success.

    The source path provides the base directory for relative illustrations in either case.
    Headings accept an optional attribute such as `# Title {align="center"}`.
    Pass compiled dictionary groups to colorize the visible text before page layout.
    """
    from weasyprint import HTML, URLFetcher

    source, output = Path(source).absolute(), Path(output).absolute()
    if source == output:
        raise ValueError("Choose a separate PDF destination.")
    if markdown_text is None:
        markdown_text = source.read_text(encoding="utf-8-sig")
    html = _story_html(source, page_size, markdown_text, groups)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        pdf = Path(directory) / "story.pdf"
        fetcher = URLFetcher(allowed_protocols=("data",), fail_on_errors=True)
        HTML(string=html, url_fetcher=fetcher).write_pdf(pdf)
        pdf.replace(output)
