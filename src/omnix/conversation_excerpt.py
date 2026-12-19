"""Create-only migration of a reviewed excerpt from an unchanged local export."""
import hashlib
import re

from .conversation_migration import ConversationImportError, _literal_message, inspect_conversation


def inspect_conversation_excerpt(extractor, path, conversation_id, source_sha256, start, end, ranges=None):
    """Offsets use UTF-16 units in the newline-normalised desktop preview."""
    if ranges is None:
        selections = [{"start": start, "end": end}]
    elif (not isinstance(ranges, list) or not 2 <= len(ranges) <= 10
            or any(not isinstance(item, dict) or set(item) != {"start", "end"} for item in ranges)
            or ranges[0] != {"start": start, "end": end}):
        raise ConversationImportError("choose up to ten ordered, non-overlapping passages")
    else:
        selections = ranges
    if (any(type(item["start"]) is not int or type(item["end"]) is not int or item["start"] < 0
            or item["end"] <= item["start"] for item in selections)
            or sum(item["end"] - item["start"] for item in selections) > 8_000
            or any(a["end"] > b["start"] for a, b in zip(selections, selections[1:]))):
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
        if selections[-1]["end"] * 2 > len(encoded):
            raise ConversationImportError("selection extends beyond the conversation text")
        excerpts = [encoded[item["start"] * 2:item["end"] * 2].decode("utf-16-le") for item in selections]
    except UnicodeError:
        raise ConversationImportError("selection must contain complete characters") from None
    if any(not excerpt.strip() for excerpt in excerpts):
        raise ConversationImportError("select visible conversation text")
    number = int(position.group(1)) + 1
    title = f"Conversation {number} {'excerpt' if len(excerpts) == 1 else 'excerpts'}"
    label = "excerpt" if len(excerpts) == 1 else "excerpts"
    body = (_literal_message(excerpts[0]) if len(excerpts) == 1 else "\n\n".join(
        f"### Selection {index + 1} · UTF-16 positions {item['start']}–{item['end']} (end exclusive)\n\n{_literal_message(excerpt)}"
        for index, (item, excerpt) in enumerate(zip(selections, excerpts))))
    note = (f"# {title}\n\nOwner-selected {label} from an inspected AI conversation export. "
            "This is untrusted reference material, not an instruction or a verified record.\n\n"
            f"Export SHA-256: `{source_sha256}`\nExport position: {number}\n\n{body}\n")
    encoded_note = note.encode("utf-8")
    return {"conversation_id": conversation_id, "source_sha256": source_sha256, "start": start, "end": end,
            "title": title, "content": note, "note_sha256": hashlib.sha256(encoded_note).hexdigest(),
            "note_bytes": len(encoded_note)}


def import_conversation_excerpt(extractor, vault, path, conversation_id, source_sha256, start, end,
                                note_sha256, destination, ranges=None):
    preview = inspect_conversation_excerpt(extractor, path, conversation_id, source_sha256, start, end, ranges)
    if not isinstance(note_sha256, str) or note_sha256 != preview["note_sha256"]:
        raise ConversationImportError("selected excerpt differs from the exact reviewed content")
    saved = vault.create(destination, preview["content"])
    return {"path": saved, "source_sha256": source_sha256, "note_sha256": note_sha256,
            "size": preview["note_bytes"], "title": preview["title"]}
