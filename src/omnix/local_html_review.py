"""Read-only, offline review of one explicitly selected workspace HTML file."""

import hashlib
import unicodedata

from .document_intelligence import DocumentExtractor
from .native_browser import _Forms, _Outline, _VisibleText

MAX_HTML_REVIEW_BYTES = 1_000_000
MAX_REVIEW_TEXT = 20_000
MAX_REVIEW_OUTLINE = 100
MAX_REVIEW_CONTROLS = 250


class _OmitFormContent:
    """Exclude form contents, including default textarea and option values."""

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if not self.ignored_tags and tag in {"form", "textarea", "select", "button", "option"}:
            self.ignored_tags.append(tag)
            return
        super().handle_starttag(tag, attrs)


class _ReviewText(_OmitFormContent, _VisibleText):
    pass


class _ReviewOutline(_OmitFormContent, _Outline):
    pass


def _display_text(value: str, limit: int) -> str:
    # Prevent terminal/control and bidirectional formatting from disguising
    # the content in a text-only review.
    return "".join(c for c in value if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cf", "Cs"})[:limit]


def review_local_html(extractor: DocumentExtractor, path: str) -> dict:
    """Return bounded text and structure only. Never execute or fetch content."""
    raw = extractor.read_bytes(path, max_bytes=MAX_HTML_REVIEW_BYTES, html_review=True)
    try:
        document = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("HTML document must be UTF-8") from None
    text, outline, forms = _ReviewText(), _ReviewOutline(), _Forms()
    for parser in (text, outline, forms):
        parser.feed(document)
        parser.close()
    full_text = _display_text("\n".join(text.parts), 100_000)
    labels = [{"type": item["type"], "label": _display_text(item["label"], 300),
               **({"level": item["level"]} if item["type"] == "heading" else {})}
              for item in outline.items[:MAX_REVIEW_OUTLINE]]
    remaining = MAX_REVIEW_CONTROLS
    safe_forms = []
    for form in forms.forms:
        if remaining <= 0:
            break
        controls = form["controls"][:remaining]
        safe_forms.append({"controls": [{"type": control["type"], "required": control["required"],
                                         "disabled": control["disabled"]} for control in controls]})
        remaining -= len(controls)
    return {"source_sha256": hashlib.sha256(raw).hexdigest(), "source_bytes": len(raw),
            "text": full_text[:MAX_REVIEW_TEXT], "text_limited": len(full_text) > MAX_REVIEW_TEXT or text.length >= 100_000,
            "outline": labels, "outline_limited": len(outline.items) >= MAX_REVIEW_OUTLINE,
            "forms": safe_forms, "forms_limited": remaining == 0 or len(forms.forms) >= 50 or
            any(len(form["controls"]) >= 100 for form in forms.forms)}
