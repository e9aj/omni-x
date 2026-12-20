"""Read-only explanation of local skill selection for an example prompt."""
from __future__ import annotations

import re
from typing import Any

from .skills_manager import SkillsManager, _metadata


def review_skill_selection(manager: SkillsManager, name: str, prompt: str) -> dict[str, Any]:
    """Inspect one current package without loading it or checking credentials."""
    if (not isinstance(name, str) or len(name) > 64
            or not re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", name)
            or not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000
            or "\x00" in prompt):
        raise ValueError("Choose a valid skill and an example prompt of at most 4,000 characters.")
    with manager._state_lock:
        try:
            snapshot = manager.inspect(name)
        except KeyError:
            raise ValueError("The selected local skill is unavailable.") from None
        state = manager.state.get(name, {})
        metadata = _metadata(snapshot["content"])
        approved = (state.get("reviewed_manifest_version") == 1
                    and state.get("reviewed_sha256") == snapshot["sha256"]
                    and state.get("reviewed_manifest") == snapshot["manifest"])
        enabled = state.get("enabled") is True
        tokens = manager.prompt_tokens(prompt)
        matches = manager._matches_prompt(name, tokens)
        others = sorted(item.name for item in manager.browse(relevant_tokens=tokens)
                        if item.enabled and item.name != name and manager._matches_prompt(item.name, tokens))
        blockers = []
        if not enabled:
            blockers.append("disabled")
        if not approved:
            blockers.append("review_required")
        if metadata["dependencies"]:
            blockers.append("unverified_dependencies")
        if snapshot["external_skill_references"]:
            blockers.append("external_references")
        if not matches:
            blockers.append("no_name_match")
        return {"name": name, "package_sha256": snapshot["sha256"], "name_matches": matches,
                "blockers": blockers, "permission_count": len(metadata["permissions"]),
                "credential_count": len(metadata["credentials"]), "runtime_checks_pending": True,
                "other_enabled_matches": others[:20], "other_enabled_match_count": len(others)}
