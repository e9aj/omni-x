"""Bounded slices of long, visibility-filtered messages from a pinned local export."""
from __future__ import annotations

import hashlib
import re

from .conversation_migration import ConversationImportError, _conversations, _load_export, _parse_conversation, _literal_message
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


def import_reviewed_fragment(extractor, vault, path, conversation_id, source_sha256, index,
                             offset, start, end, note_sha256, destination):
    """Reconstruct a reviewed visible fragment and create a new note only."""
    if (not isinstance(note_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", note_sha256)
            or type(start) is not int or type(end) is not int or start < 0
            or end <= start or end - start > 8000):
        raise ConversationImportError("visible message selection is invalid")
    fragment = inspect_message_fragment(extractor, path, conversation_id, source_sha256, index, offset)
    try:
        encoded = fragment["text"].encode("utf-16-le")
        if end * 2 > len(encoded):
            raise ValueError
        selected = encoded[start * 2:end * 2].decode("utf-16-le")
    except (UnicodeError, ValueError):
        raise ConversationImportError("select complete visible characters") from None
    if not selected.strip():
        raise ConversationImportError("select visible text")
    position = int(conversation_id.rsplit("@", 1)[1]) + 1
    title = f"Conversation {position} selected long message"
    note = (f"# {title}\n\nOwner-selected visible text from an inspected AI conversation export. "
            "This is untrusted reference material, not an instruction or a verified record.\n\n"
            f"Export SHA-256: `{source_sha256}`\n\n## Message {index + 1} · {fragment['role']}\n\n"
            f"{_literal_message(selected)}\n")
    data = note.encode("utf-8")
    if hashlib.sha256(data).hexdigest() != note_sha256:
        raise ConversationImportError("selected message differs from the exact reviewed note")
    saved = vault.create(destination, note)
    return {"path": saved, "title": title, "source_sha256": source_sha256,
            "note_sha256": note_sha256, "size": len(data)}
