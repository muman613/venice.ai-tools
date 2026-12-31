"""In-memory dictionary highlighting adapted from text-analysis-tool."""

import html
import json
from bisect import bisect_left
from pathlib import Path
import re

from modules.html_text_extractor import extract_text_from_html
from modules.markdown_converter import markdown_to_html


DEFAULT_DICTIONARY = Path(__file__).with_name("sample-patterns.json")


def css_class_name(group_name, index):
    """Build a safe CSS class name for a configured pattern group."""
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", group_name.strip()).strip("-").lower()
    if not slug:
        slug = f"group-{index + 1}"
    if slug[0].isdigit():
        slug = f"group-{slug}"
    return f"match-{slug}-{index}"


def css_bool(value):
    """Convert a JSON style flag to a boolean."""
    return bool(value)


def load_config(config_file):
    """Load a UTF-8 dictionary and compile its highlighting rules."""
    with open(config_file, "r", encoding="utf-8") as f:
        return compile_config(json.load(f))


def pattern_expression(pattern):
    """Return a regex string, escaping the value of a legacy whole-word pattern."""
    if isinstance(pattern, str):
        return pattern
    if isinstance(pattern, dict) and isinstance(pattern.get("value"), str):
        value = pattern["value"]
        if pattern.get("type") == "word" and value:
            return rf"\b{re.escape(value)}\b"
        return value
    raise ValueError("Expected a regex string or a pattern object with a text value.")


