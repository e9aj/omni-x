"""Compare a current local skill package with its last approved manifest."""

import hashlib
import json
import re


def _manifest_files(manifest):
    if (not isinstance(manifest, dict) or set(manifest) != {"version", "files"}
            or type(manifest["version"]) is not int or manifest["version"] != 1):
        return None
    files = manifest["files"]
    if not isinstance(files, list) or not 1 <= len(files) <= 256:
        return None
    result = {}
    for entry in files:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            return None
        path = entry["path"]
        if (not path or len(path) > 500 or "\\" in path or ":" in path or "\x00" in path
                or any(part in {"", ".", ".."} for part in path.split("/")) or path in result):
            return None
        if entry.get("type") == "directory":
            if set(entry) != {"path", "type"}:
                return None
        elif entry.get("type") == "file":
            if (set(entry) != {"path", "type", "size", "mode", "sha256"}
                    or type(entry["size"]) is not int or not 0 <= entry["size"] <= 2_000_000
                    or type(entry["mode"]) is not int or not 0 <= entry["mode"] <= 0o7777
                    or not isinstance(entry["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
                return None
        else:
            return None
        result[path] = entry
    return result


def package_drift(state, current):
    """Return bounded metadata only. A corrupt prior snapshot cannot authorise anything."""
    unavailable = {"status": "unavailable", "previous_sha256": None, "current_sha256": current["sha256"], "changes": []}
    if (not isinstance(state, dict) or type(state.get("reviewed_manifest_version")) is not int
            or state["reviewed_manifest_version"] != 1):
        return unavailable
    previous = state.get("reviewed_manifest")
    before, after = _manifest_files(previous), _manifest_files(current.get("manifest"))
    digest = state.get("reviewed_sha256")
    if not before or not after or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return unavailable
    def manifest_digest(manifest):
        encoded = json.dumps(manifest, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
    if manifest_digest(previous) != digest or manifest_digest(current["manifest"]) != current["sha256"]:
        return unavailable
    changes = []
    for path in sorted(before.keys() | after.keys()):
        old, new = before.get(path), after.get(path)
        if old != new:
            changes.append({"path": path, "kind": "added" if old is None else "removed" if new is None else "changed",
                            "previous": old, "current": new})
    return {"status": "changed" if changes else "unchanged", "previous_sha256": digest,
            "current_sha256": current["sha256"], "changes": changes}
