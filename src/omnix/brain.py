"""Portable, local-first Markdown vault for OMNI-X Brain."""

from __future__ import annotations

import os
import tempfile
import uuid
import re
import base64
import hashlib
import posixpath
import stat
import errno
from contextlib import contextmanager, nullcontext
from pathlib import Path

from .native_browser import _open_posix_beneath, _windows_final_path


class VaultError(ValueError):
    pass


def _reject_windows_devices(path: Path) -> None:
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", *(f"{p}{d}" for p in ("COM", "LPT") for d in "123456789¹²³")}
    for component in (path.parts[1:] if path.anchor else path.parts):
        if ":" in component or component.rstrip(" .").split(".", 1)[0].upper() in reserved:
            raise VaultError("invalid Brain file path")


@contextmanager
def _windows_pin_directories(root: Path, *directories: Path, create_missing: bool = True):
    """Prevent ancestor replacement while pathname-based writes are in flight.

    Each ancestor is opened without FILE_SHARE_DELETE and checked using the
    opened handle. Windows therefore refuses directory rename/deletion until
    the last handle closes. Reparse points are rejected, never traversed.
    """
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    information = kernel.GetFileInformationByHandleEx
    information.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    information.restype = wintypes.BOOL

    class AttributeTagInfo(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("tag", wintypes.DWORD)]

    # Build all paths before acquiring handles. Open parents before children;
    # all handles remain open until every read, write and rename is finished.
    paths = set()
    for directory in directories:
        if not directory.is_relative_to(root):
            raise VaultError("Brain directory escapes the vault")
        current = directory
        while True:
            paths.add(current)
            if current == current.parent:
                break
            current = current.parent
    handles = []
    try:
        for directory in sorted(paths, key=lambda p: (len(p.parts), str(p).casefold())):
            if create_missing and directory != directory.parent:
                try:
                    directory.mkdir(exist_ok=True)
                except FileExistsError:
                    pass
            # Attribute-only access is exempt from Windows sharing checks;
            # include FILE_LIST_DIRECTORY so denying FILE_SHARE_DELETE binds.
            handle = create(str(directory), 0x1 | 0x80, 0x1 | 0x2, None, 3,
                            0x02000000 | 0x00200000, None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            handles.append(handle)
            info = AttributeTagInfo()
            if not information(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not (info.attributes & 0x10) or info.attributes & 0x400:
                raise VaultError("Brain directory is redirected or not a directory")
        yield
    finally:
        for handle in reversed(handles):
            close(handle)


@contextmanager
def _posix_directory(root: Path, directory: Path, *, create_root: bool = False):
    """Open each component without following links, retaining the final dirfd.

    A dirfd anchors operations to the opened directory. It does not prevent
    another process moving that directory outside the vault after it is opened.
    """
    required = ("O_DIRECTORY", "O_NOFOLLOW")
    if (not all(hasattr(os, name) for name in required) or os.open not in os.supports_dir_fd
            or os.mkdir not in os.supports_dir_fd or os.unlink not in os.supports_dir_fd
            or os.rename not in os.supports_dir_fd):
        raise VaultError("secure Brain directory operations are unavailable")
    if not directory.is_relative_to(root) or not root.is_absolute():
        raise VaultError("Brain directory escapes the vault")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root.anchor, flags)
    try:
        parts = directory.parts[1:]
        root_depth = len(root.parts) - 1
        for index, component in enumerate(parts):
            try:
                try:
                    next_fd = os.open(component, flags, dir_fd=fd)
                except FileNotFoundError:
                    if index < root_depth and not create_root:
                        raise
                    try:
                        os.mkdir(component, mode=0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                    next_fd = os.open(component, flags, dir_fd=fd)
            except OSError as exc:
                if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                    raise VaultError("Brain directory is redirected or not a directory") from exc
                raise
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


def _posix_write_file(directory_fd: int, name: str, data: bytes, *, create_only: bool) -> None:
    """Publish bytes under a directory handle, without following leaf links."""
    name_to_open = name if create_only else f".omnix-{uuid.uuid4().hex}.tmp"
    fd = os.open(name_to_open, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=directory_fd)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        if not create_only:
            os.replace(name_to_open, name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
    finally:
        if not create_only:
            try:
                os.unlink(name_to_open, dir_fd=directory_fd)
            except FileNotFoundError:
                pass


def _posix_read_file(directory_fd: int, name: str) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as source:
        _require_private_regular_file(source.fileno())
        data = source.read(5_000_001)
    if len(data) > 5_000_000:
        raise VaultError("Brain file exceeds the 5 MB read limit")
    return data


def _windows_open_pinned_regular_file(path: Path, *, deny_write_sharing: bool = False) -> int:
    """Open a note without reparse traversal and block rename while reading.

    Python's pathname-based ``os.open`` shares delete access on Windows, so a
    checked file can otherwise be moved after its final path is inspected.
    The Win32 handle denies delete sharing for the duration of the read.
    Callers copying executable code can also deny write sharing.
    """
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class FileTime(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    class ByHandleFileInformation(ctypes.Structure):
        _fields_ = [
            ("attributes", wintypes.DWORD), ("creation", FileTime),
            ("access", FileTime), ("write", FileTime),
            ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD),
            ("size_low", wintypes.DWORD), ("links", wintypes.DWORD),
            ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                       wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    get_info = kernel.GetFileInformationByHandle
    get_info.argtypes = (wintypes.HANDLE, ctypes.POINTER(ByHandleFileInformation))
    get_info.restype = wintypes.BOOL
    get_type = kernel.GetFileType
    get_type.argtypes = (wintypes.HANDLE,)
    get_type.restype = wintypes.DWORD
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL

    invalid = ctypes.c_void_p(-1).value
    share = 0x1 if deny_write_sharing else 0x1 | 0x2
    handle = create(str(path), 0x80000000, share, None, 3,
                    0x00200000 | 0x08000000, None)
    handle_value = handle.value if hasattr(handle, "value") else handle
    if handle_value == invalid:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = ByHandleFileInformation()
        if not get_info(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if get_type(handle) != 1 or info.attributes & (0x10 | 0x40 | 0x400) or info.links != 1:
            raise VaultError("Brain file is redirected or has multiple links")
        fd = msvcrt.open_osfhandle(handle_value, os.O_RDONLY | os.O_BINARY)
        handle = None
        return fd
    finally:
        if handle is not None:
            close(handle)


def _require_private_regular_file(fd: int) -> None:
    """Do not read or snapshot content also linked outside the vault."""
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        raise VaultError("Brain file must be a regular file")
    if info.st_nlink != 1:
        raise VaultError("Brain file has multiple links or an unverifiable link count")


def _lexical_child(root: Path, relative: str) -> Path:
    """Keep the requested name; resolving links here can redirect a write."""
    supplied = Path(relative)
    if ".." in supplied.parts or (supplied.anchor and not supplied.is_absolute()):
        raise VaultError("Brain path contains traversal")
    candidate = root / supplied
    if not candidate.is_relative_to(root):
        raise VaultError("Brain path escapes its permitted directory")
    return candidate


def _reject_leaf_redirect(info: os.stat_result) -> None:
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise VaultError("Brain file is redirected")


class MarkdownVault:
    """Keep Markdown as the source of truth with strict root containment."""

    def __init__(self, root: Path, *, create: bool = True):
        self.root = root.expanduser().resolve(strict=not create)
        self.attachments = self.root / "attachments"
        self.history_root = self.root / ".history"
        if not create:
            # Read-only callers must not create vault directories as a side effect.
            if os.name == "nt":
                with _windows_pin_directories(self.root, self.root, create_missing=False):
                    pass
            else:
                with _posix_directory(self.root, self.root):
                    pass
            return
        if os.name == "nt":
            with _windows_pin_directories(self.root, self.attachments, self.history_root):
                pass
        else:
            with _posix_directory(self.root, self.attachments, create_root=True):
                pass
            with _posix_directory(self.root, self.history_root, create_root=True):
                pass
        # Internal storage must not be redirected through a symlink or Windows
        # junction. These checks prevent an already-linked directory from
        # exposing external data; they do not eliminate later replacement races.
        for internal in (self.attachments, self.history_root):
            is_junction = getattr(internal, "is_junction", lambda: False)
            if internal.is_symlink() or is_junction() or internal.resolve().parent != self.root:
                raise VaultError("Brain internal directory is redirected")

    def _path(self, relative: str, *, allow_missing: bool = False) -> Path:
        if not isinstance(relative, str) or not relative.strip() or len(relative) > 400:
            raise VaultError("note path is invalid")
        if os.name == "nt":
            _reject_windows_devices(Path(relative))
        candidate = _lexical_child(self.root, relative)
        if candidate.is_relative_to(self.history_root):
            raise VaultError("Brain history is not a note path")
        if not allow_missing and not candidate.is_file():
            raise FileNotFoundError(relative)
        if candidate.suffix.lower() != ".md":
            raise VaultError("Brain notes must use the .md extension")
        return candidate

    def list_notes(self) -> list[dict[str, object]]:
        notes = []
        for path in self.root.rglob("*.md"):
            resolved = path.resolve()
            if not resolved.is_relative_to(self.root) or resolved.is_relative_to(self.history_root):
                continue
            if path.is_file():
                metadata = path.stat()
                notes.append({"path": path.relative_to(self.root).as_posix(), "size": metadata.st_size, "updated": metadata.st_mtime})
        return sorted(notes, key=lambda item: str(item["path"]))[:1000]

    def read(self, relative: str, *, max_bytes: int = 5_000_000) -> str:
        if type(max_bytes) is not int or not 1 <= max_bytes <= 5_000_000:
            raise VaultError("Brain read limit is invalid")
        path = self._path(relative)
        if max_bytes == 5_000_000:
            return self._read_opened(path, history=False)
        return self._read_opened(path, history=False, max_bytes=max_bytes)

    def _read_opened(self, path: Path, *, history: bool, max_bytes: int = 5_000_000) -> str:
        """Read only a bounded regular file whose opened handle stays in the vault."""
        if type(max_bytes) is not int or not 1 <= max_bytes <= 5_000_000:
            raise VaultError("Brain read limit is invalid")
        if os.name == "nt":
            _reject_windows_devices(path)
        # Keep every Windows ancestor open without delete sharing for the full
        # handle verification and read. The final file handle alone prevents
        # leaf replacement, but does not prevent its parent from being moved.
        pinned = _windows_pin_directories(self.root, path.parent, create_missing=False) if os.name == "nt" else nullcontext()
        with pinned:
            fd = (_windows_open_pinned_regular_file(path) if os.name == "nt"
                  else _open_posix_beneath(path, self.root))
            with os.fdopen(fd, "rb") as source:
                _require_private_regular_file(source.fileno())
                if os.name == "nt":
                    opened = _windows_final_path(source)
                    if opened != path or not opened.is_relative_to(self.root) or (history and opened.parent != self.history_root) or (not history and opened.is_relative_to(self.history_root)):
                        raise VaultError("opened Brain file is outside its permitted directory")
                content = source.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise VaultError("Brain file exceeds the 5 MB read limit" if max_bytes == 5_000_000
                             else "Brain file exceeds the read limit")
        return content.decode("utf-8")

    def write(self, relative: str, content: str) -> str:
        if not isinstance(content, str) or len(content.encode("utf-8")) > 5_000_000:
            raise VaultError("note exceeds the 5 MB write limit")
        path = self._path(relative, allow_missing=True)
        if os.name == "nt":
            with _windows_pin_directories(self.root, path.parent, self.history_root):
                return self._write_pinned(path, content)
        with _posix_directory(self.root, path.parent) as directory:
            try:
                previous = _posix_read_file(directory, path.name)
            except FileNotFoundError:
                previous = None
            if previous is not None:
                history_name = f"{self._history_key(path)}.{uuid.uuid4().hex}.md"
                with _posix_directory(self.root, self.history_root) as history:
                    _posix_write_file(history, history_name, previous, create_only=True)
            _posix_write_file(directory, path.name, content.encode("utf-8"), create_only=False)
        return path.relative_to(self.root).as_posix()

    def _write_pinned(self, path: Path, content: str) -> str:
        try:
            existing = path.lstat()
        except FileNotFoundError:
            existing = None
        if existing is not None:
            _reject_leaf_redirect(existing)
            history_path = self.history_root / f"{self._history_key(path)}.{uuid.uuid4().hex}.md"
            previous = self._read_opened(path, history=False)
            with history_path.open("x", encoding="utf-8", newline="") as history:
                history.write(previous)
        fd, temporary = tempfile.mkstemp(prefix=f".omnix-{uuid.uuid4().hex}-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return path.relative_to(self.root).as_posix()

    def create(self, relative: str, content: str) -> str:
        """Create a new note without replacing an existing path."""
        if not isinstance(content, str) or len(content.encode("utf-8")) > 5_000_000:
            raise VaultError("note exceeds the 5 MB write limit")
        path = self._path(relative, allow_missing=True)
        if os.name == "nt":
            with _windows_pin_directories(self.root, path.parent):
                return self._create_pinned(path, content)
        try:
            with _posix_directory(self.root, path.parent) as directory:
                _posix_write_file(directory, path.name, content.encode("utf-8"), create_only=True)
        except FileExistsError:
            raise VaultError("a note with this path already exists") from None
        return path.relative_to(self.root).as_posix()

    def _create_pinned(self, path: Path, content: str) -> str:
        try:
            with path.open("x", encoding="utf-8", newline="") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError:
            raise VaultError("a note with this path already exists") from None
        return path.relative_to(self.root).as_posix()

    def history(self, relative: str) -> list[dict[str, object]]:
        path = self._path(relative)
        prefix = self._history_key(path) + "."
        legacy = path.relative_to(self.root).as_posix().replace('/', '__') + "."
        entries = list(self.history_root.glob(prefix + "*.md")) + list(self.history_root.glob(legacy + "*.md"))
        return [{"path": item.name, "size": item.stat().st_size, "updated": item.stat().st_mtime, "restorable": item.name.startswith(prefix)}
                for item in sorted(entries, key=lambda item: item.stat().st_mtime, reverse=True)[:100] if not item.is_symlink() and item.resolve().parent == self.history_root]

    def _history_key(self, path: Path) -> str:
        return hashlib.sha256(path.relative_to(self.root).as_posix().encode("utf-8")).hexdigest()

    def read_history(self, relative: str, version: str) -> str:
        path = self._path(relative)
        if not isinstance(version, str) or not re.fullmatch(re.escape(self._history_key(path)) + r"\.[0-9a-f]{32}\.md", version):
            raise VaultError("history version does not belong to this note")
        source = self.history_root / version
        if source.is_symlink() or source.resolve().parent != self.history_root or not source.is_file():
            raise VaultError("history version unavailable")
        return self._read_opened(source, history=True)

    def search(self, query: str) -> list[dict[str, str]]:
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise VaultError("search query is invalid")
        needle = query.casefold()
        results = []
        for item in self.list_notes():
            path = str(item["path"])
            content = self.read(path)
            position = content.casefold().find(needle)
            if position >= 0 or needle in path.casefold():
                start = max(0, position - 100) if position >= 0 else 0
                results.append({"path": path, "snippet": content[start:start + 300]})
        return results[:100]

    def graph(self) -> dict[str, object]:
        """Build a bounded local wikilink graph and report unresolved references."""
        notes = {str(item["path"]): item for item in self.list_notes()}
        edges: list[dict[str, str]] = []
        unresolved: list[dict[str, str]] = []
        seen_edges: set[tuple[str, str]] = set()
        seen_unresolved: set[tuple[str, str]] = set()
        pattern = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
        for path in sorted(notes):
            fence: str | None = None
            for line in self.read(path).splitlines():
                stripped = line.lstrip()
                marker = re.match(r"(`{3,}|~{3,})", stripped)
                if marker:
                    token = marker.group(1)
                    if fence is None:
                        fence = token
                    elif token[0] == fence[0] and len(token) >= len(fence):
                        fence = None
                    continue
                if fence:
                    continue
                for match in pattern.finditer(line):
                    raw = match.group(1).strip().replace("\\", "/")
                    if not raw or len(raw) > 400 or raw.startswith("/"):
                        continue
                    name = raw if raw.lower().endswith(".md") else raw + ".md"
                    root_target = posixpath.normpath(name)
                    local_target = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
                    candidates = [candidate for candidate in (root_target, local_target) if candidate != ".." and not candidate.startswith("../")]
                    target = next((candidate for candidate in candidates if candidate in notes), None)
                    pair = (path, target or raw)
                    if target:
                        if pair not in seen_edges:
                            if len(edges) >= 5000:
                                return {"nodes": [{"path": p} for p in sorted(notes)], "edges": edges, "unresolved": unresolved, "truncated": True}
                            seen_edges.add(pair)
                            edges.append({"source": path, "target": target})
                    elif candidates and pair not in seen_unresolved:
                        if len(unresolved) >= 1000:
                            return {"nodes": [{"path": p} for p in sorted(notes)], "edges": edges, "unresolved": unresolved, "truncated": True}
                        seen_unresolved.add(pair)
                        unresolved.append({"source": path, "target": raw})
        return {"nodes": [{"path": path} for path in sorted(notes)], "edges": edges, "unresolved": unresolved, "truncated": False}

    def backlinks(self, relative: str) -> list[str]:
        target = self._path(relative).relative_to(self.root).as_posix()
        stem = target[:-3] if target.lower().endswith(".md") else target
        return [edge["source"] for edge in self.graph()["edges"] if edge["target"] in {target, stem + ".md"}]

    def inspect(self, relative: str) -> dict[str, object]:
        """Return deterministic document intelligence suitable for local UI."""
        content = self.read(relative)
        headings = [line.lstrip("#").strip() for line in content.splitlines() if line.startswith("#")]
        return {"path": relative, "headings": headings[:100], "links": self.backlinks(relative),
                "word_count": len(content.split()), "character_count": len(content)}

    def list_attachments(self) -> list[dict[str, object]]:
        result = []
        for path in sorted(self.attachments.rglob("*")):
            resolved = path.resolve()
            if path.is_symlink() or not resolved.is_relative_to(self.attachments) or not path.is_file():
                continue
            metadata = path.stat()
            result.append({"path": path.relative_to(self.attachments).as_posix(), "size": metadata.st_size,
                           "updated": metadata.st_mtime})
            if len(result) >= 500:
                break
        return result

    def save_attachment(self, relative: str, encoded: str) -> str:
        if not isinstance(relative, str) or not relative.strip() or len(relative) > 300 or relative.startswith("attachments/"):
            raise VaultError("attachment path is invalid")
        if os.name == "nt":
            _reject_windows_devices(Path(relative))
        target = _lexical_child(self.attachments, relative)
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise VaultError("attachment data is invalid") from exc
        if len(data) > 10_000_000:
            raise VaultError("attachment exceeds the 10 MB limit")
        if os.name == "nt":
            with _windows_pin_directories(self.root, target.parent):
                return self._save_attachment_pinned(target, data)
        with _posix_directory(self.root, target.parent) as directory:
            try:
                _reject_leaf_redirect(os.stat(target.name, dir_fd=directory, follow_symlinks=False))
            except FileNotFoundError:
                pass
            _posix_write_file(directory, target.name, data, create_only=False)
        return target.relative_to(self.attachments).as_posix()

    def _save_attachment_pinned(self, target: Path, data: bytes) -> str:
        try:
            _reject_leaf_redirect(target.lstat())
        except FileNotFoundError:
            pass
        fd, temporary = tempfile.mkstemp(prefix=f".omnix-attachment-{uuid.uuid4().hex}-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return target.relative_to(self.attachments).as_posix()
