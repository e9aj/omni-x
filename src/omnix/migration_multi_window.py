"""Create-only import of reviewed visible passages across bounded export pages."""
import hashlib
import re

from .conversation_migration import ConversationImportError
from .migration_message_window import reviewed_window_note


def reviewed_multi_window_note(extractor, path, conversation_id, source_sha256, pages):
    if not isinstance(pages, list) or not 2 <= len(pages) <= 3:
        raise ConversationImportError("visible page selection is invalid")
    sections = []
    title = header = None
    previous = -1
    total = 0
    for page in pages:
        if not isinstance(page, dict) or set(page) != {"offset", "passages"}:
            raise ConversationImportError("visible page selection is invalid")
        offset, passages = page["offset"], page["passages"]
        if type(offset) is not int or offset <= previous or offset % 4 or offset > 100_000:
            raise ConversationImportError("visible page selection is invalid")
        previous = offset
        if not isinstance(passages, list) or any(
            not isinstance(part, dict) or set(part) != {"index", "start", "end"}
            or any(type(part[key]) is not int for key in part) for part in passages
        ):
            raise ConversationImportError("visible message selection is invalid")
        total += sum(part["end"] - part["start"] for part in passages)
        if total > 8_000:
            raise ConversationImportError("select at most 8,000 visible characters")
        page_title, note = reviewed_window_note(extractor, path, conversation_id, source_sha256, offset, passages)
        separator = note.find("\n\n## Message ")
        if separator < 0:
            raise ConversationImportError("visible message selection is invalid")
        if title is None:
            title, header = page_title, note[:separator]
        elif title != page_title or header != note[:separator]:
            raise ConversationImportError("visible page selection is invalid")
        sections.append(note[separator + 2:].rstrip())
    return title, header + "\n\n" + "\n\n".join(sections) + "\n"


def import_reviewed_multi_window(extractor, vault, path, conversation_id, source_sha256, pages,
                                 note_sha256, destination):
    if not isinstance(note_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", note_sha256):
        raise ConversationImportError("reviewed note fingerprint is invalid")
    title, note = reviewed_multi_window_note(extractor, path, conversation_id, source_sha256, pages)
    encoded = note.encode("utf-8")
    if hashlib.sha256(encoded).hexdigest() != note_sha256:
        raise ConversationImportError("selected messages differ from the exact reviewed note")
    saved = vault.create(destination, note)
    return {"path": saved, "title": title, "source_sha256": source_sha256,
            "note_sha256": note_sha256, "size": len(encoded)}
