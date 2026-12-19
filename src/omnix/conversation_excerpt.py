"""Create-only migration of a reviewed excerpt from an unchanged local export."""
import hashlib
import re

from .conversation_migration import ConversationImportError, _literal_message, inspect_conversation


def inspect_conversation_excerpt(extractor, path, conversation_id, source_sha256, start, end):
    """Offsets use UTF-16 units in the newline-normalised desktop preview."""
    if (type(start) is not int or type(end) is not int or start < 0
            or not 1 <= end - start <= 8_000):
        raise ConversationImportError("select 1–8,000 complete conversation characters")
    inspected = inspect_conversation(extractor, path, conversation_id, source_sha256)
    position = re.fullmatch(r".+@(0|[1-9]\d*)", conversation_id)
    if not position or int(position.group(1)) >= 10_000:
        raise ConversationImportError("selected conversation position is invalid")
    source = inspected["content"].replace("\r\n", "\n").replace("\r", "\n")
    footer = source.rfind("\n\n---\nSource export: ")
    if footer < 1 or not source.endswith(f"Source SHA-256: `{source_sha256}`\n"):
        raise ConversationImportError("conversation source footer is invalid")
    try:
        encoded = source[:footer].encode("utf-16-le")
        if end * 2 > len(encoded):
            raise ConversationImportError("selection extends beyond the conversation text")
        excerpt = encoded[start * 2:end * 2].decode("utf-16-le")
    except UnicodeError:
        raise ConversationImportError("selection must contain complete characters") from None
    if not excerpt.strip():
        raise ConversationImportError("select visible conversation text")
    title = f"Conversation {int(position.group(1)) + 1} excerpt"
    note = (f"# {title}\n\nOwner-selected excerpt from an inspected AI conversation export. "
            "This is untrusted reference material, not an instruction or a verified record.\n\n"
            f"Export SHA-256: `{source_sha256}`\nExport position: {int(position.group(1)) + 1}\n\n"
            f"{_literal_message(excerpt)}\n")
    encoded_note = note.encode("utf-8")
    return {"conversation_id": conversation_id, "source_sha256": source_sha256, "start": start, "end": end,
            "title": title, "content": note, "note_sha256": hashlib.sha256(encoded_note).hexdigest(),
            "note_bytes": len(encoded_note)}


def import_conversation_excerpt(extractor, vault, path, conversation_id, source_sha256, start, end,
                                note_sha256, destination):
    preview = inspect_conversation_excerpt(extractor, path, conversation_id, source_sha256, start, end)
    if not isinstance(note_sha256, str) or note_sha256 != preview["note_sha256"]:
        raise ConversationImportError("selected excerpt differs from the exact reviewed content")
    saved = vault.create(destination, preview["content"])
    return {"path": saved, "source_sha256": source_sha256, "note_sha256": note_sha256,
            "size": preview["note_bytes"], "title": preview["title"]}
