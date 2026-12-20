"""Read-only search of the bounded visible message pages in one selected export."""
import re

from .conversation_migration import ConversationImportError, _conversations, _load_export, _parse_conversation


def search_message_pages(extractor, path, conversation_id, source_sha256, query, offset=0):
    if not isinstance(source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha256):
        raise ConversationImportError("export preview is invalid; inspect it again")
    if (not isinstance(conversation_id, str) or len(conversation_id) > 220
            or re.search(r"[\x00-\x1f\x7f]", conversation_id)
            or not (match := re.fullmatch(r".+@(0|[1-9][0-9]{0,4})", conversation_id))
            or int(match.group(1)) >= 10_000):
        raise ConversationImportError("selected conversation is invalid")
    if (not isinstance(query, str) or len(query) > 80 or not 3 <= len(query.strip()) <= 80
            or re.search(r"[\x00-\x1f\x7f]", query)):
        raise ConversationImportError("enter a visible-text search of 3–80 characters")
    if type(offset) is not int or not 0 <= offset <= 25_000 or offset % 50:
        raise ConversationImportError("message search page is invalid")
    payload, digest = _load_export(extractor, path)
    if digest != source_sha256:
        raise ConversationImportError("export changed since preview; inspect it again")
    rows = _conversations(payload)
    position = int(match.group(1))
    window = {"offset": 0, "search_query": query.strip().casefold()}
    selected = _parse_conversation(rows[position], position, visible_window=window) if position < len(rows) else None
    if selected is None or selected.id != conversation_id:
        raise ConversationImportError("selected conversation is unavailable; inspect the export again")
    if window["total"] > 100_000:
        raise ConversationImportError("conversation exceeds the accessible message page limit")
    pages = window["matching_pages"]
    return {"source_sha256": digest, "conversation_id": selected.id, "offset": offset,
            "total": len(pages), "pages": pages[offset:offset + 50],
            "next_offset": offset + 50 if offset + 50 < len(pages) else None}
