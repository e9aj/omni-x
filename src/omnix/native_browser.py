"""Offline, non-executing inspection of a local HTML document.

This is not browser automation: it performs no network requests, script
execution, form submission, resource loading or access to browser profiles.
"""
from html.parser import HTMLParser
from pathlib import Path
import os
import stat

MAX_DOCUMENT_BYTES = 1_000_000
MAX_TEXT_CHARS = 100_000


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ignored_tags: list[str] = []
        self.parts: list[str] = []
        self.length = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "template", "noscript"}:
            self.ignored_tags.append(tag.lower())

    def handle_endtag(self, tag):
        if self.ignored_tags and tag.lower() == self.ignored_tags[-1]:
            self.ignored_tags.pop()

    def handle_data(self, data):
        if self.ignored_tags or self.length >= MAX_TEXT_CHARS:
            return
        text = " ".join(data.split())
        if text:
            # Separators are part of the returned content and count towards the
            # cap; otherwise many tiny tags can double the advertised bound.
            separator = 1 if self.parts else 0
            available = MAX_TEXT_CHARS - self.length - separator
            if available > 0:
                text = text[:available]
                self.parts.append(text)
                self.length += len(text) + separator


def _windows_final_path(source) -> Path:
    """Resolve the path of the opened Windows handle, not a pathname checked earlier."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    resolve = kernel.GetFinalPathNameByHandleW
    resolve.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    resolve.restype = wintypes.DWORD
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(source.fileno()))
    size = resolve(handle, None, 0, 0)
    if not size or size > 32768:
        raise OSError("Unable to verify opened document path")
    buf = ctypes.create_unicode_buffer(size + 1)
    result = resolve(handle, buf, len(buf), 0)
    if not result or result >= len(buf):
        raise OSError("Unable to verify opened document path")
    value = buf.value
    if value.startswith("\\\\?\\UNC\\"):
        value = "\\\\" + value[8:]
    elif value.startswith("\\\\?\\"):
        value = value[4:]
    return Path(value).resolve()


def _open_posix_beneath(path: Path, workspace: Path) -> int:
    """Open each component relative to a pinned workspace directory handle."""
    if not all(hasattr(os, name) for name in ("O_DIRECTORY", "O_NOFOLLOW")) or os.open not in os.supports_dir_fd:
        raise OSError("Secure workspace document opening is unavailable")
    root = workspace.resolve()
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        raise PermissionError("document is outside the configured workspace") from None
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise PermissionError("invalid workspace document path")
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            next_directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = next_directory
        return os.open(parts[-1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    finally:
        os.close(directory)


def inspect_html(path: Path, workspace: Path | None = None) -> str:
    """Extract bounded text from UTF-8 HTML without following external links."""
    if os.name == "nt":
        # Alternate data streams and DOS device aliases are not ordinary
        # workspace documents. Reject before opening so a device such as CON
        # cannot block the worker, and a hidden stream cannot bypass review.
        reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
        for component in (path.parts[1:] if path.anchor else path.parts):
            base = component.rstrip(" .").split(".", 1)[0].upper()
            if ":" in component or base in reserved:
                raise ValueError("HTML document path contains a device or alternate stream")
    # A FIFO can block indefinitely before the size limit is reached. On POSIX,
    # anchor traversal to an open workspace directory and reject symlinked
    # components; accept only regular files.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    if os.name != "nt":
        flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = _open_posix_beneath(path, workspace) if os.name != "nt" and workspace is not None else os.open(path, flags)
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("HTML document must be a regular file")
        if os.name == "nt" and workspace is not None:
            final = _windows_final_path(source)
            root = workspace.resolve()
            if final != root and root not in final.parents:
                raise PermissionError("opened document is outside the configured workspace")
        raw = source.read(MAX_DOCUMENT_BYTES + 1)
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError("HTML document exceeds size limit")
    parser = _VisibleText()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    return "\n".join(parser.parts) or "No text found."
