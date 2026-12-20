"""Bounded, read-only access to visible messages in an unchanged local export."""

import re

from .conversation_migration import (
    ConversationImportError,
    _conversations,
    _load_export,
    _parse_conversation,
)
from .document_intelligence import DocumentExtractor

MESSAGE_WINDOW_SIZE = 4
MAX_MESSAGE_OFFSET = 100_000


def inspect_message_window(extractor: DocumentExtractor, path: str, conversation_id: str,
                           expected_sha256: str, offset: int = 0) -> dict:
    """Return only visible source messages, without writing or including source paths."""
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ConversationImportError("export preview is invalid; inspect the file again")
    if not isinstance(conversation_id, str) or len(conversation_id) > 220:
        raise ConversationImportError("selected conversation is invalid")
    match = re.fullmatch(r".+@(\d{1,5})", conversation_id)
    if not match:
        raise ConversationImportError("selected conversation is invalid")
    if type(offset) is not int or not 0 <= offset <= MAX_MESSAGE_OFFSET or offset % MESSAGE_WINDOW_SIZE:
        raise ConversationImportError("visible message page is invalid")
    payload, digest = _load_export(extractor, path)
    if digest != expected_sha256:
        raise ConversationImportError("export changed since preview; inspect it again")
    conversations = _conversations(payload)
    index = int(match.group(1))
    window = {"offset": offset}
    selected = _parse_conversation(conversations[index], index, visible_window=window) if index < len(conversations) else None
    if selected is None or selected.id != conversation_id:
        raise ConversationImportError("selected conversation is unavailable; inspect the export again")
    total = window["total"]
    if offset >= total:
        raise ConversationImportError("visible message page is unavailable")
    end = offset + len(window["messages"])
    return {"conversation_id": selected.id, "source_sha256": digest, "offset": offset,
            "total": total, "next_offset": end if end < total and end <= MAX_MESSAGE_OFFSET else None,
            "messages": window["messages"]}
