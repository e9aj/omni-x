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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import data_dir
from .skills import Skill, skill_roots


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
        self.state_path.write_text(json.dumps(self.state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if os.name != "nt":
            self.state_path.chmod(0o600)

    def browse(self) -> list[SkillRecord]:
        records: dict[str, SkillRecord] = {}
        for root in skill_roots(self.workspace):
            if not root.exists():
                continue
            source = "hermes-optional" if "optional-skills" in root.parts else ("hermes-bundled" if "hermes" in str(root).lower() else "omnix-custom")
            for marker in root.rglob("SKILL.md"):
                name = marker.parent.name
                if name in records:
                    continue
                state = self.state.get(name, {})
                try:
                    with marker.open("rb") as file:
                        raw = file.read(20_001)
                    meta = _metadata(raw.decode("utf-8"))
                except (OSError, UnicodeError):
                    continue
                effective = bool(state.get("enabled", False) and len(raw) <= 20_000 and state.get("reviewed_sha256") == hashlib.sha256(raw).hexdigest())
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
        self.state[marker.parent.name] = {"installed": True, "enabled": False, "source": str(source)}
        self._save_state()
        return next(item for item in self.browse() if item.name == marker.parent.name)

    def create_draft(self, name: str, description: str, instructions: str, approve) -> SkillRecord:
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
        content = f"---\nname: {name}\ndescription: {description.strip()}\n---\n\n{instructions.strip()}\n"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if not approve(f"Create disabled skill draft {name} in workspace .omnix/skills/{name}/SKILL.md, SHA-256 {digest}"):
            raise PermissionError("skill draft creation requires approval")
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
        destination = parent / name
        destination.mkdir(exist_ok=False)
        with (destination / "SKILL.md").open("x", encoding="utf-8", newline="\n") as file:
            file.write(content)
        return next(item for item in self.browse() if item.name == name)

    def inspect(self, name: str) -> dict[str, str]:
        record = next((item for item in self.browse() if item.name == name), None)
        if record is None:
            raise KeyError(f"unknown skill: {name}")
        with Path(record.path).open("rb") as file:
            raw = file.read(20_001)
        if len(raw) > 20_000:
            raise ValueError("skill exceeds the review size limit")
        return {"name": name, "content": raw.decode("utf-8"), "sha256": hashlib.sha256(raw).hexdigest()}

    def set_enabled(self, name: str, enabled: bool, expected_hash: str | None = None) -> SkillRecord:
        record = next((item for item in self.browse() if item.name == name), None)
        if record is None:
            raise KeyError(f"unknown skill: {name}")
        if enabled:
            reviewed = self.inspect(name)
            if not isinstance(expected_hash, str) or expected_hash != reviewed["sha256"]:
                raise PermissionError("review the current skill content before enabling")
            self.state.setdefault(name, {}).update({"enabled": True, "reviewed_sha256": expected_hash})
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
                if self.state.get(item.name, {}).get("reviewed_sha256") == reviewed["sha256"]:
                    result.append(Skill(item.name, Path(item.path), item.description, reviewed["content"]))
        return result

    def relevant_context(self, prompt: str, *, allowed_permissions: set[str] | None = None,
                         credentials: Any | None = None) -> tuple[str, list[str], list[dict[str, str]]]:
        """Return enabled, relevant and dependency-satisfied instructions.

        The returned text is suitable for Hermes' ``ephemeral_system_prompt``;
        it contains no credential values. Skipped skills are returned as safe
        reason metadata for audit events.
        """
        tokens = {part.lower().strip(".,:;!?()[]{}\"") for part in prompt.split() if len(part) > 3}
        allowed = allowed_permissions or set()
        blocks: list[str] = []
        loaded: list[str] = []
        skipped: list[dict[str, str]] = []
        for item in self.browse():
            if not item.enabled:
                continue
            try:
                reviewed = self.inspect(item.name)
            except (OSError, ValueError, UnicodeError):
                skipped.append({"name": item.name, "reason": "review"})
                continue
            if self.state.get(item.name, {}).get("reviewed_sha256") != reviewed["sha256"]:
                skipped.append({"name": item.name, "reason": "review"})
                continue
            skill_tokens = set(item.name.lower().replace("_", "-").split("-"))
            if item.name.lower() not in tokens and not (tokens & skill_tokens):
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
