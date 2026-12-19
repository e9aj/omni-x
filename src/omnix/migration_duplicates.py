"""Opt-in exact duplicate discovery in one explicitly selected Brain folder."""
from __future__ import annotations

import os
import re
import stat

from .conversation_migration import inspect_conversation

MAX_ENTRIES = 1000
MAX_NOTES = 200
MAX_BYTES = 20_000_000


def find_exact_conversation_notes(extractor, vault, source_path: str, conversation_id: str,
                                  source_sha256: str, folder: str) -> dict:
    """Compare exact import content without returning other notes or modifying them."""
    if (not isinstance(folder, str) or len(folder) > 360 or "\\" in folder
            or folder.startswith("/") or any(part.casefold() in {"", ".", "..", ".history", "attachments"}
                or not re.fullmatch(r"[A-Za-z0-9 _.-]{1,100}", part)
                for part in folder.split("/") if folder)):
        raise ValueError("choose a relative, non-internal Brain folder or the Brain root")
    source = inspect_conversation(extractor, source_path, conversation_id, source_sha256)
    target = source["content"]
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
    matches, checked, skipped, total = [], 0, 0, 0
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
        except (OSError, ValueError, UnicodeError):
            skipped += 1
    return {"conversation_id": source["conversation_id"], "source_sha256": source["source_sha256"],
            "folder": folder, "matches": matches, "checked": checked, "skipped": skipped,
            "complete": skipped == 0, "scope": "selected_folder_only_exact_note_content"}