def compile_config(config):
    """Validate, compile and length-sort the groups in an in-memory dictionary."""
    groups = config.get("groups") if isinstance(config, dict) else None
    if not isinstance(groups, list) or not groups:
        raise ValueError("Config must contain a non-empty 'groups' list.")

    compiled_groups = []
    for group_index, group in enumerate(groups):
        if not isinstance(group, dict):
            raise ValueError(f"Group {group_index + 1} must be an object.")
        name = group.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"Group {group_index + 1} must have a non-empty name.")

        label = group.get("label", name)
        style = group.get("style", {})
        if not isinstance(label, str) or not isinstance(style, dict):
            raise ValueError(f"Group '{name}' requires a text label and a style object.")
        for key in ("color", "background"):
            color = style.get(key)
            if color and (not isinstance(color, str) or not re.fullmatch(
                    r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?|[a-zA-Z]+", color)):
                raise ValueError(f"Invalid {key} in group '{name}'. Use a hex or named color.")

        patterns = group.get("patterns")
        if not isinstance(patterns, list) or not patterns:
            raise ValueError(f"Group '{name}' must contain a non-empty patterns list.")

        compiled_patterns = []
        for pattern_index, pattern in enumerate(patterns):
            value = pattern_expression(pattern)
            if not isinstance(value, str) or not value:
                raise ValueError(f"Pattern {pattern_index + 1} in group '{name}' must have a value.")

            try:
                regex = re.compile(value, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(
                    f"Invalid regex in group '{name}', pattern {pattern_index + 1}: {exc}"
                ) from exc

            compiled_patterns.append({
                "value": value,
                "label": value,
                "regex": regex,
                "sort_length": len(value),
                "original_index": pattern_index,
            })

        compiled_patterns.sort(key=lambda item: (-item["sort_length"], item["original_index"]))

        compiled_groups.append({
            "name": name,
            "label": label,
            "style": style,
            "class_name": css_class_name(name, group_index),
            "patterns": compiled_patterns,
            "sort_length": max(pattern["sort_length"] for pattern in compiled_patterns),
            "original_index": group_index,
        })

    return sorted(compiled_groups, key=lambda item: (-item["sort_length"], item["original_index"]))


def style_rules(groups):
    """Render CSS rules for configured pattern groups."""
    rules = []
    for group in groups:
        style = group["style"]
        declarations = []
        if style.get("color"):
            declarations.append(f"color: {style['color']};")
        if style.get("background"):
            declarations.append(f"background-color: {style['background']};")
        if css_bool(style.get("bold")):
            declarations.append("font-weight: 700;")
        if css_bool(style.get("italic")):
            declarations.append("font-style: italic;")
        if css_bool(style.get("underline")):
            declarations.append("text-decoration: underline;")
        declarations.append("border-radius: 3px;")
        declarations.append("padding: 0 0.12em;")
        rules.append(f".{group['class_name']} {{ {' '.join(declarations)} }}")
    return "\n        ".join(rules)


def find_matches(text, groups):
    """Find non-overlapping configured matches, preferring longer matches."""
    candidates = []
    order = 0
    for group_index, group in enumerate(groups):
        for pattern_index, pattern in enumerate(group["patterns"]):
            for match in pattern["regex"].finditer(text):
                if match.start() == match.end():
                    continue
                candidates.append({
                    "start": match.start(),
                    "end": match.end(),
                    "text": match.group(0),
                    "group": group,
                    "pattern": pattern,
                    "group_index": group_index,
                    "pattern_index": pattern_index,
                    "match_length": match.end() - match.start(),
                    "order": order,
                })
                order += 1

    candidates.sort(
        key=lambda item: (
            -item["match_length"],
            item["group_index"],
            item["pattern_index"],
            item["start"],
        )
    )

    # Keep accepted ranges in text order. Only adjacent ranges can overlap.
    accepted = []
    starts = []
    for candidate in candidates:
        index = bisect_left(starts, candidate["start"])
        if index and accepted[index - 1]["end"] > candidate["start"]:
            continue
        if index < len(starts) and starts[index] < candidate["end"]:
            continue
        starts.insert(index, candidate["start"])
        accepted.insert(index, candidate)
    return accepted


def highlighted_text(text, matches):
    """Return HTML-escaped text with matched ranges wrapped in span elements."""
    parts = []
    cursor = 0
    for match in matches:
        parts.append(html.escape(text[cursor:match["start"]]))
        class_name = html.escape(match["group"]["class_name"], quote=True)
        matched_text = html.escape(text[match["start"]:match["end"]])
        parts.append(f'<span class="{class_name}">{matched_text}</span>')
        cursor = match["end"]
    parts.append(html.escape(text[cursor:]))
    return "".join(parts)


def frequency_rows(matches):
    """Summarize accepted matches by found text and group."""
    counts = {}
    for match in matches:
        found_text = match["text"]
        key = (
            found_text.lower(),
            match["group"]["name"],
            match["group"]["label"],
        )
        if key not in counts:
            counts[key] = {
                "found_text": found_text,
                "group_name": match["group"]["name"],
                "group_label": match["group"]["label"],
                "count": 0,
            }
        counts[key]["count"] += 1

    return sorted(
        counts.values(),
        key=lambda row: (row["found_text"].lower(), row["group_label"].lower()),
    )


def frequency_table(rows):
    """Render an HTML table for matched text frequencies."""
    if not rows:
        return "<p>No configured words or expressions were matched.</p>"

    body_rows = []
    for row in rows:
        body_rows.append(
            "<tr>"
            f"<td>{html.escape(row['found_text'])}</td>"
            f"<td>{html.escape(row['group_label'])}</td>"
            f"<td>{row['count']}</td>"
            "</tr>"
        )
    return (
        '<table cellpadding="5" cellspacing="0">'
        "<thead><tr><th>Matched Text</th><th>Group</th><th>Count</th></tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table>"
    )


def css_font_family(font_family):
    """Escape a font family for generated CSS."""
    return font_family.replace("\\", "\\\\").replace('"', '\\"')


def colorize_markdown(markdown_text, groups, font_family=None, font_size=None, *, include_frequencies=True):
    """Extract visible Markdown text and return a highlighted report with optional frequencies."""
    # The extractor includes the HTML title, so leave it empty for a story.
    document = markdown_to_html(markdown_text, title="")
    text = extract_text_from_html(document)
    return colorize_text("", text, groups, font_family, font_size, include_frequencies=include_frequencies)


def story_html(markdown_text, *, groups=None, include_frequencies=True, font_family=None, font_size=None):
    """Render a standalone story using the selected groups or the bundled dictionary."""
    if groups is None:
        groups = load_config(DEFAULT_DICTIONARY)
    return colorize_markdown(markdown_text, groups, font_family, font_size,
                             include_frequencies=include_frequencies)["html"]


def colorize_text(title, text, groups, font_family=None, font_size=None, *, include_frequencies=True,
                  background="light"):
    """Build highlighted HTML and return an empty frequency list when counting is disabled."""
    matches = find_matches(text, groups)
    rows = frequency_rows(matches) if include_frequencies else None
    document = render_html(title, text, groups, matches, rows, font_family, font_size, background=background)
    return {
        "html": document,
        "frequency_rows": rows or [],
    }


def render_html(title, text, groups, matches, rows, font_family=None, font_size=None, *, background="light"):
    """Render the report, omitting the frequency section when rows is None."""
    heading = f"<h1>{html.escape(title)}</h1><h2>Highlighted Text</h2>" if title else ""
    frequencies = ""
    if rows is not None:
        frequencies = f"""
        <section aria-labelledby="frequencies-heading">
            <p id="frequencies-heading"><strong>Matched Word Frequencies</strong></p>
            {frequency_table(rows)}
        </section>"""
    body_font_family = (
        f'"{css_font_family(font_family)}", sans-serif'
        if font_family
        else "Helvetica, Arial, sans-serif"
    )
    body_font_size = f"{font_size}pt" if font_size else "18pt"
    text_font_size = f"{font_size}pt" if font_size else "12pt"
    if background == "light":
        foreground, page, border, header = "#1f2933", "#ffffff", "#d8dee4", "#eef1f5"
    elif background == "dark":
        foreground, page, border, header = "#f1f3f4", "#202124", "#51565e", "#34373c"
    else:
        raise ValueError("Choose a light or dark report background.")
    return f"""<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{html.escape(title)}</title>
    <style>
        body {{
            margin: 0;
            font-family: {body_font_family};
            font-size: {body_font_size};
            color: {foreground};
            background: {page};
            line-height: 1.35;
        }}

        main {{
            width: 100%;
            box-sizing: border-box;
            margin: 0;
            padding: 1rem;
        }}

        h2 {{
            font-size: 1.1em;
            margin: 0.8em 0 0.4em;
        }}

        .extracted-text {{
            box-sizing: border-box;
            width: 100%;
            font-family: {body_font_family};
            font-size: {text_font_size};
            white-space: pre-wrap;
            overflow-wrap: anywhere;
            margin: 0;
        }}

        table {{
            width: 100%;
            border-collapse: collapse;
            background: {page};
        }}

        th,
        td {{
            border: 1px solid {border};
            padding: 4px 8px;
            text-align: left;
            vertical-align: top;
        }}

        th {{
            background: {header};
        }}

        {style_rules(groups)}
    </style>
</head>
<body>
    <main>
        {heading}
        <section>
            <pre class="extracted-text">{highlighted_text(text, matches)}</pre>
        </section>

        {frequencies}
    </main>
</body>
</html>
"""
