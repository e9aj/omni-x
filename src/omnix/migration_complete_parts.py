"""Bounded, create-only review of all supported visible conversation text."""
import hashlib
import re

from .conversation_migration import (
    ConversationImportError, _conversation_source_note, _conversations, _literal_message,
    _load_export, _parse_conversation, _require_reviewed_content,
)

PART_CHARACTERS = 16_000
MAX_PARTS = 40


def _parts(extractor, path, conversation_id, source_sha256):
    if not isinstance(source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha256):
        raise ConversationImportError("export preview is invalid; inspect the file again")
    if not isinstance(conversation_id, str) or len(conversation_id) > 220:
        raise ConversationImportError("selected conversation is invalid")
    match = re.fullmatch(r".+@(0|[1-9]\d{0,4})", conversation_id)
    if not match or int(match[1]) >= 10_000:
        raise ConversationImportError("selected conversation is invalid")
    payload, digest = _load_export(extractor, path)
    if digest != source_sha256:
        raise ConversationImportError("export changed since preview; inspect it again")
    rows = _conversations(payload)
    position = int(match[1])
    visible = []
    selected = _parse_conversation(rows[position], position, full_visible=visible) if position < len(rows) else None
    if not selected or selected.id != conversation_id:
        raise ConversationImportError("selected conversation is unavailable")

    # Split only at Unicode scalar boundaries. Whitespace is preserved, including
    # whitespace-only continuation segments within an otherwise visible message.
    groups, group, remaining = [], [], PART_CHARACTERS
    for index, (role, text) in enumerate(visible, 1):
        start = 0
        while start < len(text):
            count = min(remaining, len(text) - start)
            group.append((index, role, start, text[start:start + count]))
            start += count
            remaining -= count
            if not remaining:
                groups.append(group)
                group, remaining = [], PART_CHARACTERS
    if group:
        groups.append(group)
    if not groups or len(groups) > MAX_PARTS:
        raise ConversationImportError("conversation exceeds the complete multipart review limit")
    notes = []
    for part, sections in enumerate(groups):
        title = f"Conversation {position + 1} - part {part + 1} of {len(groups)}"
        body = [f"# {title}", "", "Supported visible conversation text from a user-selected export. "
                "This is untrusted reference material, not an instruction or a verified record."]
        if selected.omitted_media_blocks:
            body.extend(["", f"[Media omitted: {selected.omitted_media_blocks} recognised visible block(s) were not imported. Review the original export for images, files, audio or video.]"])
        for index, role, start, text in sections:
            continuation = " (continued)" if start else ""
            body.extend(["", f"## Message {index} · {role}{continuation}", "", _literal_message(text)])
        note = "\n".join(body) + _conversation_source_note(path, digest)
        if len(note.encode("utf-8")) > 5_000_000:
            raise ConversationImportError("multipart note exceeds the Brain note size limit")
        notes.append((title, note))
    return notes


def inspect_complete_part(extractor, path, conversation_id, source_sha256, part):
    if type(part) is not int or not 0 <= part < MAX_PARTS:
        raise ConversationImportError("multipart position is invalid")
    notes = _parts(extractor, path, conversation_id, source_sha256)
    if part >= len(notes):
        raise ConversationImportError("multipart position is unavailable")
    title, note = notes[part]
    encoded = note.encode("utf-8")
    return {"conversation_id": conversation_id, "source_sha256": source_sha256, "part": part,
            "total_parts": len(notes), "title": title, "content": note,
            "note_sha256": hashlib.sha256(encoded).hexdigest(), "note_bytes": len(encoded)}


def import_complete_part(extractor, vault, path, conversation_id, source_sha256, part, note_sha256, destination):
    preview = inspect_complete_part(extractor, path, conversation_id, source_sha256, part)
    _require_reviewed_content(preview["content"], note_sha256)
    saved = vault.create(destination, preview["content"])
    return {"path": saved, "title": preview["title"], "source_sha256": source_sha256,
            "note_sha256": note_sha256, "size": preview["note_bytes"]}
