"""Independent corroboration uses synthetic Strict Free responses only."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json

import pytest

from test_workforce_trial import trial_fixture, start_trial
from omnix.workforce_trial import workforce_trial
from omnix.workforce_corroboration import workforce_corroboration
from omnix.workforce_trial_approval import trial_approval_review


def rated_primary(fixture, monkeypatch):
    service, store, current, ident, team = fixture
    def provider(settings, messages, tools, parameters, on_delta, cancel_event, **kwargs):
        assert settings.mode == "FREE" and not settings.allow_paid and settings.tool_policy == "deny"
        assert tools == [] and parameters["max_tokens"] <= 512
        return {"model": settings.model, "choices": [{"message": {"content": "A reviewed synthetic answer."}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 5}}
    monkeypatch.setattr("omnix.routing.execute_provider", provider)
    start_trial(service, ident)
    status = workforce_trial(service, ident, {"action": "status"})
    for side in status["sides"].values():
        service._run(side["job_id"])
    review = workforce_trial(service, ident, {"action": "review"})
    workforce_trial(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                   "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    return service, store, current, ident


def begin(service, ident):
    case = "Compare two synthetic examples of a local review."
    plan = workforce_corroboration(service, ident, {"action": "preview", "test_case": case})
    body = {"action": "start", "test_case": case, "review_sha256": plan["review_sha256"], "confirmed": True}
    return body, workforce_corroboration(service, ident, body)


def test_corroboration_requires_distinct_review_and_separate_rating(trial_fixture, monkeypatch):
    service, store, _, ident = rated_primary(trial_fixture, monkeypatch)
    with pytest.raises(ValueError, match="distinct"):
        workforce_corroboration(service, ident, {"action": "preview", "test_case": "Explain the evidence needed to review a local change."})
    body, started = begin(service, ident)
    with pytest.raises(ValueError, match="already exists"):
        workforce_corroboration(service, ident, body)
    proposal = store.workforce_improvement_proposal(ident)
    with pytest.raises(ValueError, match="Rate or explicitly retire"):
        trial_approval_review(store, proposal)
    status = workforce_corroboration(service, ident, {"action": "status"})
    for side in status["summary"]["sides"].values():
        service._run(side["job_id"])
    review = workforce_corroboration(service, ident, {"action": "review"})
    assert review["results"]["candidate"] == "A reviewed synthetic answer."
    with pytest.raises(ValueError, match="incomplete or superseded"):
        workforce_corroboration(service, ident, {"action": "retire_preview"})
    rated = workforce_corroboration(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                     "ratings": {"baseline": 4, "candidate": 2}, "confirmed": True})
    assert rated["state"] == "rated"
    approval = trial_approval_review(store, proposal)
    assert approval["corroboration"]["ratings"]["candidate"] == 2
    assert "quality" in approval["observed_tradeoffs"]
    assert store.workforce_improvement_proposal(ident)["state"] == "pending"
    preview = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "approve", "review_sha256": preview["review_sha256"],
                                        "confirmed": True})
    approved = workforce_trial(service, ident, {"action": "approve", "review_sha256": preview["review_sha256"],
                               "confirmed": True, "acknowledged_tradeoffs": preview["observed_tradeoffs"]})
    assert approved["state"] == "approved"
    assert store.request_budget(started["trial_id"])["used"] == 2
    events = store.db.execute("SELECT detail FROM events WHERE kind LIKE 'workforce_corroboration_%'").fetchall()
    assert "synthetic answer" not in json.dumps([r["detail"] for r in events])
    assert body["test_case"] not in json.dumps([r["detail"] for r in events])
    with pytest.raises(ValueError):
        workforce_corroboration(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                   "ratings": {"baseline": 4, "candidate": 2}, "confirmed": True})


def test_concurrent_start_and_changed_route_fail_closed(trial_fixture, monkeypatch):
    service, store, current, ident = rated_primary(trial_fixture, monkeypatch)
    case = "Review a different synthetic case."
    plan = workforce_corroboration(service, ident, {"action": "preview", "test_case": case})
    body = {"action": "start", "test_case": case, "review_sha256": plan["review_sha256"], "confirmed": True}
    def start():
        try:
            return workforce_corroboration(service, ident, body)
        except ValueError:
            return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(r is not None for r in pool.map(lambda _: start(), range(3))) == 1
    status = workforce_corroboration(service, ident, {"action": "status"})
    current[0] = replace(current[0], model="changed:free", free_models=["changed:free"])
    for side in status["summary"]["sides"].values():
        service._run(side["job_id"])
    assert store.request_budget(status["summary"]["trial_id"])["used"] == 0
    assert all(s["state"] == "failed" for s in workforce_corroboration(service, ident, {"action": "status"})["summary"]["sides"].values())
    with pytest.raises(ValueError):
        workforce_corroboration(service, ident, {"action": "review"})
    preview = workforce_corroboration(service, ident, {"action": "retire_preview"})
    workforce_corroboration(service, ident, {"action": "retire", "snapshot_sha256": preview["snapshot_sha256"], "confirmed": True})
    assert trial_approval_review(store, store.workforce_improvement_proposal(ident))["corroboration"]["state"] == "retired"
    with pytest.raises(ValueError, match="already exists"):
        workforce_corroboration(service, ident, body)


def test_stale_primary_or_result_invalidates_approval(trial_fixture, monkeypatch):
    service, store, _, ident = rated_primary(trial_fixture, monkeypatch)
    _, started = begin(service, ident)
    status = workforce_corroboration(service, ident, {"action": "status"})
    for side in status["summary"]["sides"].values():
        service._run(side["job_id"])
    review = workforce_corroboration(service, ident, {"action": "review"})
    workforce_corroboration(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                  "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    with store.db:
        store.db.execute("UPDATE jobs SET result='Changed synthetic answer' WHERE id=?",
                         (status["summary"]["sides"]["candidate"]["job_id"],))
    with pytest.raises(ValueError, match="Rate or explicitly retire"):
        trial_approval_review(store, store.workforce_improvement_proposal(ident))


def test_changed_prompt_cannot_reuse_rated_corroboration(trial_fixture, monkeypatch):
    service, store, _, ident = rated_primary(trial_fixture, monkeypatch)
    begin(service, ident)
    status = workforce_corroboration(service, ident, {"action": "status"})
    for side in status["summary"]["sides"].values():
        service._run(side["job_id"])
    review = workforce_corroboration(service, ident, {"action": "review"})
    workforce_corroboration(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                  "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    with store.db:
        store.db.execute("UPDATE jobs SET prompt='Changed synthetic prompt' WHERE id=?",
                         (status["summary"]["sides"]["candidate"]["job_id"],))
    with pytest.raises(ValueError, match="binding changed"):
        trial_approval_review(store, store.workforce_improvement_proposal(ident))


def test_rated_corroboration_can_be_explicitly_retired_after_primary_correction(trial_fixture, monkeypatch):
    service, store, _, ident = rated_primary(trial_fixture, monkeypatch)
    begin(service, ident)
    status = workforce_corroboration(service, ident, {"action": "status"})
    for side in status["summary"]["sides"].values():
        service._run(side["job_id"])
    review = workforce_corroboration(service, ident, {"action": "review"})
    workforce_corroboration(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                  "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    fields = {"ratings": {"baseline": 4, "candidate": 3}, "reason": "Corrected the synthetic primary quality assessment."}
    correction = workforce_trial(service, ident, {"action": "rating_correction_preview", **fields})["review"]
    workforce_trial(service, ident, {"action": "rating_correction_save", **fields,
                                    "review_sha256": correction["review_sha256"], "confirmed": True})
    with pytest.raises(ValueError, match="primary trial changed"):
        trial_approval_review(store, store.workforce_improvement_proposal(ident))
    retirement = workforce_corroboration(service, ident, {"action": "retire_preview"})
    workforce_corroboration(service, ident, {"action": "retire", "snapshot_sha256": retirement["snapshot_sha256"], "confirmed": True})
    assert trial_approval_review(store, store.workforce_improvement_proposal(ident))["corroboration"]["state"] == "retired"

def test_second_case_rating_correction_is_reviewed_append_only_and_invalidates_approval(trial_fixture, monkeypatch):
    service, store, _, ident = rated_primary(trial_fixture, monkeypatch)
    _, started = begin(service, ident)
    status = workforce_corroboration(service, ident, {"action": "status"})
    for side in status["summary"]["sides"].values():
        service._run(side["job_id"])
    review = workforce_corroboration(service, ident, {"action": "review"})
    workforce_corroboration(service, ident, {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
                                  "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    old_approval = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    fields = {"ratings": {"baseline": 4, "candidate": 2}, "reason": "Corrected the synthetic second-case quality assessment."}
    with pytest.raises(ValueError):
        workforce_corroboration(service, ident, {"action": "rating_correction_preview", **fields, "reason": "password=secret"})
    preview = workforce_corroboration(service, ident, {"action": "rating_correction_preview", **fields})["review"]
    body = {"action": "rating_correction_save", **fields, "review_sha256": preview["review_sha256"], "confirmed": True}
    def save():
        try:
            return workforce_corroboration(service, ident, body)["recorded"]
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(lambda _: save(), range(3))) == 1
    current = workforce_corroboration(service, ident, {"action": "status"})
    assert current["ratings"] == fields["ratings"] and current["rating_corrections"] == 1
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "approve", "review_sha256": old_approval["review_sha256"],
                                        "confirmed": True, "acknowledged_tradeoffs": old_approval["observed_tradeoffs"]})
    new_approval = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    assert new_approval["review_sha256"] != old_approval["review_sha256"]
    assert "quality" in new_approval["observed_tradeoffs"]
    assert store.request_budget(started["trial_id"])["used"] == 2
    events = store.db.execute("SELECT kind FROM events WHERE task_id=? AND kind LIKE 'workforce_corroboration_%' ORDER BY id", (ident,)).fetchall()
    assert [e["kind"] for e in events] == ["workforce_corroboration_created", "workforce_corroboration_rated",
                                          "workforce_corroboration_rating_corrected"]
