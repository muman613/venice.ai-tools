"""Markdown-to-HTML conversion adapted from text-analysis-tool."""

from html import escape


HTML_STYLE = """
body {
    color: #202124;
    font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
    line-height: 1.6;
    margin: 2rem auto;
    max-width: 900px;
    padding: 0 1.25rem;
}
pre { background: #f3f4f6; border-radius: 6px; overflow-x: auto; padding: 1rem; }
code { background: #f3f4f6; border-radius: 3px; padding: 0.1rem 0.25rem; }
pre code { padding: 0; }
blockquote { border-left: 4px solid #9ca3af; color: #4b5563; margin-left: 0; padding-left: 1rem; }
table { border-collapse: collapse; }
th, td { border: 1px solid #d1d5db; padding: 0.4rem 0.65rem; text-align: left; }
img { max-width: 100%; }
""".strip()


def markdown_body(markdown_text):
    """Convert Markdown to an HTML fragment using the suite’s shared extensions."""
    import markdown

    return markdown.markdown(
        markdown_text,
        extensions=["extra", "sane_lists"],
        output_format="html5",
    )


def markdown_to_html(markdown_text, title="Document"):
    """Render Markdown text as a complete, standalone HTML document."""
    body = markdown_body(markdown_text)
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{escape(title)}</title>\n<style>\n{HTML_STYLE}\n</style>\n"
        f"</head>\n<body>\n{body}\n</body>\n</html>\n"
    )
