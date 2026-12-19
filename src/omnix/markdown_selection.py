"""Source-bound, bounded Markdown page selection for local Brain migration."""
import hashlib
import re
from pathlib import Path

from .conversation_migration import (
    MAX_MARKDOWN_IMPORT_BYTES, ConversationImportError, _markdown_import_note,
)
from .document_intelligence import DocumentExtractor

PAGE_CHARACTERS = 8_000
MAX_SELECTION_PAGES = 10


def inspect_markdown_selection(extractor: DocumentExtractor, path: str, source_sha256: str,
                               first_page: int, last_page: int) -> dict:
    """Return the exact note for an inclusive, one-based page range. No writes."""
    if (not isinstance(path, str) or Path(path).suffix.lower() != ".md"
            or not isinstance(source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha256)
            or type(first_page) is not int or type(last_page) is not int
            or not 1 <= first_page <= last_page or last_page - first_page >= MAX_SELECTION_PAGES):
        raise ConversationImportError("choose up to ten consecutive Markdown pages")
    raw = extractor.read_bytes(path, max_bytes=MAX_MARKDOWN_IMPORT_BYTES)
    if hashlib.sha256(raw).hexdigest() != source_sha256:
        raise ConversationImportError("Markdown source changed; inspect it again")
    try:
        source = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        raise ConversationImportError("Markdown source is not UTF-8") from None
    start, end = (first_page - 1) * PAGE_CHARACTERS, min(last_page * PAGE_CHARACTERS, len(source))
    if start >= len(source) or (last_page - 1) * PAGE_CHARACTERS >= len(source):
        raise ConversationImportError("selected Markdown page is unavailable")
    selected = source[start:end]
    if not selected.strip():
        raise ConversationImportError("selected Markdown pages are empty")
    note = (_markdown_import_note(path, source_sha256, selected)
            + f"Selected source pages: {first_page}–{last_page} (characters {start + 1}–{end})\n")
    return {"source_sha256": source_sha256, "note_sha256": hashlib.sha256(note.encode("utf-8")).hexdigest(),
            "note_bytes": len(note.encode("utf-8")), "characters": len(selected),
            "first_page": first_page, "last_page": last_page, "content": note}


def import_markdown_selection(extractor: DocumentExtractor, vault, path: str, source_sha256: str,
                              first_page: int, last_page: int, note_sha256: str, destination: str) -> dict:
    preview = inspect_markdown_selection(extractor, path, source_sha256, first_page, last_page)
    if not isinstance(note_sha256, str) or note_sha256 != preview["note_sha256"]:
        raise ConversationImportError("selected note differs from the exact reviewed content")
    saved = vault.create(destination, preview["content"])
    return {"path": saved, "source_path": path, "source_sha256": source_sha256,
            "size": preview["note_bytes"], "note_sha256": note_sha256, "characters": preview["characters"]}
