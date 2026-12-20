"""Safe, unified management of Hermes and OMNI-X SKILL.md sources.

Discovery is read-only. Installation is explicit and requires a reviewed local
source; this module never downloads or executes skill code.
"""

from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import stat
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from .config import data_dir
from .skills import Skill, skill_roots
from .skill_package_drift import package_drift
from .native_browser import _windows_final_path


def _package_snapshot(marker: Path) -> dict[str, Any]:
    """Hash every bounded package file; never follow directory links.

    This verifies package contents, not external dependencies, and cannot
    provide isolation from concurrent filesystem changes or skill instructions.
    """
    root = marker.parent
    root_info = root.lstat()
    if root.is_symlink() or getattr(root_info, "st_file_attributes", 0) & 0x400:
        raise ValueError("skill package root is redirected")
    fixed_root = root.resolve(strict=True)
    root_identity = (root_info.st_dev, root_info.st_ino)
    if not root_info.st_ino:
        raise ValueError("skill package root identity unavailable")

    def check_root() -> None:
        current = root.lstat()
        if (not stat.S_ISDIR(current.st_mode) or getattr(current, "st_file_attributes", 0) & 0x400
                or (current.st_dev, current.st_ino) != root_identity):
            raise ValueError("skill package root changed during review")

    check_root()
    entries: list[dict[str, Any]] = []
    previews: list[dict[str, str]] = []
    total = 0
    preview_bytes = 0
    pending = [root]
    count = 0
    content = None
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as listing:
            check_root()
            for entry in listing:
                count += 1
                if count > 256:
                    raise ValueError("skill package exceeds entry limit")
                info = Path(entry.path).lstat()
                if entry.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
                    raise ValueError("skill package contains a link or reparse point")
                if stat.S_ISDIR(info.st_mode):
                    entries.append({"path": Path(entry.path).relative_to(root).as_posix(), "type": "directory"})
                    pending.append(Path(entry.path))
                    continue
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError("skill package contains a non-regular or hard-linked file")
                if len(entries) >= 256 or info.st_size > 2_000_000:
                    raise ValueError("skill package exceeds file limit")
                path = Path(entry.path)
                relative = path.relative_to(root).as_posix()
                flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0) | getattr(os, "O_NOFOLLOW", 0)
                if os.name == "nt":
                    fd = os.open(path, flags)
                else:
                    if not all(hasattr(os, name) for name in ("O_DIRECTORY", "O_NOFOLLOW")) or os.open not in os.supports_dir_fd:
                        raise OSError("secure package traversal unavailable")
                    directory_fd = os.open(fixed_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                    try:
                        for part in path.relative_to(root).parts[:-1]:
                            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
                            os.close(directory_fd)
                            directory_fd = next_fd
                        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=directory_fd)
                    finally:
                        os.close(directory_fd)
                with os.fdopen(fd, "rb") as file:
                    opened = os.fstat(file.fileno())
                    if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                        raise ValueError("skill package changed while reading")
                    if os.name == "nt" and not _windows_final_path(file).is_relative_to(fixed_root):
                        raise ValueError("skill file is outside its package")
                    raw = file.read(2_000_001)
                check_root()
                total += len(raw)
                if len(raw) > 2_000_000 or total > 4_000_000:
                    raise ValueError("skill package exceeds size limit")
                entries.append({"path": relative, "type": "file", "size": len(raw), "mode": stat.S_IMODE(opened.st_mode), "sha256": hashlib.sha256(raw).hexdigest()})
                if relative == "SKILL.md":
                    if len(raw) > 20_000:
                        raise ValueError("skill instructions exceed review size limit")
                    content = raw.decode("utf-8")
                elif len(raw) <= 20_000 and preview_bytes + len(raw) <= 100_000:
                    try:
                        decoded = raw.decode("utf-8")
                        if "\x00" not in decoded:
                            previews.append({"path": relative, "content": decoded})
                            preview_bytes += len(raw)
                    except UnicodeError:
                        pass
    check_root()
    if content is None:
        raise ValueError("skill instructions unavailable")
    entries.sort(key=lambda item: item["path"])
    previews.sort(key=lambda item: item["path"])
    manifest = {"version": 1, "files": entries}
    canonical = json.dumps(manifest, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    external_skill_references = _external_skill_references(content, {entry["path"] for entry in entries if entry["type"] == "file"})
    return {"content": content, "sha256": hashlib.sha256(canonical).hexdigest(), "manifest": manifest,
            "previews": previews, "external_skill_references": external_skill_references}


_MARKDOWN_LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)|<((?:https?://|file:)[^>]+)>", re.IGNORECASE)
_MARKDOWN_REFERENCE = re.compile(r"^\s*\[[^\]]+\]:\s*<?([^\s>]+)>?", re.MULTILINE)
_HTML_LINK = re.compile(r"\b(?:href|src)\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)


def _external_skill_references(content: str, package_files: set[str]) -> list[str]:
    """Find skill links that escape this immutable package.

    In-package references are covered by the complete package manifest. A
    linked sibling skill or a linked remote SKILL.md is a separate trust unit
    and must not be smuggled into a review of this package.
    """
    found: set[str] = set()
    targets = [match.group(1) or match.group(2) for match in _MARKDOWN_LINK.finditer(content)]
    targets.extend(match.group(1) for match in _MARKDOWN_REFERENCE.finditer(content))
    targets.extend(match.group(1) for match in _HTML_LINK.finditer(content))
    for raw_target in targets:
        target = raw_target.strip().split(maxsplit=1)[0].strip("<>\"'")
        if not target:
            continue
        parsed = urlsplit(target)
        decoded_path = unquote(parsed.path or target).replace("\\", "/")
        segments = [part.lower() for part in decoded_path.split("/") if part]
        is_skill = "skills" in segments or bool(segments and segments[-1] == "skill.md")
        if parsed.scheme.lower() in {"http", "https", "file"}:
            if is_skill:
                found.add(target[:500])
            continue
        if parsed.scheme or target.startswith(("/", "\\")) or re.match(r"^[a-zA-Z]:", target):
            if is_skill:
                found.add(target[:500])
            continue
        # Markdown links in SKILL.md are rooted at the package root. Any
        # parent traversal is external even if an identically named file is
        # currently present outside this package.
        parts: list[str] = []
        escapes = False
        for part in decoded_path.split("/"):
            if part in {"", "."}:
                continue
            if part == "..":
                escapes = True
                if parts:
                    parts.pop()
                continue
            parts.append(part)
        normal = "/".join(parts)
        if escapes and is_skill:
            found.add(target[:500])
        elif normal.lower().endswith("skill.md") and normal not in package_files:
            found.add(target[:500])
    return sorted(found, key=str.lower)


@dataclass(frozen=True)
class SkillRecord:
    name: str
    path: str
    source: str
    description: str = ""
    permissions: tuple[str, ...] = ()
    credentials: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    enabled: bool = False
    installed: bool = False


def _metadata(text: str) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for line in text.splitlines()[:80]:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        if key in {"description", "permissions", "credentials", "api_keys", "dependencies", "requires"}:
            values[key] = value.strip()
    def items(key: str) -> tuple[str, ...]:
        raw = values.get(key, "")
        return tuple(item.strip() for item in raw.replace(";", ",").split(",") if item.strip())
    return {"description": values.get("description", ""),
            "permissions": items("permissions"),
            "credentials": items("credentials") + items("api_keys"),
            "dependencies": items("dependencies") + items("requires")}


class SkillsManager:
    def __init__(self, workspace: Path | None = None, audit: Any | None = None):
        self.workspace = (workspace or Path.cwd()).resolve()
        self.install_root = self.workspace / ".omnix" / "skills"
        self.state_path = data_dir() / "skills.json"
        self._state_lock = threading.RLock()
        self.state = self._load_state()
        self.audit = audit

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {}
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="skills-", suffix=".tmp", dir=self.state_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(self.state, indent=2, sort_keys=True) + "\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.state_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def _matches_prompt(name: str, tokens: set[str]) -> bool:
        parts = set(name.lower().replace("_", "-").split("-"))
        return name.lower() in tokens or bool(tokens & parts)

    @staticmethod
    def prompt_tokens(prompt: str) -> set[str]:
        return {part.lower().strip(".,:;!?()[]{}" + chr(34)) for part in prompt.split() if len(part) > 3}

    def browse(self, *, only_name: str | None = None, relevant_tokens: set[str] | None = None) -> list[SkillRecord]:
        records: dict[str, SkillRecord] = {}
        for root in skill_roots(self.workspace):
            if not root.exists():
                continue
            source = "hermes-optional" if "optional-skills" in root.parts else ("hermes-bundled" if "hermes" in str(root).lower() else "omnix-custom")
            for marker in root.rglob("SKILL.md"):
                name = marker.parent.name
                # Limit expensive package snapshots to the requested names.
                # Selected packages are still fully hashed and rechecked.
                if only_name is not None and name != only_name:
                    continue
                if relevant_tokens is not None and not self._matches_prompt(name, relevant_tokens):
                    continue
                if name in records:
                    continue
                state = self.state.get(name, {})
                try:
                    snapshot = _package_snapshot(marker)
                    meta = _metadata(snapshot["content"])
                except (OSError, ValueError, UnicodeError):
                    continue
                effective = bool(not meta["dependencies"] and not snapshot["external_skill_references"]
                                 and state.get("enabled", False) and state.get("reviewed_manifest_version") == 1
                                 and state.get("reviewed_sha256") == snapshot["sha256"] and state.get("reviewed_manifest") == snapshot["manifest"])
                records[name] = SkillRecord(name, str(marker), source, meta["description"], meta["permissions"], meta["credentials"], meta["dependencies"], effective, bool(state.get("installed", source == "omnix-custom")))
        return sorted(records.values(), key=lambda item: item.name.lower())

    def install(self, source: Path, *, reviewed: bool = False) -> SkillRecord:
        source = source.resolve()
        marker = source / "SKILL.md" if source.is_dir() else source
        if marker.name != "SKILL.md" or not marker.is_file():
            raise ValueError("skill source must contain SKILL.md")
        if not reviewed:
            raise PermissionError("skill installation requires explicit review confirmation")
        destination = self.install_root / marker.parent.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise FileExistsError(f"skill already installed: {marker.parent.name}")
        shutil.copytree(marker.parent, destination)
        with self._state_lock:
            self.state[marker.parent.name] = {"installed": True, "enabled": False, "source": str(source)}
            self._save_state()
        return next(item for item in self.browse() if item.name == marker.parent.name)

    def create_draft(self, name: str, description: str, instructions: str, approve, *, source_check=None) -> SkillRecord:
        """Create user-authored instructions as a disabled local skill draft.

        No task history is copied, code is executed or permission granted.
        Approval identifies the exact content digest and target.
        """
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
            raise ValueError("skill name must be lowercase letters, digits and hyphens")
        if not isinstance(description, str) or not description.strip() or len(description) > 200 or any(ord(c) < 32 or ord(c) == 127 for c in description):
            raise ValueError("skill description must be a single line of at most 200 characters")
        if not isinstance(instructions, str) or not instructions.strip() or len(instructions) > 15000 or "\x00" in instructions:
            raise ValueError("skill instructions must contain 1 to 15000 characters")
        if any(item.name == name for item in self.browse()) or name in self.state:
            raise FileExistsError("skill name is already in use")
        if source_check is not None:
            source_check()
        content = f"---\nname: {name}\ndescription: {description.strip()}\n---\n\n{instructions.strip()}\n"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if not approve(f"Create disabled skill draft {name} in workspace .omnix/skills/{name}/SKILL.md, SHA-256 {digest}"):
            raise PermissionError("skill draft creation requires approval")
        # Approval can take time while a source revision or its outcome history
        # changes. Recheck after the owner decides and before any file exists.
        if source_check is not None:
            source_check()
        self.state = self._load_state()
        if name in self.state or any(item.name == name for item in self.browse()):
            raise FileExistsError("skill name is already in use")
        # Reject existing redirected parents. This does not claim protection
        # against concurrent parent replacement; OS-enforced workspace isolation
        # remains an explicit project limitation.
        parent = self.workspace
        for part in (".omnix", "skills"):
            parent = parent / part
            if parent.is_symlink() or (parent.exists() and getattr(parent.lstat(), "st_file_attributes", 0) & 0x400):
                raise PermissionError("skill directory cannot be a symbolic link")
            parent.mkdir(exist_ok=True)
            if parent.resolve().parent != parent.parent.resolve():
                raise PermissionError("skill directory is outside the workspace")
        if source_check is not None:
            source_check()
        destination = parent / name
        destination.mkdir(exist_ok=False)
        with (destination / "SKILL.md").open("x", encoding="utf-8", newline="\n") as file:
            file.write(content)
        return next(item for item in self.browse() if item.name == name)

    def stage_revision(self, source_name: str, source_sha256: str, name: str,
                       description: str, instructions: str, approve) -> SkillRecord:
        """Keep an exact local source while staging a separate disabled revision.

        A previous copy remains available for an owner-reviewed restore. No
        enablement, dependency, credential or permission state is inherited.
        """
        if (not isinstance(source_name, str)
                or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", source_name)
                or len(source_name) > 64):
            raise ValueError("revision source name is invalid")
        if (not isinstance(source_sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", source_sha256)):
            raise ValueError("revision source digest is invalid")
        if name == source_name:
            raise ValueError("revision must use a new skill name")

        def checked_source() -> None:
            record = next((item for item in self.browse() if item.name == source_name), None)
            if record is None or Path(record.path) != self.install_root / source_name / "SKILL.md":
                raise ValueError("revision source must be a local workspace skill")
            snapshot = self.inspect(source_name)
            if snapshot["sha256"] != source_sha256:
                raise PermissionError("revision source changed; review it again")
            # This route revises instruction-only drafts. Package scripts and
            # other files require full package inspection and are not copied.
            files = snapshot["manifest"]["files"]
            if len(files) != 1 or files[0]["path"] != "SKILL.md" or files[0]["type"] != "file":
                raise PermissionError("revision source must contain only SKILL.md")
            if not snapshot["content"].startswith(f"---\nname: {source_name}\ndescription: "):
                raise PermissionError("revision source is not a local instruction draft")

        checked_source()

        def approved(action: str) -> bool:
            if not approve(f"Revise local skill {source_name}, source SHA-256 {source_sha256}; {action}"):
                return False
            checked_source()
            return True

        return self.create_draft(name, description, instructions, approved, source_check=checked_source)

    def inspect(self, name: str) -> dict[str, Any]:
        record = next((item for item in self.browse(only_name=name) if item.name == name), None)
        if record is None:
            raise KeyError(f"unknown skill: {name}")
        snapshot = _package_snapshot(Path(record.path))
        return {"name": name, **snapshot, "review_drift": package_drift(self.state.get(name), snapshot)}

    def validate_enable(self, name: str, expected_hash: str | None) -> dict[str, Any]:
        """Check immediately before approval, and repeat before state changes."""
        reviewed = self.inspect(name)
        if reviewed["external_skill_references"]:
            raise PermissionError("skill links to a separate skill outside its reviewed package")
        if _metadata(reviewed["content"])["dependencies"]:
            raise PermissionError("skill declares dependencies whose integrity cannot be verified")
        if not isinstance(expected_hash, str) or expected_hash != reviewed["sha256"]:
            raise PermissionError("review the current skill content before enabling")
        return reviewed

    def set_enabled(self, name: str, enabled: bool, expected_hash: str | None = None) -> SkillRecord:
        with self._state_lock:
            return self._set_enabled_locked(name, enabled, expected_hash)

    def _set_enabled_locked(self, name: str, enabled: bool, expected_hash: str | None = None) -> SkillRecord:
        record = next((item for item in self.browse() if item.name == name), None)
        if record is None:
            raise KeyError(f"unknown skill: {name}")
        if enabled:
            reviewed = self.validate_enable(name, expected_hash)
            self.state.setdefault(name, {}).update({"enabled": True, "reviewed_sha256": expected_hash,
                                                    "reviewed_manifest_version": 1, "reviewed_manifest": reviewed["manifest"]})
        else:
            self.state.setdefault(name, {}).update({"enabled": False})
        self._save_state()
        return next(item for item in self.browse() if item.name == name)

    def active(self) -> list[Skill]:
        active_names = {item.name for item in self.browse() if item.enabled}
        result = []
        for item in self.browse():
            if item.name in active_names:
                try:
                    reviewed = self.inspect(item.name)
                except (KeyError, OSError, ValueError, UnicodeError):
                    continue
                if (self.state.get(item.name, {}).get("reviewed_manifest_version") == 1
                        and self.state[item.name].get("reviewed_sha256") == reviewed["sha256"]
                        and self.state[item.name].get("reviewed_manifest") == reviewed["manifest"]
                        and not reviewed["external_skill_references"]):
                    result.append(Skill(item.name, Path(item.path), item.description, reviewed["content"]))
        return result

    def relevant_context(self, prompt: str, *, allowed_permissions: set[str] | None = None,
                         credentials: Any | None = None) -> tuple[str, list[str], list[dict[str, str]]]:
        """Return enabled, relevant and dependency-satisfied instructions.

        The returned text is suitable for Hermes' ``ephemeral_system_prompt``;
        it contains no credential values. Skipped skills are returned as safe
        reason metadata for audit events.
        """
        tokens = self.prompt_tokens(prompt)
        allowed = allowed_permissions or set()
        blocks: list[str] = []
        loaded: list[str] = []
        skipped: list[dict[str, str]] = []
        for item in self.browse(relevant_tokens=tokens):
            if not item.enabled:
                continue
            if not self._matches_prompt(item.name, tokens):
                continue
            try:
                reviewed = self.inspect(item.name)
            except (KeyError, OSError, ValueError, UnicodeError):
                skipped.append({"name": item.name, "reason": "review"})
                continue
            if (self.state.get(item.name, {}).get("reviewed_manifest_version") != 1
                    or self.state[item.name].get("reviewed_sha256") != reviewed["sha256"]
                    or self.state[item.name].get("reviewed_manifest") != reviewed["manifest"]
                    or reviewed["external_skill_references"]):
                skipped.append({"name": item.name, "reason": "review"})
                continue
            meta = _metadata(reviewed["content"])
            denied = [permission for permission in meta["permissions"] if permission not in allowed]
            missing = [key for key in meta["credentials"] if credentials is None or not credentials.available("skill:" + item.name, key)]
            missing_deps = [dep for dep in meta["dependencies"] if shutil.which(dep) is None]
            if denied or missing or missing_deps:
                reason = "permissions" if denied else "credentials" if missing else "dependencies"
                skipped.append({"name": item.name, "reason": reason})
                if self.audit:
                    self.audit(item.name, "skipped", reason)
                continue
            blocks.append(f"## Reviewed skill: {item.name}\n{reviewed['content']}")
            loaded.append(item.name)
            if self.audit:
                self.audit(item.name, "loaded", "relevant enabled skill")
        return "\n\n".join(blocks), loaded, skipped
