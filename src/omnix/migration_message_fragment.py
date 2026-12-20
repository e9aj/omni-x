"""Bounded slices of long, visibility-filtered messages from a pinned local export."""
from __future__ import annotations

import re

from .conversation_migration import ConversationImportError, _conversations, _load_export, _parse_conversation
from .document_intelligence import DocumentExtractor

FRAGMENT_SIZE = 8000
MAX_FRAGMENT_OFFSET = 25_000_000


def inspect_message_fragment(extractor: DocumentExtractor, path: str, conversation_id: str,
                             source_sha256: str, index: int, offset: int = 0) -> dict:
    if (not isinstance(source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha256)
            or not isinstance(conversation_id, str) or len(conversation_id) > 220):
        raise ConversationImportError("inspect the original export again")
    match = re.fullmatch(r".+@(0|[1-9]\d{0,3})", conversation_id)
    if (not match or type(index) is not int or not 0 <= index < 100_000 or
            type(offset) is not int or not 0 <= offset <= MAX_FRAGMENT_OFFSET or offset % FRAGMENT_SIZE):
        raise ConversationImportError("visible message fragment is invalid")
    payload, digest = _load_export(extractor, path)
    if digest != source_sha256:
        raise ConversationImportError("export changed; inspect it again")
    rows = _conversations(payload)
    position = int(match.group(1))
    window = {"offset": 0, "fragment": {"index": index, "offset": offset}}
    try:
        parsed = _parse_conversation(rows[position], position, visible_window=window) if position < len(rows) else None
    except UnicodeError:
        raise ConversationImportError("visible message contains invalid Unicode") from None
    fragment = window.get("fragment_result")
    if parsed is None or parsed.id != conversation_id or not fragment:
        raise ConversationImportError("long visible message fragment is unavailable")
    return {"conversation_id": parsed.id, "source_sha256": digest, **fragment}
