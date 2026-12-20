"""Bounded, passphrase-encrypted SQLite and Brain-note export.

This is an export/verification path, not a live restore. Credential records,
attachments, history and WebView preferences are deliberately outside scope.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import sqlite3
import stat
import sys
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .brain import (MarkdownVault, _require_private_regular_file, _reject_windows_devices,
                    _windows_open_pinned_regular_file, _windows_pin_directories)
from .native_browser import _open_posix_beneath, _windows_final_path

MAGIC = b"OMX-EXPORT-1\0"
MAX_DB = 50_000_000
MAX_NOTES = 1_000
MAX_NOTE = 500_000
MAX_NOTES_TOTAL = 8_000_000
MAX_TOTAL = 70_000_000
KDF_N = 1 << 15
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", *(f"{kind}{number}" for kind in ("COM", "LPT") for number in "123456789¹²³")}


def _portable_note_path(path: str) -> bool:
    if not isinstance(path, str) or not 1 <= len(path) <= 400 or not path.lower().endswith(".md") or path.startswith("/"):
        return False
    for part in path.split("/"):
        if (part in {"", ".", ".."} or part.endswith((" ", "."))
                or any(ord(character) < 32 or character in '\\:<>"|?*' for character in part)
                or part.rstrip(" .").split(".", 1)[0].upper() in _WINDOWS_RESERVED):
            return False
    return True


def _key(passphrase: str, salt: bytes) -> bytes:
    if not isinstance(passphrase, str) or not 12 <= len(passphrase) <= 1024 or "\x00" in passphrase:
        raise ValueError("backup passphrase must contain 12–1024 characters")
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=KDF_N, r=8, p=1,
                          dklen=32, maxmem=64 * 1024 * 1024)


def _snapshot(database: Path) -> bytes:
    database = database.expanduser()
    if database.is_symlink() or getattr(database, "is_junction", lambda: False)():
        raise ValueError("redirected database is unavailable")
    database = database.resolve(strict=True)
    if not database.is_file() or database.stat().st_size > MAX_DB:
        raise ValueError("database is unavailable or exceeds export limit")
    source = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    target = sqlite3.connect(":memory:")
    try:
        pages = source.execute("PRAGMA page_count").fetchone()[0]
        page_size = source.execute("PRAGMA page_size").fetchone()[0]
        if pages * page_size > MAX_DB:
            raise ValueError("database snapshot exceeds export limit")
        started = time.monotonic()

        def bound_backup(_status: int, _remaining: int, total: int) -> None:
            # A writer can grow or repeatedly reset the source after the
            # initial page-count check. Bound the live backup itself as well.
            if total * page_size > MAX_DB:
                raise ValueError("database snapshot exceeds export limit")
            if time.monotonic() - started > 30:
                raise TimeoutError("database snapshot exceeded its time limit")

        source.backup(target, pages=256, progress=bound_backup, sleep=0.05)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("database integrity check failed")
        content = target.serialize()
        # SQLite backup copies a WAL database's header flags (bytes 18–19)
        # into the otherwise self-contained in-memory snapshot. SQLite then
        # tries to find an external WAL when that snapshot is deserialised.
        # The backup API has already merged committed WAL pages into these
        # bytes; mark this standalone copy as rollback-mode. Do not VACUUM:
        # VACUUM may change rowids for tables without an explicit INTEGER PK.
        # See https://www.sqlite.org/fileformat.html#file_format_version_numbers
        if content[:16] != b"SQLite format 3\0" or content[18:20] not in (b"\x01\x01", b"\x02\x02"):
            raise ValueError("database snapshot format is invalid")
        if content[18:20] == b"\x02\x02":
            patched = bytearray(content)
            patched[18:20] = b"\x01\x01"
            content = bytes(patched)
        if len(content) > MAX_DB:
            raise ValueError("database snapshot exceeds export limit")
        return content
    finally:
        target.close()
        source.close()


def _notes(vault_path: Path) -> list[dict[str, str]]:
    supplied = vault_path.expanduser()
    if supplied.is_symlink() or getattr(supplied, "is_junction", lambda: False)():
        raise ValueError("redirected Brain root is unavailable")
    root = supplied.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Brain root is unavailable")
    # MarkdownVault's constructor creates its internal directories. Refuse an
    # incomplete vault here so an export never changes the source tree.
    if any(not (root / name).is_dir() for name in ("attachments", ".history")):
        raise ValueError("Brain vault is incomplete")
    vault = MarkdownVault(root)
    selected: list[str] = []
    selected_keys: set[str] = set()
    for directory, subdirs, files in os.walk(root, followlinks=False):
        folder = Path(directory)
        if folder != root and (folder.is_symlink() or getattr(folder, "is_junction", lambda: False)()):
            raise ValueError("redirected Brain directory is unavailable")
        for name in subdirs:
            child = folder / name
            if child.is_symlink() or getattr(child, "is_junction", lambda: False)():
                raise ValueError("redirected Brain directory is unavailable")
        if folder == root:
            subdirs[:] = [name for name in subdirs if name not in {"attachments", ".history"}]
        for name in files:
            path = folder / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError("redirected Brain file is unavailable")
            if path.suffix.lower() == ".md":
                relative = path.relative_to(root).as_posix()
                if not _portable_note_path(relative) or not stat.S_ISREG(path.lstat().st_mode):
                    raise ValueError("Brain note path is invalid")
                if relative.casefold() in selected_keys:
                    raise ValueError("Brain note path collides on case-insensitive filesystems")
                selected_keys.add(relative.casefold())
                selected.append(relative)
                if len(selected) > MAX_NOTES:
                    raise ValueError("Brain note count exceeds export limit")
    result = []
    total = 0
    for relative in sorted(selected):
        content = vault.read(relative)
        data = content.encode("utf-8")
        if len(data) > MAX_NOTE:
            raise ValueError("Brain note exceeds export limit")
        total += len(data)
        if total > MAX_NOTES_TOTAL:
            raise ValueError("Brain note collection exceeds export limit")
        result.append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                       "content_b64": base64.b64encode(data).decode("ascii")})
    return result


def _document(database: bytes, notes: list[dict[str, str]]) -> bytes:
    document = {"format": "omnix-portable-export-v1", "scope": ["sqlite", "brain_markdown_notes"],
                "excluded": ["credential_store", "brain_attachments", "brain_history", "webview_profiles"],
                "database_sha256": hashlib.sha256(database).hexdigest(),
                "database_b64": base64.b64encode(database).decode("ascii"), "notes": notes}
    payload = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_TOTAL:
        raise ValueError("export exceeds memory and file size limit")
    return payload


def create_encrypted_export(database: Path, vault: Path, destination: Path, passphrase: str) -> dict[str, int]:
    """Create one encrypted file, refusing to replace any existing destination."""
    salt, nonce = os.urandom(16), os.urandom(12)
    key = _key(passphrase, salt)
    db = _snapshot(database)
    notes = _notes(vault)
    payload = _document(db, notes)
    header = MAGIC + salt + nonce
    ciphertext = AESGCM(key).encrypt(nonce, payload, header)
    destination = destination.expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("encrypted export destination already exists")
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    # On failure retain the new partial file for inspection. Removing by
    # pathname could delete a replacement created after the handle was opened.
    with os.fdopen(fd, "wb") as stream:
        stream.write(header + ciphertext)
        stream.flush()
        os.fsync(stream.fileno())
    return {"notes": len(notes), "database_bytes": len(db), "encrypted_bytes": len(header) + len(ciphertext)}


def _read_archive(source: Path) -> bytes:
    """Read a bounded regular archive through a verified, non-redirected handle."""
    source = source.expanduser()
    if ".." in source.parts:
        raise ValueError("redirected encrypted export path")
    source = source.absolute()
    if os.name == "nt":
        _reject_windows_devices(source)
        fd = _windows_open_pinned_regular_file(source)
    else:
        fd = _open_posix_beneath(source, Path(source.anchor))
    with os.fdopen(fd, "rb") as stream:
        _require_private_regular_file(stream.fileno())
        if os.name == "nt" and _windows_final_path(stream) != source:
            raise ValueError("redirected encrypted export path")
        size = os.fstat(stream.fileno()).st_size
        if not len(MAGIC) + 44 <= size <= MAX_TOTAL + 100:
            raise ValueError("encrypted export size is invalid")
        blob = stream.read(MAX_TOTAL + 101)
    if len(blob) != size:
        raise ValueError("encrypted export changed or exceeded its size limit")
    return blob


def _verified_contents(source: Path, passphrase: str) -> tuple[dict[str, int], bytes, list[tuple[str, bytes]]]:
    """Authenticate every entry before permitting any staging write."""
    return _verified_blob(_read_archive(source), passphrase)


def _verified_blob(blob: bytes, passphrase: str) -> tuple[dict[str, int], bytes, list[tuple[str, bytes]]]:
    """Validate the exact bounded archive bytes already read from a pinned handle."""
    if not blob.startswith(MAGIC):
        raise ValueError("encrypted export format is invalid")
    salt, nonce = blob[len(MAGIC):len(MAGIC)+16], blob[len(MAGIC)+16:len(MAGIC)+28]
    try:
        plaintext = AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[len(MAGIC)+28:], blob[:len(MAGIC)+28])
    except InvalidTag:
        raise ValueError("encrypted export authentication failed") from None
    try:
        document = json.loads(plaintext)
    except (ValueError, UnicodeError):
        raise ValueError("encrypted export manifest is invalid") from None
    if not isinstance(document, dict) or \
            set(document) != {"format", "scope", "excluded", "database_sha256", "database_b64", "notes"} or \
            document["format"] != "omnix-portable-export-v1" or document["scope"] != ["sqlite", "brain_markdown_notes"] or \
            document["excluded"] != ["credential_store", "brain_attachments", "brain_history", "webview_profiles"] or \
            not isinstance(document["database_b64"], str) or \
            not isinstance(document["database_sha256"], str) or \
            not isinstance(document["notes"], list) or len(document["notes"]) > MAX_NOTES:
        raise ValueError("encrypted export manifest is invalid")
    database = base64.b64decode(document["database_b64"], validate=True)
    if len(database) > MAX_DB or hashlib.sha256(database).hexdigest() != document["database_sha256"]:
        raise ValueError("encrypted database digest is invalid")
    memory = sqlite3.connect(":memory:")
    try:
        memory.deserialize(database)
        if memory.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("encrypted database integrity check failed")
    finally:
        memory.close()
    seen: set[str] = set()
    note_bytes = 0
    notes: list[tuple[str, bytes]] = []
    for note in document["notes"]:
        if not isinstance(note, dict) or set(note) != {"path", "sha256", "content_b64"}:
            raise ValueError("encrypted Brain note manifest is invalid")
        path = note["path"]
        if not _portable_note_path(path) or not isinstance(note["content_b64"], str) or \
                not isinstance(note["sha256"], str) or path.casefold() in seen:
            raise ValueError("encrypted Brain note path is invalid")
        seen.add(path.casefold())
        content = base64.b64decode(note["content_b64"], validate=True)
        if len(content) > MAX_NOTE or hashlib.sha256(content).hexdigest() != note["sha256"]:
            raise ValueError("encrypted Brain note digest is invalid")
        note_bytes += len(content)
        if note_bytes > MAX_NOTES_TOTAL:
            raise ValueError("encrypted Brain note collection exceeds export limit")
        content.decode("utf-8")
        notes.append((path, content))
    return {"notes": len(seen), "database_bytes": len(database), "encrypted_bytes": len(blob)}, database, notes


def verify_encrypted_export(source: Path, passphrase: str) -> dict[str, int]:
    """Authenticate and check content in memory; never write a restored file."""
    return _verified_contents(source, passphrase)[0]


def stage_encrypted_export(source: Path, destination: Path, passphrase: str) -> dict[str, int]:
    """Restore verified data only into a new private staging directory.

    This does not modify a live OMNI-X database, vault or credential store.
    Failed writes leave a private incomplete stage for explicit inspection.
    """
    if os.name == "nt" and sys.version_info < (3, 13):
        # Earlier Windows Python versions ignore mkdir(0o700) and cannot
        # establish the private staging ACL through this implementation.
        raise RuntimeError("private Windows staging requires Python 3.13 or newer")
    metadata, database, notes = _verified_contents(source, passphrase)
    selected = destination.expanduser().absolute()
    parent = selected.parent
    if selected.exists() or selected.is_symlink() or getattr(selected, "is_junction", lambda: False)():
        raise FileExistsError("staging destination already exists")
    if (not parent.is_dir() or parent.is_symlink() or getattr(parent, "is_junction", lambda: False)()
            or parent.resolve(strict=True) != parent):
        raise ValueError("staging parent must be an existing ordinary directory")
    os.mkdir(selected, 0o700)
    try:
        # Pin the new directory on Windows against rename/reparse replacement
        # during writes. On POSIX its private mode limits other principals.
        from contextlib import nullcontext
        pinned = _windows_pin_directories(selected, selected) if os.name == "nt" else nullcontext()
        with pinned:
            brain_root = selected / "Brain"
            os.mkdir(brain_root, 0o700)
            vault = MarkdownVault(brain_root)
            for relative, content in notes:
                folder = brain_root
                for part in relative.split("/")[:-1]:
                    folder /= part
                    if not folder.exists():
                        os.mkdir(folder, 0o700)
                    if not folder.is_dir() or folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
                        raise ValueError("staging note directory is redirected")
                vault.create(relative, content.decode("utf-8"))
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            flags |= getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(selected / "omnix.sqlite3", flags, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(database)
                stream.flush()
                os.fsync(stream.fileno())
    except BaseException as error:
        raise RuntimeError("private staging is incomplete; inspect and remove that new directory before retrying") from error
    return metadata


def verify_staged_export(source: Path, staged_directory: Path, passphrase: str) -> dict[str, int]:
    """Compare an offline stage with every authenticated archive entry.

    This never promotes staged files into a live OMNI-X data directory.
    """
    metadata, database, notes = _verified_contents(source, passphrase)
    stage = staged_directory.expanduser().absolute()
    if (stage.is_symlink() or getattr(stage, "is_junction", lambda: False)()
            or not stage.is_dir() or stage.resolve(strict=True) != stage):
        raise ValueError("staged recovery directory is unavailable or redirected")
    if os.name != "nt" and stat.S_IMODE(stage.stat().st_mode) & 0o077:
        raise ValueError("staged recovery directory is not private")
    if {entry.name for entry in stage.iterdir()} != {"Brain", "omnix.sqlite3"}:
        raise ValueError("staged recovery contains missing or unexpected top-level entries")
    staged_db = stage / "omnix.sqlite3"
    if os.name == "nt":
        # Pin the parent and leaf against rename/reparse substitution while
        # reading. The Win32 leaf opener also rejects multiple hard links.
        with _windows_pin_directories(stage, stage):
            fd = _windows_open_pinned_regular_file(staged_db)
            with os.fdopen(fd, "rb") as stream:
                staged_bytes = stream.read(MAX_DB + 1)
    else:
        # Resolve the leaf relative to an opened directory, without following
        # symlinks. Check the opened inode rather than a prior path stat.
        directory_fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open("omnix.sqlite3", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory_fd)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError("staged database is redirected or has multiple links")
                staged_bytes = stream.read(MAX_DB + 1)
        finally:
            os.close(directory_fd)
    if staged_bytes != database:
        raise ValueError("staged database does not match the authenticated export")
    brain = stage / "Brain"
    if brain.is_symlink() or getattr(brain, "is_junction", lambda: False)() or not brain.is_dir():
        raise ValueError("staged Brain directory is redirected or unavailable")
    for internal in (brain / "attachments", brain / ".history"):
        if (internal.is_symlink() or getattr(internal, "is_junction", lambda: False)()
                or not internal.is_dir() or any(internal.iterdir())):
            raise ValueError("staged excluded Brain data is present or redirected")
    expected_dirs = {"."}
    for relative, _ in notes:
        parts = relative.split("/")[:-1]
        expected_dirs.update("/".join(parts[:index]) for index in range(1, len(parts) + 1))
    for folder, subdirs, files in os.walk(brain, followlinks=False):
        directory = Path(folder)
        relative_dir = directory.relative_to(brain).as_posix()
        if relative_dir not in expected_dirs and relative_dir not in {"attachments", ".history"}:
            raise ValueError("staged Brain contains an unexpected directory")
        for name in subdirs:
            child = directory / name
            if child.is_symlink() or getattr(child, "is_junction", lambda: False)():
                raise ValueError("staged Brain directory is redirected")
        if relative_dir in {"attachments", ".history"}:
            continue
        if any(not name.lower().endswith(".md") for name in files):
            raise ValueError("staged Brain contains an unexpected file")
    actual = _notes(brain)
    expected = sorted(notes, key=lambda item: item[0])
    if [(item["path"], base64.b64decode(item["content_b64"], validate=True)) for item in actual] != expected:
        raise ValueError("staged Brain notes do not match the authenticated export")
    return metadata


def preview_staged_recovery(source: Path, staged_directory: Path, passphrase: str) -> dict[str, int | bool]:
    """Inspect an exact offline stage and a recognised OMNI-X core schema.

    This is read-only. It neither opens the staged database with write access
    nor points a live OMNI-X runtime at the recovered directory.
    """
    metadata = verify_staged_export(source, staged_directory, passphrase)
    _verified, database, _notes_data = _verified_contents(source, passphrase)
    memory = sqlite3.connect(":memory:")
    try:
        memory.deserialize(database)
        memory.execute("PRAGMA query_only=ON")
        required = {
            "sessions": ({"id", "title"}, "PRAGMA table_info(sessions)", "SELECT COUNT(*) FROM sessions"),
            "messages": ({"id", "session_id", "role", "content"}, "PRAGMA table_info(messages)", "SELECT COUNT(*) FROM messages"),
            "jobs": ({"id", "state"}, "PRAGMA table_info(jobs)", "SELECT COUNT(*) FROM jobs"),
        }
        counts = {}
        for name, (columns, schema_query, count_query) in required.items():
            actual = {row[1] for row in memory.execute(schema_query)}
            if not columns <= actual:
                raise ValueError("offline recovery snapshot lacks a recognised OMNI-X core schema")
            counts[name] = int(memory.execute(count_query).fetchone()[0])
        return {**metadata, "core_schema_recognised": True,
                "sessions": counts["sessions"], "messages": counts["messages"], "jobs": counts["jobs"]}
    finally:
        memory.close()


# Only these fixed, user-visible record fields participate in the comparison.
# IDs and contents are used in memory and never returned to the UI.
CORE_COMPARISON_FIELDS = {
    "sessions": ("title",),
    "messages": ("session_id", "role", "content"),
    "jobs": ("state",),
}
MAX_COMPARISON_ROWS = 100_000
CORE_COMPARISON_QUERIES = {
    "sessions": "SELECT id, title FROM sessions",
    "messages": "SELECT id, session_id, role, content FROM messages",
    "jobs": "SELECT id, state FROM jobs",
}


def _core_record_fingerprints(connection: sqlite3.Connection, table: str, count: int) -> dict | None:
    query = CORE_COMPARISON_QUERIES[table]
    if count > MAX_COMPARISON_ROWS:
        return None
    records = {}
    for row in connection.execute(query):
        ident = (type(row[0]).__name__, row[0])
        if row[0] is None or ident in records:
            return None
        # SQLite values are primitive types. repr preserves their type and
        # boundaries, including embedded NULs and blobs, within this process.
        records[ident] = hashlib.sha256(repr(row[1:]).encode("utf-8")).digest()
    return records


def _core_record_comparison(snapshots: tuple[bytes, bytes], counts: list[dict]) -> dict:
    fingerprints = []
    for snapshot, row_counts in zip(snapshots, counts):
        connection = sqlite3.connect(":memory:")
        try:
            connection.deserialize(snapshot)
            connection.execute("PRAGMA query_only=ON")
            fingerprints.append({name: _core_record_fingerprints(connection, name, row_counts[name])
                                 for name in CORE_COMPARISON_FIELDS})
        finally:
            connection.close()
    result = {}
    for name, fields in CORE_COMPARISON_FIELDS.items():
        current, recovered = (item[name] for item in fingerprints)
        if current is None or recovered is None:
            result[name] = {"available": False, "reason": "row_limit_or_invalid_identity", "fields": list(fields)}
            continue
        common = current.keys() & recovered.keys()
        same = sum(current[key] == recovered[key] for key in common)
        result[name] = {"available": True, "fields": list(fields),
                        "current_only": len(current.keys() - recovered.keys()),
                        "recovered_only": len(recovered.keys() - current.keys()),
                        "same": same, "different": len(common) - same}
    return result


def compare_staged_recovery(source: Path, staged_directory: Path, passphrase: str,
                            database: Path, vault: Path) -> dict[str, object]:
    """Compare an authenticated offline stage with current data without modifying either."""
    preview = preview_staged_recovery(source, staged_directory, passphrase)
    _metadata, recovered, recovered_notes = _verified_contents(source, passphrase)
    current = _snapshot(database)
    counts = []
    for snapshot in (current, recovered):
        connection = sqlite3.connect(":memory:")
        try:
            connection.deserialize(snapshot)
            connection.execute("PRAGMA query_only=ON")
            counts.append({name: int(connection.execute(query).fetchone()[0]) for name, query in (
                ("sessions", "SELECT COUNT(*) FROM sessions"),
                ("messages", "SELECT COUNT(*) FROM messages"),
                ("jobs", "SELECT COUNT(*) FROM jobs"),
            )})
        finally:
            connection.close()
    existing = {note["path"]: note["sha256"] for note in _notes(vault)}
    incoming = {path: hashlib.sha256(content).hexdigest() for path, content in recovered_notes}
    common = existing.keys() & incoming.keys()
    return {"stage_verified": bool(preview["core_schema_recognised"]),
            "database_records": _core_record_comparison((current, recovered), counts),
            "database_counts": {name: {"current": counts[0][name], "recovered": counts[1][name]}
                                for name in counts[0]},
            "notes": {"current_only": len(existing.keys() - incoming.keys()),
                      "recovered_only": len(incoming.keys() - existing.keys()),
                      "same": sum(existing[path] == incoming[path] for path in common),
                      "different": sum(existing[path] != incoming[path] for path in common)},
            "live_data_modified": False}


def plan_offline_recovery(source: Path, staged_directory: Path, passphrase: str,
                          database: Path, vault: Path) -> dict[str, object]:
    """Describe the verified recovery boundary and rollback prerequisites without writing."""
    comparison = compare_staged_recovery(source, staged_directory, passphrase, database, vault)
    return {"comparison": comparison, "live_cutover_supported": False,
            "included": ["sqlite", "brain_markdown_notes"],
            "excluded": ["credential_store", "brain_attachments", "brain_history", "webview_profiles"],
            "rollback_prerequisites": [
                "Keep the current database and Brain data intact.",
                "Before any future cutover, create and verify a separate current export.",
                "Retain the original data directory until restored data is independently verified.",
            ], "writes_performed": False}


def recovery_rollback_manifest(source: Path, staged_directory: Path, passphrase: str,
                               rollback_archive: Path, rollback_passphrase: str, *,
                               current_database: Path | None = None,
                               current_vault: Path | None = None) -> dict[str, object]:
    """Verify both recovery and a separate rollback archive before producing a local receipt."""
    if source.samefile(rollback_archive):
        raise ValueError("rollback archive must be a separate file")
    verify_staged_export(source, staged_directory, passphrase)
    _, database, notes = _verified_contents(source, passphrase)
    _, rollback_db, rollback_notes = _verified_contents(rollback_archive, rollback_passphrase)

    def fingerprint(snapshot: bytes, entries: list[tuple[str, bytes]]) -> str:
        manifest = {"database": hashlib.sha256(snapshot).hexdigest(),
                    "notes": sorted((path, hashlib.sha256(content).hexdigest()) for path, content in entries)}
        return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    if (current_database is None) != (current_vault is None):
        raise ValueError("current database and vault must be provided together")
    current_match = {}
    if current_database is not None and current_vault is not None:
        current_notes = [(item["path"], base64.b64decode(item["content_b64"], validate=True))
                         for item in _notes(current_vault)]
        current_match["rollback_matches_current_snapshot"] = (
            fingerprint(_snapshot(current_database), current_notes) == fingerprint(rollback_db, rollback_notes)
        )

    return {"format": "omnix-offline-recovery-receipt-v1", "stage_verified": True,
            **current_match,
            "recovery_content_sha256": fingerprint(database, notes),
            "rollback_content_sha256": fingerprint(rollback_db, rollback_notes),
            "rollback_notes": len(rollback_notes), "live_cutover_supported": False,
            "writes_performed": False,
            "scope": ["sqlite", "brain_markdown_notes"],
            "excluded": ["credential_store", "brain_attachments", "brain_history", "webview_profiles"]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Encrypted, partial OMNI-X export; no live restore or credential portability")
    action = parser.add_subparsers(dest="action", required=True)
    export = action.add_parser("export", help="encrypt SQLite and Brain Markdown notes only")
    export.add_argument("--database", type=Path, required=True)
    export.add_argument("--vault", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    rekey = action.add_parser("rekey", help="create a separately verified copy with a new passphrase")
    rekey.add_argument("--input", type=Path, required=True)
    rekey.add_argument("--output", type=Path, required=True)
    verify = action.add_parser("verify", help="authenticate and check an export without restoring")
    verify.add_argument("--input", type=Path, required=True)
    stage = action.add_parser("stage", help="restore into a new private directory without touching live OMNI-X data")
    stage.add_argument("--input", type=Path, required=True)
    stage.add_argument("--output-directory", type=Path, required=True)
    staged_check = action.add_parser("verify-stage", help="compare an offline stage with its authenticated export")
    staged_check.add_argument("--input", type=Path, required=True)
    staged_check.add_argument("--staged-directory", type=Path, required=True)
    preview = action.add_parser("preview-stage", help="read-only core-schema and count preview of an exact offline stage")
    preview.add_argument("--input", type=Path, required=True)
    preview.add_argument("--staged-directory", type=Path, required=True)
    compare = action.add_parser("compare-stage", help="compare verified recovery with current data without writing")
    compare.add_argument("--input", type=Path, required=True)
    compare.add_argument("--staged-directory", type=Path, required=True)
    compare.add_argument("--database", type=Path, required=True)
    compare.add_argument("--vault", type=Path, required=True)
    plan = action.add_parser("plan-stage", help="review recovery scope and rollback prerequisites without writing")
    plan.add_argument("--input", type=Path, required=True)
    plan.add_argument("--staged-directory", type=Path, required=True)
    plan.add_argument("--database", type=Path, required=True)
    plan.add_argument("--vault", type=Path, required=True)
    receipt = action.add_parser("verify-rollback", help="verify an offline stage and a separate rollback archive")
    receipt.add_argument("--input", type=Path, required=True)
    receipt.add_argument("--staged-directory", type=Path, required=True)
    receipt.add_argument("--rollback-archive", type=Path, required=True)
    receipt.add_argument("--database", type=Path, help="compare rollback with current SQLite snapshot")
    receipt.add_argument("--vault", type=Path, help="compare rollback with current Brain notes")
    args = parser.parse_args()
    if args.action == "verify-rollback" and bool(args.database) != bool(args.vault):
        parser.error("--database and --vault must be supplied together")
    password = getpass.getpass("Export passphrase: ")
    if args.action == "export":
        if password != getpass.getpass("Confirm passphrase: "):
            parser.error("passphrases differ")
        result = create_encrypted_export(args.database, args.vault, args.output, password)
    elif args.action == "rekey":
        from .backup_rekey import preview_archive_rekey, rekey_encrypted_export
        preview = preview_archive_rekey(args.input, password)
        print("Authenticated source SHA-256:", preview["archive_sha256"])
        print("New encrypted file:", args.output)
        print("The original remains usable with its original passphrase.")
        if input("Create this new encrypted copy? Type CREATE to continue: ") != "CREATE":
            parser.error("archive rotation cancelled")
        new_password = getpass.getpass("New passphrase: ")
        if new_password != getpass.getpass("Confirm new passphrase: "):
            parser.error("passphrases differ")
        result = rekey_encrypted_export(args.input, args.output, password, new_password, preview["archive_sha256"])
    elif args.action == "verify":
        result = verify_encrypted_export(args.input, password)
    elif args.action == "stage":
        result = stage_encrypted_export(args.input, args.output_directory, password)
    elif args.action == "verify-stage":
        result = verify_staged_export(args.input, args.staged_directory, password)
    elif args.action == "compare-stage":
        result = compare_staged_recovery(args.input, args.staged_directory, password, args.database, args.vault)
    elif args.action == "plan-stage":
        result = plan_offline_recovery(args.input, args.staged_directory, password, args.database, args.vault)
    elif args.action == "verify-rollback":
        rollback_password = getpass.getpass("Rollback archive passphrase: ")
        result = recovery_rollback_manifest(args.input, args.staged_directory, password,
                                            args.rollback_archive, rollback_password,
                                            current_database=args.database, current_vault=args.vault)
    else:
        result = preview_staged_recovery(args.input, args.staged_directory, password)
    print(json.dumps({"scope": "SQLite and Brain Markdown notes only; no live cutover", **result,
                      **({"staged_exact_match": True} if args.action in {"verify-stage", "preview-stage"} else {})}, sort_keys=True))


if __name__ == "__main__":
    main()
