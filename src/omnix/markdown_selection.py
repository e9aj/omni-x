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
                               first_page: int, last_page: int, pages: list[int] | None = None) -> dict:
    """Return the exact note for a bounded range or explicit set of pages. No writes."""
    if (not isinstance(path, str) or Path(path).suffix.lower() != ".md"
            or not isinstance(source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha256)
            or type(first_page) is not int or type(last_page) is not int
            or not 1 <= first_page <= last_page <= 625):
        raise ConversationImportError("choose up to ten Markdown pages")
    if pages is None:
        if last_page - first_page >= MAX_SELECTION_PAGES:
            raise ConversationImportError("choose up to ten consecutive Markdown pages")
        selected_pages = list(range(first_page, last_page + 1))
    else:
        if (not isinstance(pages, list) or not 1 <= len(pages) <= MAX_SELECTION_PAGES
                or any(type(page) is not int for page in pages)
                or pages != sorted(set(pages)) or pages[0] != first_page or pages[-1] != last_page):
            raise ConversationImportError("choose up to ten unique ordered Markdown pages")
        selected_pages = pages
    raw = extractor.read_bytes(path, max_bytes=MAX_MARKDOWN_IMPORT_BYTES)
    if hashlib.sha256(raw).hexdigest() != source_sha256:
        raise ConversationImportError("Markdown source changed; inspect it again")
    try:
        source = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        raise ConversationImportError("Markdown source is not UTF-8") from None
    if any((page - 1) * PAGE_CHARACTERS >= len(source) for page in selected_pages):
        raise ConversationImportError("selected Markdown page is unavailable")
    chunks = [source[(page - 1) * PAGE_CHARACTERS:page * PAGE_CHARACTERS] for page in selected_pages]
    if not any(chunk.strip() for chunk in chunks):
        raise ConversationImportError("selected Markdown pages are empty")
    if pages is None:
        selected = "".join(chunks)
        end = min(last_page * PAGE_CHARACTERS, len(source))
        provenance = f"Selected source pages: {first_page}–{last_page} (characters {(first_page - 1) * PAGE_CHARACTERS + 1}–{end})\n"
    else:
        # Label discontinuities explicitly so separated passages cannot be
        # mistaken for adjacent text in the original file.
        selected = "\n\n".join(f"> Source page {page}\n\n{chunk}" for page, chunk in zip(selected_pages, chunks))
        provenance = f"Selected source pages: {', '.join(map(str, selected_pages))}\n"
    note = _markdown_import_note(path, source_sha256, selected) + provenance
    result = {"source_sha256": source_sha256, "note_sha256": hashlib.sha256(note.encode("utf-8")).hexdigest(),
              "note_bytes": len(note.encode("utf-8")), "characters": sum(map(len, chunks)),
              "first_page": first_page, "last_page": last_page, "content": note}
    if pages is not None:
        result["pages"] = selected_pages
    return result


def import_markdown_selection(extractor: DocumentExtractor, vault, path: str, source_sha256: str,
                              first_page: int, last_page: int, note_sha256: str, destination: str,
                              pages: list[int] | None = None) -> dict:
    preview = inspect_markdown_selection(extractor, path, source_sha256, first_page, last_page, pages)
    if not isinstance(note_sha256, str) or note_sha256 != preview["note_sha256"]:
        raise ConversationImportError("selected note differs from the exact reviewed content")
    saved = vault.create(destination, preview["content"])
    return {"path": saved, "source_path": path, "source_sha256": source_sha256,
            "size": preview["note_bytes"], "note_sha256": note_sha256, "characters": preview["characters"]}
