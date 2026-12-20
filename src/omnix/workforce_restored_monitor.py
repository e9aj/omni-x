"""Read-only matched outcomes after an exact, recorded Workforce rollback."""
import json
import re

from .workforce_candidate_comparison import _canonical, _definition, _revision
from .workforce_matched_comparison import _rows, compare_revision_rows


def recorded_restored_revision(db, proposal):
    """Return the recorded rollback revision only when its definition matches the source."""
    if proposal.get("state") != "rolled_back":
        return None
    event = db.execute("""SELECT detail FROM events WHERE task_id=? AND kind='workforce_improvement_rolled_back'
                          ORDER BY id DESC LIMIT 1""", (proposal["id"],)).fetchone()
    try:
        detail = json.loads(event["detail"]) if event else {}
        restored = detail.get("restored_revision")
        if (detail.get("applied_revision") != proposal["applied_revision"] or not isinstance(restored, str)
                or not re.fullmatch(r"[0-9a-f]{64}", restored) or restored == proposal["applied_revision"]):
            return None
        versions = []
        for revision in (proposal["source_revision"], restored):
            row = db.execute("SELECT name,definition_json FROM workforce_versions WHERE team_id=? AND revision=?",
                             (proposal["workforce_id"], revision)).fetchone()
            if not row or _revision(row["name"], row["definition_json"]) != revision:
                return None
            versions.append((row["name"], _canonical(_definition(row["definition_json"]))))
        if versions[0] != versions[1]:
            return None
    except (TypeError, ValueError, AttributeError, KeyError):
        return None
    return restored


def restored_monitor_comparison(db, proposal, applied):
    if proposal.get("state") != "rolled_back":
        return None
    result = {"status": "unverifiable", "applied_revision": None, "restored_revision": None,
              "matched": None, "provenance": "exact_recorded_rollback_matched_observations_no_execution"}
    if not applied or applied["status"] != "observational":
        return result
    restored = recorded_restored_revision(db, proposal)
    if not restored:
        return result
    result.update(status="observational", applied_revision=proposal["applied_revision"], restored_revision=restored,
                  matched=compare_revision_rows(db, _rows(db, proposal, proposal["applied_revision"], 100),
                                                _rows(db, proposal, restored, 100)))
    return result
