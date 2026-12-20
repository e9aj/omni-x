"""Controlled trial approvals bind explicit observed tradeoff acknowledgements."""
import json

import pytest

from omnix.workforce_trial import workforce_trial
from test_workforce_trial import trial_fixture, start_trial


def test_tradeoffs_require_exact_acknowledgement_and_survive_reopen(trial_fixture, monkeypatch):
    service, store, _, ident, team_id = trial_fixture
    start_trial(service, ident)
    status = workforce_trial(service, ident, {"action": "status"})
    tokens = iter((5, 11))

    def fixture(settings, *args, **kwargs):
        return {"model": settings.model, "choices": [{"message": {"content": "Synthetic result"}}],
                "usage": {"prompt_tokens": next(tokens), "completion_tokens": 3}}

    monkeypatch.setattr("omnix.routing.execute_provider", fixture)
    for side in ("baseline", "candidate"):
        service._run(status["sides"][side]["job_id"])
    with store.db:
        for side, duration in (("baseline", 4), ("candidate", 6)):
            store.db.execute("UPDATE jobs SET started=?,finished=? WHERE id=?",
                             (100, 100 + duration, status["sides"][side]["job_id"]))
    review = workforce_trial(service, ident, {"action": "review"})
    workforce_trial(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                     "ratings": {"baseline": 5, "candidate": 3}, "confirmed": True})
    approval = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    assert approval["observed_tradeoffs"] == ["quality", "duration", "tokens"]
    assert approval["measurements"]["candidate"] == {"duration_seconds": 6, "reported_tokens": 14}
    body = {"action": "approve", "review_sha256": approval["review_sha256"], "confirmed": True}
    for ack in (None, [], ["quality"], ["tokens", "duration", "quality"],
                ["quality", "duration", "tokens", "tokens"], ["quality", "duration", "unknown"]):
        with pytest.raises(ValueError, match="tradeoff"):
            workforce_trial(service, ident, body if ack is None else body | {"acknowledged_tradeoffs": ack})
    proposal = store.workforce_improvement_proposal(ident)
    with pytest.raises(ValueError, match="tradeoff"):
        store.decide_workforce_improvement_proposal(ident, "approved", approval["evidence_sha256"],
                                                   trial_review_sha256=approval["review_sha256"])
    assert store.workforce_improvement_proposal(ident)["state"] == "pending"
    workforce_trial(service, ident, body | {"acknowledged_tradeoffs": approval["observed_tradeoffs"]})
    event = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_improvement_approved'",
                             (ident,)).fetchone()
    assert json.loads(event["detail"])["trial_tradeoff_acknowledgements"] == ["quality", "duration", "tokens"]
    assert "Synthetic result" not in event["detail"]
    team = next(t for t in store.workforce() if t["id"] == team_id)
    tasks = [dict(t) for t in team["tasks"]]
    tasks[0]["prompt"] = proposal["proposed_instruction"]
    with store.db:
        detail = json.loads(event["detail"])
        detail.pop("trial_tradeoff_acknowledgements")
        store.db.execute("UPDATE events SET detail=? WHERE task_id=? AND kind='workforce_improvement_approved'",
                         (json.dumps(detail), ident))
    with pytest.raises(ValueError, match="tradeoffs"):
        store.update_workforce(team_id, team["name"], tasks, team["shared_context"], team["revision"], ident)
    assert store.decide_workforce_improvement_proposal(ident, "refresh", proposal["evidence_sha256"])["state"] == "pending"
