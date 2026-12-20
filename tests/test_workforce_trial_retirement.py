from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from omnix.store import Store
from omnix.workforce_trial import workforce_trial, validate_trial_job
from omnix.workforce_trial_history import MAX_ATTEMPTS
from test_workforce_trial import trial_fixture, start_trial  # isolated synthetic fixture


def settle_failed(store, status):
    for side in status["sides"].values():
        assert store.claim_job(side["job_id"])
        assert store.finish_job(side["job_id"], "failed", error="synthetic failure")


def retire(service, ident):
    review = workforce_trial(service, ident, {"action": "retire_preview"})
    body = {"action": "retire", "snapshot_sha256": review["snapshot_sha256"], "confirmed": True}
    return review, body, workforce_trial(service, ident, body)


def test_retirement_preserves_history_and_requires_fresh_retry_approval(trial_fixture, monkeypatch):
    service, store, settings, ident, _ = trial_fixture
    _, old_start, first = start_trial(service, ident)
    status = workforce_trial(service, ident, {"action": "status"})
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "retire_preview"})
    settle_failed(store, status)
    review = workforce_trial(service, ident, {"action": "retire_preview"})
    body = {"action": "retire", "snapshot_sha256": review["snapshot_sha256"], "confirmed": True}
    with pytest.raises(ValueError):
        workforce_trial(service, ident, body | {"confirmed": False})
    with service._inflight_lock:
        service._inflight.add(status["sides"]["baseline"]["job_id"])
    try:
        with pytest.raises(ValueError, match="settle"):
            workforce_trial(service, ident, body)
    finally:
        with service._inflight_lock:
            service._inflight.clear()
    assert workforce_trial(service, ident, body)["state"] == "retired"
    with pytest.raises(ValueError):
        workforce_trial(service, ident, old_start)
    retired = workforce_trial(service, ident, {"action": "status"})
    assert retired["state"] == "retired" and retired["attempt_count"] == 1
    assert retired["history"][0]["trial_id"] == first["trial_id"]
    assert store.request_budget(first["trial_id"])["limit_count"] == 2
    job = store.job(status["sides"]["baseline"]["job_id"])
    with pytest.raises(ValueError):
        validate_trial_job(service, job, settings[0])
    case = old_start["test_case"]
    plan = workforce_trial(service, ident, {"action": "preview", "test_case": case})
    assert plan["review_sha256"] != old_start["review_sha256"]
    with pytest.raises(ValueError):
        workforce_trial(service, ident, old_start)
    started = workforce_trial(service, ident, old_start | {"review_sha256": plan["review_sha256"]})
    assert started["trial_id"] != first["trial_id"]
    current = workforce_trial(service, ident, {"action": "status"})
    assert current["attempt_count"] == 2 and len(current["history"]) == 2
    assert all(s["state"] == "queued" for s in current["sides"].values())
    def fixture_provider(selected, *args, **kwargs):
        return {"model": selected.model, "choices": [{"message": {"content": "Synthetic retry answer"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2}}
    monkeypatch.setattr("omnix.routing.execute_provider", fixture_provider)
    for side in current["sides"].values():
        service._run(side["job_id"])
    review = workforce_trial(service, ident, {"action": "review"})
    rated = workforce_trial(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                            "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    assert rated["state"] == "rated" and rated["history"][0]["retired"]
    assert store.workforce_improvement_proposal(ident)["state"] == "pending"
    reopened = Store(store.path)
    try:
        from omnix.workforce_trial import _summary
        assert _summary(reopened, ident)["history"][0]["trial_id"] == first["trial_id"]
    finally:
        reopened.db.close()


def test_stale_retirement_and_attempt_limit_are_enforced(trial_fixture):
    service, store, _, ident, _ = trial_fixture
    for number in range(MAX_ATTEMPTS):
        if number == 0:
            start_trial(service, ident)
        else:
            start_trial(service, ident)
        status = workforce_trial(service, ident, {"action": "status"})
        settle_failed(store, status)
        review = workforce_trial(service, ident, {"action": "retire_preview"})
        body = {"action": "retire", "snapshot_sha256": review["snapshot_sha256"], "confirmed": True}
        if number == 0:
            with store.db:
                store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("changed fixture", status["sides"]["baseline"]["job_id"]))
            with pytest.raises(ValueError, match="changed"):
                workforce_trial(service, ident, body)
            review = workforce_trial(service, ident, {"action": "retire_preview"})
            body["snapshot_sha256"] = review["snapshot_sha256"]
        def attempt(_):
            try:
                workforce_trial(service, ident, body)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(attempt, range(2))) == [False, True]
    with pytest.raises(ValueError, match="limit"):
        workforce_trial(service, ident, {"action": "preview", "test_case": "Synthetic next case"})
    history = workforce_trial(service, ident, {"action": "status"})
    assert history["attempt_count"] == MAX_ATTEMPTS and len(history["history"]) == MAX_ATTEMPTS
    events = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_trial_retired'", (ident,)).fetchall()
    assert "synthetic failure" not in json.dumps([row["detail"] for row in events])


def test_complete_evidence_cannot_be_retired(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    start_trial(service, ident)
    status = workforce_trial(service, ident, {"action": "status"})
    def fixture_provider(settings, *args, **kwargs):
        return {"model": settings.model, "choices": [{"message": {"content": "Synthetic answer"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2}}
    monkeypatch.setattr("omnix.routing.execute_provider", fixture_provider)
    for side in status["sides"].values():
        service._run(side["job_id"])
    with pytest.raises(ValueError, match="incomplete"):
        workforce_trial(service, ident, {"action": "retire_preview"})
    assert workforce_trial(service, ident, {"action": "review"})["results"]["baseline"] == "Synthetic answer"


def test_missing_usage_can_be_retired_but_late_evidence_invalidates_retry(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    start_trial(service, ident)
    status = workforce_trial(service, ident, {"action": "status"})
    def no_usage(selected, *args, **kwargs):
        return {"model": selected.model, "choices": [{"message": {"content": "Synthetic answer"}}], "usage": {}}
    monkeypatch.setattr("omnix.routing.execute_provider", no_usage)
    for side in status["sides"].values():
        service._run(side["job_id"])
    status = workforce_trial(service, ident, {"action": "status"})
    assert status["can_retire"] and all(s["reported_tokens"] is None for s in status["sides"].values())
    retire(service, ident)
    case = "Review another synthetic example."
    plan = workforce_trial(service, ident, {"action": "preview", "test_case": case})
    job = status["sides"]["baseline"]["job_id"]
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic answer", job))
    with pytest.raises(ValueError, match="changed"):
        workforce_trial(service, ident, {"action": "start", "test_case": case,
                                        "review_sha256": plan["review_sha256"], "confirmed": True})
