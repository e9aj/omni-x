"""Read-only diagnosis of expected entries in an offline recovery stage."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path

from .backup_review import _local_absolute_path
from .brain import (_reject_windows_devices, _require_private_regular_file,
                    _windows_open_pinned_regular_file, _windows_pin_directories)
from .native_browser import _windows_final_path
from .portable_backup import MAX_DB, MAX_NOTE, _read_archive, _verified_blob

PAGE_SIZE = 50


def _path(value: object) -> Path:
    if not _local_absolute_path(value):
        raise ValueError("Invalid recovery path.")
    path = Path(value)
    if ".." in path.parts or any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
                                 for part in (path, *path.parents)):
        raise ValueError("Redirected recovery path.")
    if os.name == "nt":
        _reject_windows_devices(path)
    return path


@contextmanager
def _private_stage(stage: Path):
    if os.name == "nt":
        with _windows_pin_directories(stage, stage, create_missing=False):
            yield None
        return
    if not all(hasattr(os, name) for name in ("O_DIRECTORY", "O_NOFOLLOW")):
        raise ValueError("Secure directory access is unavailable.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(stage.anchor, flags)
    try:
        for component in stage.parts[1:]:
            next_fd = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        if stat.S_IMODE(os.fstat(fd).st_mode) & 0o077:
            raise ValueError("Recovery directory is not private.")
        yield fd
    finally:
        os.close(fd)


def _read_entry(stage: Path, root_fd: int | None, relative: str, limit: int) -> bytes:
    path = stage.joinpath(*relative.split("/"))
    if os.name == "nt":
        _reject_windows_devices(path)
        with _windows_pin_directories(stage, path.parent, create_missing=False):
            fd = _windows_open_pinned_regular_file(path, deny_write_sharing=True)
            with os.fdopen(fd, "rb") as stream:
                _require_private_regular_file(stream.fileno())
                if _windows_final_path(stream) != path:
                    raise ValueError("Redirected recovery entry.")
                return stream.read(limit + 1)
    if root_fd is None:
        raise ValueError("Secure directory access is unavailable.")
    directory = os.dup(root_fd)
    try:
        parts = relative.split("/")
        for component in parts[:-1]:
            next_fd = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = next_fd
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            _require_private_regular_file(stream.fileno())
            return stream.read(limit + 1)
    finally:
        os.close(directory)


def _state(stage: Path, root_fd: int | None, relative: str, expected: bytes, limit: int) -> str:
    try:
        actual = _read_entry(stage, root_fd, relative, limit)
    except FileNotFoundError:
        return "missing"
    except (OSError, ValueError):
        return "unavailable"
    return "match" if actual == expected else "different"


def diagnose_backup_stage(body: dict, database: Path, vault: Path) -> dict:
    """Compare only authenticated expected entries. Never repair or enumerate the stage."""
    required = {"archive", "stage", "passphrase", "offset"}
    bound = {"snapshot"}
    if not isinstance(body, dict) or set(body) not in (required, required | bound):
        raise ValueError("Invalid stage diagnosis request.")
    offset = body["offset"]
    if type(offset) is not int or not 0 <= offset <= 1000 or offset % PAGE_SIZE or (offset and "snapshot" not in body):
        raise ValueError("Invalid stage diagnosis page.")
    if "snapshot" in body and (not isinstance(body["snapshot"], str) or len(body["snapshot"]) != 64
                                or any(c not in "0123456789abcdef" for c in body["snapshot"])):
        raise ValueError("Invalid stage diagnosis snapshot.")
    archive, stage = _path(body["archive"]), _path(body["stage"])
    password = body["passphrase"]
    if not isinstance(password, str) or not 12 <= len(password) <= 1024:
        raise ValueError("Invalid archive passphrase.")
    protected = (database.resolve().parent, vault.resolve())
    if any(stage == root or root in stage.parents or stage in root.parents for root in protected):
        raise ValueError("Recovery directory overlaps live data.")
    if stage == archive or stage in archive.parents:
        raise ValueError("Recovery directory overlaps archive.")
    try:
        blob = _read_archive(archive)
        _, db, notes = _verified_blob(blob, password)
        with _private_stage(stage) as root_fd:
            database_state = _state(stage, root_fd, "omnix.sqlite3", db, MAX_DB)
            counts = dict.fromkeys(("match", "missing", "different", "unavailable"), 0)
            differences = []
            for name, content in sorted(notes):
                if name.split("/")[0].casefold() in {"attachments", ".history"}:
                    state = "unavailable"
                else:
                    state = _state(stage, root_fd, "Brain/" + name, content, MAX_NOTE)
                counts[state] += 1
                if state != "match":
                    differences.append({"path": name, "state": state})
        snapshot = hashlib.sha256(repr((hashlib.sha256(blob).hexdigest(), database_state, differences)).encode()).hexdigest()
        if "snapshot" in body and body["snapshot"] != snapshot:
            raise ValueError("Stage diagnosis changed.")
        if offset and offset >= len(differences):
            raise ValueError("Stage diagnosis page is outside the result.")
        return {"database_state": database_state, "notes": counts, "snapshot": snapshot,
                "differences": differences[offset:offset + PAGE_SIZE], "offset": offset,
                "next_offset": offset + PAGE_SIZE if offset + PAGE_SIZE < len(differences) else None,
                "writes_performed": False, "full_stage_verified": False}
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Stage diagnosis could not be authenticated or completed, or its results changed. No files were changed.") from None
