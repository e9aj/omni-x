"""Comparison uses only controlled local job and usage evidence."""
import pytest

from omnix.workforce_trial import workforce_trial
from test_workforce_trial import trial_fixture, start_trial


def make_rated(service, store, ident, monkeypatch, missing_time=False):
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
        store.db.execute("UPDATE jobs SET started=?,finished=? WHERE id=?",
                         (100, 104, status["sides"]["baseline"]["job_id"]))
        store.db.execute("UPDATE jobs SET started=?,finished=? WHERE id=?",
                         (None if missing_time else 100, 102, status["sides"]["candidate"]["job_id"]))
    review = workforce_trial(service, ident, {"action": "review"})
    workforce_trial(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                   "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    return status


@pytest.mark.parametrize("missing_time", [False, True])
def test_exact_rated_comparison_and_unknown_time(trial_fixture, monkeypatch, missing_time):
    service, store, _, ident, _ = trial_fixture
    status = make_rated(service, store, ident, monkeypatch, missing_time)
    count = store.db.execute("SELECT count(*) FROM events").fetchone()[0]
    comparison = workforce_trial(service, ident, {"action": "comparison"})
    assert comparison["trial_id"] == status["trial_id"]
    assert comparison["metrics"]["baseline"] == {"quality": 3, "duration_seconds": 4, "reported_tokens": 8}
    assert comparison["metrics"]["candidate"] == {"quality": 4, "duration_seconds": None if missing_time else 2, "reported_tokens": 14}
    assert comparison["token_breakdown"] == {"baseline": {"input": 5, "output": 3}, "candidate": {"input": 11, "output": 3}}
    assert comparison["candidate_minus_source"] == {"quality": 1, "duration_seconds": None if missing_time else -2,
                                                     "reported_tokens": 6}
    assert comparison == workforce_trial(service, ident, {"action": "comparison"})
    assert store.db.execute("SELECT count(*) FROM events").fetchone()[0] == count
    assert store.request_budget(status["trial_id"])["used"] == 2
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed fixture", status["sides"]["candidate"]["job_id"]))
    with pytest.raises(ValueError, match="changed"):
        workforce_trial(service, ident, {"action": "comparison"})


def test_comparison_requires_ratings_and_unchanged_proposal(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "comparison"})
    make_rated(service, store, ident, monkeypatch)
    with store.db:
        store.db.execute("UPDATE workforce_improvement_proposals SET proposed_instruction=? WHERE id=?",
                         ("Changed synthetic instruction", ident))
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "comparison"})
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "comparison", "confirmed": True})


def test_comparison_rejects_reused_runtime_usage_link(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    status = make_rated(service, store, ident, monkeypatch)
    baseline = status["sides"]["baseline"]["job_id"]
    candidate = status["sides"]["candidate"]["job_id"]
    with store.db:
        link = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_trial_runtime_task'", (baseline,)).fetchone()[0]
        store.db.execute("UPDATE events SET detail=? WHERE task_id=? AND kind='workforce_trial_runtime_task'", (link, candidate))
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "comparison"})
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "approval_preview"})


def test_applied_comparison_requires_exact_approved_trial_and_current_revision(trial_fixture, monkeypatch):
    service, store, _, ident, team_id = trial_fixture
    make_rated(service, store, ident, monkeypatch)
    approval = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    workforce_trial(service, ident, {"action": "approve", "review_sha256": approval["review_sha256"], "confirmed": True,
                                   "acknowledged_tradeoffs": approval["observed_tradeoffs"]})
    proposal = store.workforce_improvement_proposal(ident)
    team = next(t for t in store.workforce() if t["id"] == team_id)
    tasks = [dict(t) for t in team["tasks"]]
    tasks[0]["prompt"] = proposal["proposed_instruction"]
    store.update_workforce(team_id, team["name"], tasks, team["shared_context"], team["revision"], ident)
    result = workforce_trial(service, ident, {"action": "comparison"})
    assert result["applied_revision"] == store.workforce_improvement_proposal(ident)["applied_revision"]
    assert result["approval_review_sha256"] == approval["review_sha256"]
    with store.db:
        store.db.execute("UPDATE workforce SET name=? WHERE id=?", ("Changed fixture team", team_id))
    with pytest.raises(ValueError, match="applied revision"):
        workforce_trial(service, ident, {"action": "comparison"})


def test_applied_comparison_rejects_changed_trial_approval_binding(trial_fixture, monkeypatch):
    service, store, _, ident, team_id = trial_fixture
    make_rated(service, store, ident, monkeypatch)
    approval = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    workforce_trial(service, ident, {"action": "approve", "review_sha256": approval["review_sha256"], "confirmed": True,
                                   "acknowledged_tradeoffs": approval["observed_tradeoffs"]})
    proposal = store.workforce_improvement_proposal(ident)
    team = next(t for t in store.workforce() if t["id"] == team_id)
    tasks = [dict(t) for t in team["tasks"]]
    tasks[0]["prompt"] = proposal["proposed_instruction"]
    store.update_workforce(team_id, team["name"], tasks, team["shared_context"], team["revision"], ident)
    with store.db:
        store.db.execute("UPDATE events SET detail='{}' WHERE task_id=? AND kind='workforce_improvement_approved'", (ident,))
    with pytest.raises(ValueError, match="Approved trial evidence"):
        workforce_trial(service, ident, {"action": "comparison"})
