"""Read-only, authenticated session-title comparison for an encrypted backup."""
from __future__ import annotations

import hashlib
import re
import sqlite3
import unicodedata
from pathlib import Path

from .backup_archive_comparison import _archive_path
from .portable_backup import MAX_COMPARISON_ROWS, _read_archive, _snapshot, _verified_blob

PAGE_SIZE = 50
_DIGEST = re.compile(r"[a-f0-9]{64}")


def _sessions(snapshot: bytes) -> dict[str, str]:
    connection = sqlite3.connect(":memory:")
    try:
        connection.deserialize(snapshot)
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA query_only=ON")
        table = connection.execute("SELECT type FROM sqlite_schema WHERE name = 'sessions'").fetchone()
        if table != ("table",):
            raise ValueError("Unrecognised session table.")
        result = {}
        for ident, title in connection.execute("SELECT id, title FROM sessions LIMIT ?", (MAX_COMPARISON_ROWS + 1,)):
            if (len(result) >= MAX_COMPARISON_ROWS or not isinstance(ident, str) or not 1 <= len(ident) <= 220
                    or ident in result or not isinstance(title, str)):
                raise ValueError("Session comparison exceeds its limit or has invalid identities.")
            result[ident] = title
        return result
    finally:
        connection.close()


def _title_preview(value: str | None) -> str | None:
    if value is None or any(unicodedata.category(c).startswith("C") or unicodedata.category(c) in {"Zl", "Zp"} for c in value):
        return None
    return value[:160] if value.strip() else None


def review_backup_session_differences(body: dict, database: Path) -> dict:
    """Compare only session titles, never messages, IDs or other database fields.

    Subsequent pages must match both the encrypted archive and live snapshot.
    No stage, database or archive is modified.
    """
    required = {"archive", "passphrase", "offset"}
    binding = {"archive_sha256", "current_sha256"}
    if not isinstance(body, dict) or set(body) not in (required, required | binding):
        raise ValueError("Invalid session comparison request.")
    offset = body["offset"]
    if (type(offset) is not int or not 0 <= offset <= MAX_COMPARISON_ROWS * 2 or offset % PAGE_SIZE
            or (offset and not binding <= set(body))
            or (binding <= set(body) and any(not isinstance(body[key], str) or not _DIGEST.fullmatch(body[key]) for key in binding))):
        raise ValueError("Invalid session comparison page.")
    path = _archive_path(body["archive"])
    password = body["passphrase"]
    if not isinstance(password, str) or not 12 <= len(password) <= 1024:
        raise ValueError("Invalid archive passphrase.")
    try:
        blob = _read_archive(path)
        _, recovered, _ = _verified_blob(blob, password)
        current = _snapshot(database)
        archive_hash = hashlib.sha256(blob).hexdigest()
        current_hash = hashlib.sha256(current).hexdigest()
        if binding <= set(body) and (body["archive_sha256"] != archive_hash or body["current_sha256"] != current_hash):
            raise ValueError("Snapshot changed.")
        old, live = _sessions(recovered), _sessions(current)
        counts = dict.fromkeys(("current_only", "recovered_only", "different", "same"), 0)
        changes = []
        for ident in sorted(old.keys() | live.keys()):
            state = ("recovered_only" if ident not in live else "current_only" if ident not in old
                     else "same" if old[ident] == live[ident] else "different")
            counts[state] += 1
            if state != "same":
                changes.append({"state": state, "current_title": _title_preview(live.get(ident)),
                                "recovered_title": _title_preview(old.get(ident))})
        if offset and offset >= len(changes):
            raise ValueError("Page unavailable.")
    except (OSError, ValueError, RuntimeError, sqlite3.Error, UnicodeError):
        raise ValueError("Session comparison could not be verified. Start again; no files were changed.") from None
    return {"archive_sha256": archive_hash, "current_sha256": current_hash, "counts": counts,
            "changes": changes[offset:offset + PAGE_SIZE], "offset": offset,
            "next_offset": offset + PAGE_SIZE if offset + PAGE_SIZE < len(changes) else None,
            "writes_performed": False}
