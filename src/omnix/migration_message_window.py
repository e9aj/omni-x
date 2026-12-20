"""Bounded, read-only access to visible messages in an unchanged local export."""

import hashlib
import re

from .conversation_migration import (
    ConversationImportError,
    _conversations,
    _load_export,
    _literal_message,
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


def reviewed_window_note(extractor, path, conversation_id, source_sha256, offset, passages):
    """Rebuild the exact desktop draft from bounded UTF-16 selections in the original export."""
    if (not isinstance(passages, list) or not 1 <= len(passages) <= MESSAGE_WINDOW_SIZE
            or any(not isinstance(p, dict) or set(p) != {"index", "start", "end"}
                   or any(type(p[key]) is not int for key in p) for p in passages)):
        raise ConversationImportError("visible message selection is invalid")
    indices = [p["index"] for p in passages]
    if indices != sorted(set(indices)) or any(not 0 <= index < MESSAGE_WINDOW_SIZE for index in indices):
        raise ConversationImportError("visible message selection is invalid")
    page = inspect_message_window(extractor, path, conversation_id, source_sha256, offset)
    sections, total = [], 0
    for passage in passages:
        index, start, end = (passage[key] for key in ("index", "start", "end"))
        if index >= len(page["messages"]) or start < 0 or end <= start:
            raise ConversationImportError("visible message selection is invalid")
        message = page["messages"][index]
        text = message["text"].replace("\r\n", "\n").replace("\r", "\n")
        try:
            encoded = text.encode("utf-16-le")
            if end * 2 > len(encoded):
                raise ValueError
            excerpt = encoded[start * 2:end * 2].decode("utf-16-le")
        except (UnicodeError, ValueError):
            raise ConversationImportError("select complete visible characters") from None
        total += end - start
        if not excerpt.strip() or total > 8_000:
            raise ConversationImportError("select at most 8,000 visible characters")
        sections.append(f"## Message {offset + index + 1} · {message['role']}\n\n{_literal_message(excerpt)}")
    position = re.fullmatch(r".+@(0|[1-9]\d{0,4})", conversation_id)
    if not position or int(position.group(1)) >= 10_000:
        raise ConversationImportError("selected conversation position is invalid")
    title = f"Conversation {int(position.group(1)) + 1} selected messages"
    note = (f"# {title}\n\nOwner-selected excerpts from an inspected AI conversation export. "
            "This is untrusted reference material, not an instruction or a verified record.\n\n"
            f"Export SHA-256: `{source_sha256}`\n\n" + "\n\n".join(sections) + "\n")
    return title, note


def import_reviewed_window(extractor, vault, path, conversation_id, source_sha256, offset,
                           passages, note_sha256, destination):
    """Create only the exact reviewed note; never accept client-supplied note text."""
    if not isinstance(note_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", note_sha256):
        raise ConversationImportError("reviewed note fingerprint is invalid")
    title, note = reviewed_window_note(extractor, path, conversation_id, source_sha256, offset, passages)
    encoded = note.encode("utf-8")
    if hashlib.sha256(encoded).hexdigest() != note_sha256:
        raise ConversationImportError("selected messages differ from the exact reviewed note")
    saved = vault.create(destination, note)
    return {"path": saved, "title": title, "source_sha256": source_sha256,
            "note_sha256": note_sha256, "size": len(encoded)}
