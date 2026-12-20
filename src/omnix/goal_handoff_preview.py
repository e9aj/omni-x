"""Build and inspect the exact bounded Goal evidence handoff without dispatch."""
import hashlib
import json


def goal_step_prompt_parts(service, goal, index):
    """Shared by dispatch and read-only preview so their truncation cannot drift."""
    step = goal["steps"][index]
    recovery_instruction = step.get("recovery_instruction")
    recovery_suffix = ("\n\n" + recovery_instruction
                       if isinstance(recovery_instruction, str) and recovery_instruction else "")
    team = None
    specialist_suffixes = []
    if goal.get("workforce_id") or goal.get("workforce_revision"):
        team = service._validated_goal_workforce(goal.get("workforce_id"), goal.get("workforce_revision"))
        if not team:
            raise ValueError("Goal Mode Workforce binding is incomplete")
        context = str(team.get("shared_context", "")).strip()
        for member in team["tasks"]:
            suffix = f"\n\nSaved Workforce context (owner-authored):\n{context}" if context else ""
            suffix += f"\n\nSpecialist role: {member['role']}\nSaved specialist instructions:\n{member['prompt']}"
            specialist_suffixes.append(suffix)
    overhead = max((len("Goal milestone:\n") + len(suffix) for suffix in specialist_suffixes), default=0)
    available = 10000 - len(step["prompt"]) - len(recovery_suffix) - overhead
    if available < 0:
        raise ValueError("Goal milestone and Workforce instructions exceed the specialist prompt limit")
    handoff = service.store.goal_prior_evidence_context(goal["id"], index, available)
    return step["prompt"] + handoff + recovery_suffix, team, specialist_suffixes, handoff


def goal_handoff_preview(service, goal):
    """Return bounded metadata only. The live dispatch still checks all evidence."""
    index = goal.get("current_step")
    steps = goal.get("steps")
    if (goal.get("state") not in {"draft", "paused"} or type(index) is not int
            or not isinstance(steps, list) or not 0 <= index < len(steps)
            or steps[index].get("state") != "pending" or steps[index].get("job_id")):
        return None
    base = {"goal_id": goal["id"], "step_id": steps[index]["id"], "step_index": index}
    try:
        _, _, _, handoff = goal_step_prompt_parts(service, goal, index)
        entries = json.loads(handoff.rsplit("\n", 1)[-1]) if handoff else []
        sources = []
        for entry in entries:
            milestone = entry["milestone"]
            if type(milestone) is not int or not 1 <= milestone <= index:
                raise ValueError("Invalid handoff")
            observation = entry.get("owner_observation", entry.get("configured_check_observation", ""))
            sources.append({"step_id": steps[milestone - 1]["id"], "milestone": milestone,
                            "relation": "direct" if entry["explicit_prerequisite"] else
                                        "transitive" if entry.get("transitive_prerequisite") else "recent",
                            "excerpt_chars": len(entry["cited_result_excerpt"]), "observation_chars": len(observation),
                            "excerpt_truncated": bool(entry.get("excerpt_truncated", False)),
                            "observation_truncated": bool(entry.get("observation_truncated", False))})
        return base | {"status": "ready", "sources": sources,
                       "handoff_chars": len(handoff),
                       "handoff_sha256": hashlib.sha256(handoff.encode("utf-8")).hexdigest()}
    except (KeyError, TypeError, ValueError):
        return base | {"status": "unavailable", "sources": [], "handoff_chars": None, "handoff_sha256": None}
