"""Opt-in search over only the visible text eligible for local import."""
from __future__ import annotations

import re

from .conversation_migration import (
    MAX_CONVERSATIONS, MAX_LISTED_CONVERSATIONS, MAX_SEARCHED_CONVERSATIONS,
    ConversationImportError, _conversations, _load_export, _parse_conversation,
)


def search_visible_conversations(extractor, path: str, expected_sha256: str, query: str, offset: int = 0) -> dict:
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ConversationImportError("export preview is invalid; inspect the file again")
    if (not isinstance(query, str) or len(query) > 80 or not 3 <= len(query.strip()) <= 80
            or re.search(r"[\x00-\x1f\x7f]", query)):
        raise ConversationImportError("enter a visible-text search of 3–80 characters")
    if type(offset) is not int or offset < 0 or offset > MAX_CONVERSATIONS or offset % MAX_SEARCHED_CONVERSATIONS:
        raise ConversationImportError("conversation search page is invalid")
    payload, digest = _load_export(extractor, path)
    if digest != expected_sha256:
        raise ConversationImportError("export changed since preview; inspect it again")
    needle = query.strip().casefold()
    matches, total = [], 0
    for index, row in enumerate(_conversations(payload)):
        parsed = _parse_conversation(row, index, contains_visible=needle)
        if not parsed or not parsed.visible_match:
            continue
        if offset <= total < offset + MAX_SEARCHED_CONVERSATIONS:
            matches.append({"id": parsed.id, "message_count": parsed.message_count,
                            "import_truncated": parsed.import_truncated,
                            "page_offset": index // MAX_LISTED_CONVERSATIONS * MAX_LISTED_CONVERSATIONS})
        total += 1
    next_offset = offset + MAX_SEARCHED_CONVERSATIONS if offset + MAX_SEARCHED_CONVERSATIONS < total else None
    return {"source_sha256": digest, "matches": matches, "total": total, "offset": offset,
            "next_offset": next_offset}
