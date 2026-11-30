"""Offline, non-executing inspection of a local HTML document.

This is not browser automation: it performs no network requests, script
execution, form submission, resource loading or access to browser profiles.
"""
from html.parser import HTMLParser
from pathlib import Path

MAX_DOCUMENT_BYTES = 1_000_000
MAX_TEXT_CHARS = 100_000


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ignored_depth = 0
        self.parts: list[str] = []
        self.length = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "template", "noscript"}:
            self.ignored_depth += 1

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "template", "noscript"} and self.ignored_depth:
            self.ignored_depth -= 1

    def handle_data(self, data):
        if self.ignored_depth or self.length >= MAX_TEXT_CHARS:
            return
        text = " ".join(data.split())
        if text:
            text = text[:MAX_TEXT_CHARS - self.length]
            self.parts.append(text)
            self.length += len(text)


def inspect_html(path: Path) -> str:
    """Extract bounded text from UTF-8 HTML without following external links."""
    with path.open("rb") as source:
        raw = source.read(MAX_DOCUMENT_BYTES + 1)
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError("HTML document exceeds size limit")
    parser = _VisibleText()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    return "\n".join(parser.parts) or "No text found."
