"""Read-only matched monitoring for an exact applied Workforce revision."""
from __future__ import annotations

import json
import re

from .workforce_candidate_comparison import _canonical, _definition, _revision
from .workforce_matched_comparison import matched_candidate_comparison


def applied_monitor_comparison(db, proposal: dict, baseline_current: bool) -> dict | None:
    """Check the applied definition and compare recorded outcomes without running it."""
    if proposal.get("state") not in {"applied", "rolled_back"}:
        return None
    result = {"status": "unverifiable", "revision": None, "source_revision": None, "matched": None,
              "provenance": "exact_applied_definition_matched_observations_no_execution"}
    source_revision, applied_revision = proposal.get("source_revision"), proposal.get("applied_revision")
    if (not baseline_current or not isinstance(source_revision, str) or not isinstance(applied_revision, str)
            or not re.fullmatch(r"[0-9a-f]{64}", source_revision)
            or not re.fullmatch(r"[0-9a-f]{64}", applied_revision) or source_revision == applied_revision):
        return result
    versions = []
    for revision in (source_revision, applied_revision):
        row = db.execute("""SELECT name,definition_json,learning_proposal_id FROM workforce_versions
                            WHERE team_id=? AND revision=?""", (proposal["workforce_id"], revision)).fetchone()
        if not row or _revision(row["name"], row["definition_json"]) != revision:
            return result
        versions.append(row)
    source, applied = versions
    if source["name"] != applied["name"] or applied["learning_proposal_id"] != proposal["id"]:
        return result
    try:
        before, after = _definition(source["definition_json"]), _definition(applied["definition_json"])
        matches = [task for task in before.get("tasks", []) if isinstance(task, dict)
                   and task.get("agent_id") == proposal["agent_id"] and task.get("role") == proposal["agent_role"]]
        if len(matches) != 1 or not isinstance(proposal.get("proposed_instruction"), str):
            return result
        matches[0]["prompt"] = proposal["proposed_instruction"]
        if _canonical(before) != _canonical(after):
            return result
    except (ValueError, TypeError, KeyError):
        return result
    result.update(status="observational", revision=applied_revision, source_revision=source_revision,
                  matched=matched_candidate_comparison(db, proposal, applied_revision))
    return result
