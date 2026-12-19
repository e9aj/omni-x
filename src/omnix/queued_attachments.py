"""Versioned, bounded Brain references for the persistent message queue."""
from __future__ import annotations

import re
from collections.abc import Callable

MAX_NOTES = 3
MAX_NOTE_BYTES = 4000
MAX_TOTAL_BYTES = 8000


def queued_note_references(attachment: dict) -> list[dict]:
    """Validate both the original single reference and the v2 bundle."""
    if not isinstance(attachment, dict):
        raise ValueError("queued Brain note reference is invalid")
    if set(attachment) == {"version", "notes"} and type(attachment["version"]) is int and attachment["version"] == 2:
        notes = attachment["notes"]
        if not isinstance(notes, list) or not 2 <= len(notes) <= MAX_NOTES:
            raise ValueError("queued Brain note bundle is invalid")
    else:
        notes = [attachment]
    paths = set()
    total = 0
    for note in notes:
        if (not isinstance(note, dict) or set(note) != {"path", "sha256", "bytes"}
                or not isinstance(note["path"], str) or not 1 <= len(note["path"]) <= 400
                or not isinstance(note["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", note["sha256"])
                or type(note["bytes"]) is not int or not 1 <= note["bytes"] <= MAX_NOTE_BYTES):
            raise ValueError("queued Brain note reference is invalid")
        key = note["path"].replace("\\", "/").casefold()
        if key in paths:
            raise ValueError("queued Brain notes must be distinct")
        paths.add(key)
        total += note["bytes"]
    if total > MAX_TOTAL_BYTES:
        raise ValueError("queued Brain notes exceed the combined size limit")
    return notes


def resolve_queued_notes(paths: object, read_reference: Callable[[str], dict]) -> dict:
    """Resolve every selected local note before persisting any reference."""
    if not isinstance(paths, list) or not 1 <= len(paths) <= MAX_NOTES:
        raise ValueError("select one to three queued Brain notes")
    if any(not isinstance(path, str) or not path or len(path) > 400 for path in paths):
        raise ValueError("queued Brain note path is invalid")
    if len({path.replace("\\", "/").casefold() for path in paths}) != len(paths):
        raise ValueError("queued Brain notes must be distinct")
    notes = [read_reference(path) for path in paths]
    attachment = notes[0] if len(notes) == 1 else {"version": 2, "notes": notes}
    queued_note_references(attachment)
    return attachment


def verify_queued_notes(attachment: dict, read_reference: Callable[[str], dict]) -> None:
    for note in queued_note_references(attachment):
        if read_reference(note["path"]) != note:
            raise ValueError("queued Brain note changed; review and queue a fresh attachment")
