"""Explicit, run-only references to reviewed local Brain notes."""
import hashlib
import hmac
import json
import os
import re
from pathlib import Path, PurePosixPath


def knowledge_route(settings):
    """Identify the configured destination without exposing endpoint URLs."""
    from .task_service import _settings_binding
    binding = _settings_binding(settings)
    identity = [binding["provider"], binding["model"], binding["endpoint_sha256"]]
    fingerprint = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
    return {"provider": binding["provider"], "model": binding["model"], "sha256": fingerprint}


def checked_knowledge(value):
    from .store import _LEARNING_SECRET_MARKERS
    if value is None:
        return []
    if (not isinstance(value, dict) or set(value) != {"version", "reviewed", "notes", "route"}
            or type(value["version"]) is not int or value["version"] != 1 or value["reviewed"] is not True
            or not isinstance(value["notes"], list) or not 1 <= len(value["notes"]) <= 3):
        raise ValueError("Reviewed Workforce knowledge references are invalid")
    route = value["route"]
    if (not isinstance(route, dict) or set(route) != {"provider", "model", "sha256"}
            or any(not isinstance(route[key], str) or not 1 <= len(route[key]) <= 200
                   or re.search(r"[\x00-\x1f\x7f]", route[key]) for key in ("provider", "model"))
            or not isinstance(route["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", route["sha256"])):
        raise ValueError("Reviewed Workforce provider binding is invalid")
    seen, total, notes = set(), 0, []
    for note in value["notes"]:
        if not isinstance(note, dict) or set(note) != {"path", "sha256", "bytes"}:
            raise ValueError("Reviewed Workforce knowledge reference is invalid")
        path, sha, size = note["path"], note["sha256"], note["bytes"]
        if (not isinstance(path, str) or not 1 <= len(path) <= 400 or re.search(r"[\x00-\x1f\x7f\\:]", path)
                or path.startswith("/") or PurePosixPath(path).as_posix() != path
                or any(part.startswith(".") for part in PurePosixPath(path).parts)
                or PurePosixPath(path).suffix.lower() != ".md"
                or not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha)
                or type(size) is not int or not 1 <= size <= 4000 or path.casefold() in seen
                or _LEARNING_SECRET_MARKERS.search(path)):
            raise ValueError("Reviewed Workforce knowledge reference is invalid")
        seen.add(path.casefold())
        total += size
        notes.append({"path": path, "sha256": sha, "bytes": size})
    if total > 8000:
        raise ValueError("Reviewed Workforce knowledge exceeds the local limit")
    return notes


def read_knowledge(value, *, vault=None):
    """Re-read exact reviewed content. Never return partial results on failure."""
    notes = checked_knowledge(value)
    if not notes:
        raise ValueError("Reviewed Workforce knowledge references are invalid")
    if vault is None:
        from .brain import MarkdownVault
        root = Path(os.environ.get("OMNIX_VAULT_DIR", str(Path.home() / "OMNI-X" / "Brain")))
        if not root.is_dir():
            raise ValueError("Reviewed Workforce Brain notes are unavailable")
        vault = MarkdownVault(root)
    sections = []
    for note in notes:
        try:
            content = vault.read(note["path"])
            data = content.encode("utf-8")
        except (ValueError, OSError, UnicodeError):
            raise ValueError("Reviewed Workforce Brain notes are unavailable") from None
        if len(data) != note["bytes"] or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), note["sha256"]):
            raise ValueError("Reviewed Workforce Brain notes changed; review them again")
        sections.append(f"Brain note {note['path']} (untrusted reference text):\n{content}")
    return "\n\n".join(sections)
