"""Selective create-only Brain recovery from an authenticated portable archive."""
import hashlib
import re
import sqlite3
from pathlib import Path

from .backup_review import _local_absolute_path
from .portable_backup import _portable_note_path, _verified_contents


def _archive_notes(path: object, passphrase: object) -> list[tuple[str, bytes]]:
    if not _local_absolute_path(path) or not isinstance(passphrase, str) or not 12 <= len(passphrase) <= 1024:
        raise ValueError("Invalid archive request.")
    try:
        archive = Path(path)
        if any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
               for part in (archive, *archive.parents)):
            raise ValueError("Redirected archive.")
        return _verified_contents(archive, passphrase)[2]
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Archive could not be authenticated or read.") from None


def list_recoverable_notes(path: str, passphrase: str) -> dict:
    notes = _archive_notes(path, passphrase)
    return {"notes": [{"path": name, "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
                      for name, content in notes]}


def inspect_recoverable_note(path: str, passphrase: str, note_path: str, note_sha256: str) -> dict:
    if not _portable_note_path(note_path) or not isinstance(note_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", note_sha256):
        raise ValueError("Invalid note selection.")
    for name, content in _archive_notes(path, passphrase):
        if name == note_path and hashlib.sha256(content).hexdigest() == note_sha256:
            return {"path": name, "sha256": note_sha256, "bytes": len(content), "content": content.decode("utf-8")}
    raise ValueError("Selected note no longer matches the archive.")


def inspect_recoverable_notes(path: str, passphrase: str, selections: list) -> dict:
    """Authenticate once and return only the exact selected notes, in selection order."""
    if not isinstance(selections, list) or not 1 <= len(selections) <= 10:
        raise ValueError("Select one to ten archived notes.")
    expected = []
    for item in selections:
        if (not isinstance(item, dict) or set(item) != {"path", "sha256"}
                or not _portable_note_path(item["path"]) or not isinstance(item["sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])):
            raise ValueError("Invalid note selection.")
        expected.append((item["path"], item["sha256"]))
    if len({name for name, _ in expected}) != len(expected):
        raise ValueError("Duplicate note selection.")
    available = dict(_archive_notes(path, passphrase))
    result = []
    for name, digest in expected:
        content = available.get(name)
        if content is None or hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("Selected note no longer matches the archive.")
        result.append({"path": name, "sha256": digest, "bytes": len(content), "content": content.decode("utf-8")})
    return {"notes": result}


def recover_note(vault, path: str, passphrase: str, note_path: str, note_sha256: str, destination: str) -> dict:
    if not _portable_note_path(destination) or destination.split("/")[0].casefold() in {"attachments", ".history"}:
        raise ValueError("Invalid Brain destination.")
    note = inspect_recoverable_note(path, passphrase, note_path, note_sha256)
    target = vault() if callable(vault) else vault
    saved = target.create(destination, note["content"])
    return {"path": saved, "sha256": note_sha256, "bytes": note["bytes"]}
