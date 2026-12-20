"""Bounded read-only enumeration for explicitly extended Brain searches."""
from __future__ import annotations

import os
import stat
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from .brain import VaultError, _reject_windows_devices, _windows_pin_directories

MAX_NOTES = 10_000
MAX_ENTRIES = 20_000
MAX_DIRECTORIES = 512
MAX_DEPTH = 12


@contextmanager
def _open_search_directory(root: Path, directory: Path):
    """Open an existing directory without following redirects or creating it."""
    if not root.is_absolute() or not directory.is_relative_to(root):
        raise VaultError("Brain search directory is outside the vault")
    if os.name == "nt":
        _reject_windows_devices(directory)
        with _windows_pin_directories(root, directory, create_missing=False):
            yield directory
        return
    if (not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY")
            or os.open not in os.supports_dir_fd or os.scandir not in os.supports_fd):
        raise VaultError("Secure Brain search enumeration is unavailable")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root.anchor, flags)
    try:
        for part in directory.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def extended_note_listing(root: Path) -> tuple[list[dict], bool]:
    """List ordinary notes within fixed traversal limits, excluding history.

    Each directory is pinned while enumerated. Content is never opened here.
    Redirected entries are excluded and note reads still use vault safeguards.
    A true limit flag means the listing may be incomplete.
    """
    pending = deque([(root, 0)])
    notes: list[dict] = []
    entries_seen = 0
    directories_seen = 0
    limited = False
    while pending:
        if directories_seen >= MAX_DIRECTORIES or entries_seen >= MAX_ENTRIES or len(notes) >= MAX_NOTES:
            limited = True
            break
        directory, depth = pending.popleft()
        directories_seen += 1
        try:
            with _open_search_directory(root, directory) as source, os.scandir(source) as entries:
                for entry in entries:
                    if entries_seen >= MAX_ENTRIES or len(notes) >= MAX_NOTES:
                        limited = True
                        break
                    entries_seen += 1
                    path = directory / entry.name
                    relative = path.relative_to(root).as_posix()
                    if depth == 0 and entry.name.casefold() == ".history":
                        continue
                    if (len(relative) > 400 or any(c in relative for c in "\\:")
                            or any(ord(c) < 32 or ord(c) == 127 for c in relative)):
                        limited = True
                        continue
                    try:
                        # Windows DirEntry.stat does not provide a link count.
                        info = os.stat(path, follow_symlinks=False) if os.name == "nt" else entry.stat(follow_symlinks=False)
                    except OSError:
                        limited = True
                        continue
                    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if depth >= MAX_DEPTH or directories_seen + len(pending) >= MAX_DIRECTORIES:
                            limited = True
                        else:
                            pending.append((path, depth + 1))
                    elif stat.S_ISREG(info.st_mode) and path.suffix.lower() == ".md":
                        if info.st_nlink != 1:
                            continue
                        notes.append({"path": relative, "size": info.st_size, "updated": info.st_mtime_ns})
        except (OSError, ValueError):
            limited = True
    notes.sort(key=lambda item: item["path"])
    return notes, limited
