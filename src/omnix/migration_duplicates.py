"""Opt-in duplicate discovery in one explicitly selected Brain folder."""
from __future__ import annotations

import os
import json
import re
import stat

from .conversation_migration import _conversation_source_note, inspect_conversation

MAX_ENTRIES = 1000
MAX_NOTES = 200
MAX_BYTES = 20_000_000


def _generated_body(content: str) -> str | None:
    """Recognise only the canonical generated footer. Its path is never opened."""
    match = re.search(r'\n\n---\nSource export: `([^\n`]{1,2400})`\nSource SHA-256: `([a-f0-9]{64})`\n\Z', content)
    if not match:
        return None
    try:
        path = json.loads(match.group(1))
    except (ValueError, TypeError):
        return None
    if not isinstance(path, str) or not 1 <= len(path) <= 400:
        return None
    if _conversation_source_note(path, match.group(2)) != match.group(0):
        return None
    return content[:match.start()]


def find_exact_conversation_notes(extractor, vault, source_path: str, conversation_id: str,
                                  source_sha256: str, folder: str) -> dict:
    """Compare generated notes without returning note contents or modifying them."""
    if (not isinstance(folder, str) or len(folder) > 360 or "\\" in folder
            or folder.startswith("/") or any(part.casefold() in {"", ".", "..", ".history", "attachments"}
                or not re.fullmatch(r"[A-Za-z0-9 _.-]{1,100}", part)
                for part in folder.split("/") if folder)):
        raise ValueError("choose a relative, non-internal Brain folder or the Brain root")
    source = inspect_conversation(extractor, source_path, conversation_id, source_sha256)
    target = source["content"]
    target_body = _generated_body(target)
    if target_body is None:
        raise ValueError("generated source footer is unavailable")
    directory = vault.root
    for part in folder.split("/") if folder else ():
        directory /= part
        info = directory.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Brain folder is redirected")
    if not directory.is_dir() or directory.resolve() != directory:
        raise ValueError("Brain folder is unavailable or redirected")
    candidates = []
    with os.scandir(directory) as entries:
        for index, entry in enumerate(entries):
            if index >= MAX_ENTRIES:
                raise ValueError("Brain folder exceeds the local inspection limit")
            if entry.name.lower().endswith(".md"):
                candidates.append(entry.name)
                if len(candidates) > MAX_NOTES:
                    raise ValueError("Brain folder contains more than 200 Markdown notes; choose a smaller folder")
    matches, body_matches, checked, skipped, total = [], [], 0, 0, 0
    for name in sorted(candidates):
        relative = f"{folder}/{name}" if folder else name
        try:
            if len(relative) > 400 or any(ord(char) < 32 or ord(char) == 127 for char in name):
                skipped += 1
                continue
            info = (directory / name).lstat()
            if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                    or info.st_size > 5_000_000 or total + info.st_size > MAX_BYTES):
                skipped += 1
                continue
            content = vault.read(relative)
            total += len(content.encode("utf-8"))
            if total > MAX_BYTES:
                skipped += 1
                continue
            checked += 1
            if content == target:
                matches.append(relative)
            elif _generated_body(content) == target_body:
                body_matches.append(relative)
        except (OSError, ValueError, UnicodeError):
            skipped += 1
    return {"conversation_id": source["conversation_id"], "source_sha256": source["source_sha256"],
            "folder": folder, "matches": matches, "body_matches": body_matches, "checked": checked, "skipped": skipped,
            "complete": skipped == 0, "scope": "selected_folder_exact_note_and_generated_body"}
