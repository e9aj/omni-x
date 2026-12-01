"""Portable, local-first Markdown vault for OMNI-X Brain."""

from __future__ import annotations

import os
import tempfile
import uuid
import re
import base64
import shutil
import hashlib
import posixpath
import stat
from pathlib import Path

from .native_browser import _open_posix_beneath, _windows_final_path


class VaultError(ValueError):
    pass


class MarkdownVault:
    """Keep Markdown as the source of truth with strict root containment."""

    def __init__(self, root: Path):
        self.root = root.expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.attachments = self.root / "attachments"
        self.attachments.mkdir(exist_ok=True)
        self.history_root = self.root / ".history"
        self.history_root.mkdir(exist_ok=True)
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
        candidate = (self.root / relative).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise VaultError("note path escapes the Brain vault") from exc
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

    def read(self, relative: str) -> str:
        path = self._path(relative)
        return self._read_opened(path, history=False)

    def _read_opened(self, path: Path, *, history: bool) -> str:
        """Read only a bounded regular file whose opened handle stays in the vault."""
        if os.name == "nt":
            reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", *(f"{p}{d}" for p in ("COM", "LPT") for d in "123456789¹²³")}
            for component in path.parts[1:]:
                if ":" in component or component.rstrip(" .").split(".", 1)[0].upper() in reserved:
                    raise VaultError("invalid Brain file path")
            fd = os.open(path, os.O_RDONLY | os.O_BINARY | getattr(os, "O_NOINHERIT", 0))
        else:
            fd = _open_posix_beneath(path, self.root)
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise VaultError("Brain file must be a regular file")
            if os.name == "nt":
                opened = _windows_final_path(source)
                if not opened.is_relative_to(self.root) or (history and opened.parent != self.history_root) or (not history and opened.is_relative_to(self.history_root)):
                    raise VaultError("opened Brain file is outside its permitted directory")
            content = source.read(5_000_001)
        if len(content) > 5_000_000:
            raise VaultError("Brain file exceeds the 5 MB read limit")
        return content.decode("utf-8")

    def write(self, relative: str, content: str) -> str:
        if not isinstance(content, str) or len(content.encode("utf-8")) > 5_000_000:
            raise VaultError("note exceeds the 5 MB write limit")
        path = self._path(relative, allow_missing=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            history_path = self.history_root / f"{self._history_key(path)}.{uuid.uuid4().hex}.md"
            shutil.copy2(path, history_path)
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
        path.parent.mkdir(parents=True, exist_ok=True)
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
        target = (self.attachments / relative).resolve()
        try:
            target.relative_to(self.attachments)
        except ValueError as exc:
            raise VaultError("attachment path escapes the Brain vault") from exc
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise VaultError("attachment data is invalid") from exc
        if len(data) > 10_000_000:
            raise VaultError("attachment exceeds the 10 MB limit")
        target.parent.mkdir(parents=True, exist_ok=True)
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
