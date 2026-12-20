"""Exact local pages for long synthetic Workforce trial results."""
import pytest

from test_workforce_trial import trial_fixture, start_trial
from test_workforce_corroboration import rated_primary, begin
from omnix.workforce_trial import workforce_trial
from omnix.workforce_corroboration import workforce_corroboration


def long_provider(settings, messages, tools, parameters, on_delta, cancel_event, **kwargs):
    assert not tools and settings.mode == "FREE" and not settings.allow_paid
    return {"model": settings.model, "choices": [{"message": {"content": "Synthetic evidence. " * 250}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 500}}


def check_pages(request, snapshot, expected):
    offset = 0
    parts = []
    while True:
        page = request({"action": "result_page", "side": "baseline", "offset": offset,
                        "snapshot_sha256": snapshot})
        assert page["offset"] == offset and page["snapshot_sha256"] == snapshot
        parts.append(page["text"])
        if page["next_offset"] is None:
            break
        assert page["next_offset"] == offset + 2000
        offset = page["next_offset"]
    assert "".join(parts) == expected
    for invalid in (-1, 1, 6000, True):
        with pytest.raises(ValueError):
            request({"action": "result_page", "side": "baseline", "offset": invalid, "snapshot_sha256": snapshot})
    with pytest.raises(ValueError):
        request({"action": "result_page", "side": "baseline", "offset": 0, "snapshot_sha256": "a" * 64})


def test_long_primary_result_can_be_reviewed_and_approved(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    monkeypatch.setattr("omnix.routing.execute_provider", long_provider)
    start_trial(service, ident)
    status = workforce_trial(service, ident, {"action": "status"})
    for side in status["sides"].values():
        service._run(side["job_id"])
    request = lambda body: workforce_trial(service, ident, body)
    review = request({"action": "review"})
    assert review["results"] is None and review["result_lengths"]["baseline"] > 4000
    check_pages(request, review["snapshot_sha256"], "Synthetic evidence. " * 250)
    request({"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
             "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True})
    approval = request({"action": "approval_preview"})
    assert approval["results"] is None and approval["snapshot_sha256"] == review["snapshot_sha256"]
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?",
                         ("Changed synthetic result", status["sides"]["baseline"]["job_id"]))
    with pytest.raises(ValueError, match="changed"):
        request({"action": "result_page", "side": "baseline", "offset": 0,
                 "snapshot_sha256": review["snapshot_sha256"]})
    with pytest.raises(ValueError):
        request({"action": "approve", "review_sha256": approval["review"]["review_sha256"], "confirmed": True})


def test_long_corroboration_and_late_secret_are_checked(trial_fixture, monkeypatch):
    service, store, _, ident = rated_primary(trial_fixture, monkeypatch)
    monkeypatch.setattr("omnix.routing.execute_provider", long_provider)
    begin(service, ident)
    status = workforce_corroboration(service, ident, {"action": "status"})
    for side in status["summary"]["sides"].values():
        service._run(side["job_id"])
    request = lambda body: workforce_corroboration(service, ident, body)
    review = request({"action": "review"})
    assert review["results"] is None
    check_pages(request, review["snapshot_sha256"], "Synthetic evidence. " * 250)
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?",
                         ("Synthetic evidence. " * 250 + " password=example",
                          status["summary"]["sides"]["candidate"]["job_id"]))
    with pytest.raises(ValueError, match="safely"):
        request({"action": "review"})
    with pytest.raises(ValueError, match="safely"):
        request({"action": "result_page", "side": "baseline", "offset": 0,
                 "snapshot_sha256": request({"action": "status"})["snapshot_sha256"]})
