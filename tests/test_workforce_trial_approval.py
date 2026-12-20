import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from omnix.workforce_trial import workforce_trial
from test_workforce_trial import trial_fixture, start_trial


def rated_trial(service, store, ident, monkeypatch):
    start_trial(service, ident)
    status = workforce_trial(service, ident, {"action": "status"})
    def fixture_provider(settings, *args, **kwargs):
        return {"model": settings.model, "choices": [{"message": {"content": "Synthetic result"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3}}
    monkeypatch.setattr("omnix.routing.execute_provider", fixture_provider)
    for side in status["sides"].values():
        service._run(side["job_id"])
    with store.db:
        for side in ("baseline", "candidate"):
            store.db.execute("UPDATE jobs SET started=?,finished=? WHERE id=?",
                             (100, 104, status["sides"][side]["job_id"]))
    review = workforce_trial(service, ident, {"action": "review"})
    workforce_trial(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                   "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    return status


def test_active_trial_requires_separate_exact_approval(trial_fixture, monkeypatch):
    service, store, _, ident, team_id = trial_fixture
    proposal = store.workforce_improvement_proposal(ident)
    rated_trial(service, store, ident, monkeypatch)
    with pytest.raises(ValueError, match="exact controlled trial"):
        store.decide_workforce_improvement_proposal(ident, "approved", proposal["evidence_sha256"])
    preview = workforce_trial(service, ident, {"action": "approval_preview"})
    assert preview["results"] == {"baseline": "Synthetic result", "candidate": "Synthetic result"}
    body = {"action": "approve", "review_sha256": preview["review"]["review_sha256"], "confirmed": True}
    with pytest.raises(ValueError):
        workforce_trial(service, ident, body | {"confirmed": False})
    def approve(_):
        try:
            return workforce_trial(service, ident, body)["state"]
        except ValueError:
            return "stale"
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(approve, range(2))) == ["approved", "stale"]
    team = next(t for t in store.workforce() if t["id"] == team_id)
    tasks = [dict(t) for t in team["tasks"]]
    tasks[0]["prompt"] = proposal["proposed_instruction"]
    store.update_workforce(team_id, team["name"], tasks, team["shared_context"], team["revision"], ident)
    event = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_improvement_approved'", (ident,)).fetchone()
    assert json.loads(event["detail"])["trial_review_sha256"] == body["review_sha256"]
    assert "Synthetic result" not in event["detail"]
    assert store.workforce_improvement_history(ident)["events"]


def test_incomplete_trial_and_changed_result_fail_closed(trial_fixture, monkeypatch):
    service, store, _, ident, team_id = trial_fixture
    proposal = store.workforce_improvement_proposal(ident)
    start_trial(service, ident)
    with pytest.raises(ValueError, match="Complete and rate"):
        store.decide_workforce_improvement_proposal(ident, "approved", proposal["evidence_sha256"])
    # Settle through the same synthetic runtime path.
    from test_workforce_trial_retirement import retire, settle_failed
    status = workforce_trial(service, ident, {"action": "status"})
    settle_failed(store, status)
    retire(service, ident)
    status = rated_trial(service, store, ident, monkeypatch)
    preview = workforce_trial(service, ident, {"action": "approval_preview"})
    body = {"action": "approve", "review_sha256": preview["review"]["review_sha256"], "confirmed": True}
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", status["sides"]["baseline"]["job_id"]))
    with pytest.raises(ValueError, match="changed"):
        workforce_trial(service, ident, body)
    with pytest.raises(ValueError, match="changed"):
        workforce_trial(service, ident, {"action": "approval_preview"})
    retirement = workforce_trial(service, ident, {"action": "retire_preview"})
    assert retirement["reason"] == "superseded_evidence"
    workforce_trial(service, ident, {"action": "retire", "snapshot_sha256": retirement["snapshot_sha256"], "confirmed": True})
    assert workforce_trial(service, ident, {"action": "status"})["attempt_count"] == 2


def test_apply_rechecks_trial_and_refresh_revokes_stale_approval(trial_fixture, monkeypatch):
    service, store, _, ident, team_id = trial_fixture
    status = rated_trial(service, store, ident, monkeypatch)
    preview = workforce_trial(service, ident, {"action": "approval_preview"})
    workforce_trial(service, ident, {"action": "approve", "review_sha256": preview["review"]["review_sha256"], "confirmed": True})
    proposal = store.workforce_improvement_proposal(ident)
    team = next(t for t in store.workforce() if t["id"] == team_id)
    tasks = [dict(t) for t in team["tasks"]]
    tasks[0]["prompt"] = proposal["proposed_instruction"]
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", status["sides"]["candidate"]["job_id"]))
    with pytest.raises(ValueError, match="changed"):
        store.update_workforce(team_id, team["name"], tasks, team["shared_context"], team["revision"], ident)
    refreshed = store.decide_workforce_improvement_proposal(ident, "refresh", proposal["evidence_sha256"])
    assert refreshed["state"] == "pending"
    assert next(t for t in store.workforce() if t["id"] == team_id)["revision"] == team["revision"]


def test_approved_proposal_cannot_start_trial_and_unbound_approval_still_works(trial_fixture):
    service, store, _, ident, _ = trial_fixture
    proposal = store.workforce_improvement_proposal(ident)
    plan = workforce_trial(service, ident, {"action": "preview", "test_case": "Review a local fixture."})
    assert store.decide_workforce_improvement_proposal(ident, "approved", proposal["evidence_sha256"])["state"] == "approved"
    with pytest.raises(ValueError, match="proposal"):
        workforce_trial(service, ident, {"action": "start", "test_case": "Review a local fixture.",
                                       "review_sha256": plan["review_sha256"], "confirmed": True})
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "retire_preview"})


def test_changed_proposed_instruction_cannot_reuse_ratings(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    rated_trial(service, store, ident, monkeypatch)
    with store.db:
        store.db.execute("UPDATE workforce_improvement_proposals SET proposed_instruction=? WHERE id=?",
                         ("Different synthetic instruction", ident))
    with pytest.raises(ValueError, match="instructions changed"):
        workforce_trial(service, ident, {"action": "approval_preview"})
