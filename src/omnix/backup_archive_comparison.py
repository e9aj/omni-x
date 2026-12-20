"""Read-only comparison of two explicitly selected authenticated portable archives."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path

from .backup_review import _local_absolute_path
from .portable_backup import _read_archive, _verified_blob

PAGE_SIZE = 50
_DIGEST = re.compile(r"[a-f0-9]{64}")


def _archive_path(value: object) -> Path:
    if not _local_absolute_path(value):
        raise ValueError("Invalid archive path.")
    path = Path(value)
    if ".." in path.parts or any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
                                 for part in (path, *path.parents)):
        raise ValueError("Redirected archive path.")
    return path


def _snapshot(path: Path, passphrase: str) -> tuple[str, str, dict[str, tuple[str, int]]]:
    blob = _read_archive(path)
    _, database, notes = _verified_blob(blob, passphrase)
    return (hashlib.sha256(blob).hexdigest(), hashlib.sha256(database).hexdigest(),
            {name: (hashlib.sha256(content).hexdigest(), len(content)) for name, content in notes})


def compare_backup_archives(body: dict) -> dict:
    """Compare authenticated bytes and note metadata without creating a recovery stage.

    Later pages require both ciphertext fingerprints from the first comparison.
    Database equality means byte equality, not equality of logical records.
    """
    required = {"archive_a", "archive_b", "passphrase_a", "passphrase_b", "offset"}
    fingerprints = {"sha256_a", "sha256_b"}
    if not isinstance(body, dict) or set(body) not in (required, required | fingerprints):
        raise ValueError("Invalid archive comparison request.")
    offset = body["offset"]
    if (type(offset) is not int or not 0 <= offset <= 2000 or offset % PAGE_SIZE
            or (offset and not fingerprints <= set(body))):
        raise ValueError("Invalid archive comparison page.")
    if fingerprints <= set(body) and any(not isinstance(body[key], str) or not _DIGEST.fullmatch(body[key])
                                          for key in fingerprints):
        raise ValueError("Invalid archive comparison fingerprint.")
    paths = [_archive_path(body[name]) for name in ("archive_a", "archive_b")]
    passwords = [body[name] for name in ("passphrase_a", "passphrase_b")]
    if any(not isinstance(password, str) or not 12 <= len(password) <= 1024 for password in passwords):
        raise ValueError("Invalid archive passphrase.")
    try:
        a_hash, a_db, a_notes = _snapshot(paths[0], passwords[0])
        b_hash, b_db, b_notes = _snapshot(paths[1], passwords[1])
        if fingerprints <= set(body) and (a_hash != body["sha256_a"] or b_hash != body["sha256_b"]):
            raise ValueError("Archive changed.")
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Archives could not be authenticated or have changed. No files were changed.") from None
    changes = []
    counts = {"only_a": 0, "only_b": 0, "different": 0, "same": 0}
    for name in sorted(a_notes.keys() | b_notes.keys()):
        a, b = a_notes.get(name), b_notes.get(name)
        state = "only_b" if a is None else "only_a" if b is None else "same" if a == b else "different"
        counts[state] += 1
        if state != "same":
            changes.append({"path": name, "state": state, "bytes_a": a[1] if a else None,
                            "bytes_b": b[1] if b else None})
    if offset and offset >= len(changes):
        raise ValueError("Archive comparison page is outside the result.")
    return {"sha256_a": a_hash, "sha256_b": b_hash, "database_bytes_equal": a_db == b_db,
            "counts": counts, "changes": changes[offset:offset + PAGE_SIZE], "offset": offset,
            "next_offset": offset + PAGE_SIZE if offset + PAGE_SIZE < len(changes) else None,
            "writes_performed": False}
