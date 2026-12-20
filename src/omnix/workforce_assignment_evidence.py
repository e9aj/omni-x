"""Verify comparable recorded assignments without exposing their text."""
import hashlib
import json
import re

from .workforce_candidate_comparison import _revision


def assignment_fingerprint(db, row, policy, versions):
    """Recognise only the exact prompts assembled by supported local paths.

    Unknown or altered prompts cannot establish that the saved specialist
    instruction was actually present. Never return prompt text.
    """
    team, revision, agent = (policy.get(k) for k in ("workforce_id", "workforce_revision", "agent_id"))
    prompt, role = row["prompt"], row["delegation_role"]
    if (not isinstance(team, str) or not re.fullmatch(r"[0-9a-f-]{36}", team)
            or not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{64}", revision)
            or not isinstance(agent, str) or not re.fullmatch(r"[0-9a-f-]{36}", agent)
            or not isinstance(prompt, str) or not 1 <= len(prompt) <= 10000 or "\x00" in prompt
            or not isinstance(role, str) or not 1 <= len(role) <= 100):
        return None
    key = (team, revision)
    if key not in versions:
        saved = db.execute("SELECT name,definition_json FROM workforce_versions WHERE team_id=? AND revision=?", key).fetchone()
        try:
            definition = (json.loads(saved["definition_json"]) if saved
                          and isinstance(saved["definition_json"], str) and len(saved["definition_json"]) <= 100_000
                          and _revision(saved["name"], saved["definition_json"]) == revision else None)
        except (ValueError, TypeError):
            definition = None
        versions[key] = definition if isinstance(definition, dict) else None
    definition = versions[key]
    if not definition or not isinstance(definition.get("tasks"), list) or not 1 <= len(definition["tasks"]) <= 10:
        return None
    members = [m for m in definition["tasks"] if isinstance(m, dict) and m.get("agent_id") == agent and m.get("role") == role]
    if (len(members) != 1 or not isinstance(members[0].get("prompt"), str)
            or not 1 <= len(members[0]["prompt"]) <= 10000):
        return None
    instruction = members[0]["prompt"]
    context = definition.get("shared_context", "")
    if not isinstance(context, str) or len(context) > 10000:
        return None
    context = context.strip()
    # A saved Workforce with no shared context dispatches the specialist's
    # instruction verbatim. Accept only the exact saved text in this case.
    if not context and prompt == instruction:
        return hashlib.sha256(json.dumps(["specialist_instruction_only_v1", "", ""],
                                         ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
    suffix = (f"\n\nSaved Workforce context (owner-authored):\n{context}" if context else "")
    suffix += f"\n\nSpecialist role: {role}\nSaved specialist instructions:\n{instruction}"
    if prompt.startswith("Goal milestone:\n") and prompt.endswith(suffix):
        assignment = prompt[len("Goal milestone:\n"):-len(suffix)]
        kind = "goal_milestone_v1"
    else:
        suffix = "\n\nSpecialist assignment:\n" + instruction
        prefix = "Shared task context (user supplied):\n"
        if not prompt.startswith(prefix) or not prompt.endswith(suffix):
            return None
        assignment = prompt[len(prefix):-len(suffix)]
        kind = "shared_assignment_v1"
    if not assignment.strip():
        return None
    return hashlib.sha256(json.dumps([kind, assignment, context], ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
