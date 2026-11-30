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


def inspect_html(path: Path, workspace: Path | None = None) -> str:
    """Extract bounded text from UTF-8 HTML without following external links."""
    # A FIFO can block indefinitely before the size limit is reached. On POSIX,
    # open non-blocking and reject a final symlink before accepting only regular
    # files. O_NOFOLLOW is not a substitute for checking parent-directory races.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    if os.name != "nt":
        flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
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
