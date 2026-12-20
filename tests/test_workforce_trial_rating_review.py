"""Corrections are local, append-only and bound to exact saved trial evidence."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from omnix.workforce_trial import workforce_trial
from omnix.workforce_trial_rating_review import rating_history
from omnix.store import Store
from test_workforce_trial import trial_fixture
from test_workforce_trial_approval import rated_trial


def preview(service, ident, ratings=None):
    return workforce_trial(service, ident, {
        "action": "rating_correction_preview", "ratings": ratings or {"baseline": 2, "candidate": 4},
        "reason": "Correct the source score after reviewing the saved result.",
    })["review"]


def save_body(review):
    return {"action": "rating_correction_save", "ratings": review["ratings"], "reason": review["reason"],
            "review_sha256": review["review_sha256"], "confirmed": True}


def test_correction_is_append_only_and_invalidates_approval_even_after_return_to_original(trial_fixture, monkeypatch):
    service, store, _, ident, team_id = trial_fixture
    status = rated_trial(service, store, ident, monkeypatch)
    original = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    before = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_trial_rated'",
                              (status["trial_id"],)).fetchone()["detail"]
    review = preview(service, ident)
    assert workforce_trial(service, ident, {"action": "status"})["ratings"]["ratings"]["baseline"] == 3
    with pytest.raises(ValueError):
        workforce_trial(service, ident, save_body(review) | {"confirmed": False})
    with pytest.raises(ValueError, match="changed"):
        workforce_trial(service, ident, save_body(review) | {"reason": review["reason"] + " Again."})

    def save(_):
        try:
            return workforce_trial(service, ident, save_body(review))["recorded"]
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, range(2))) == [False, True]
    corrected = workforce_trial(service, ident, {"action": "status"})
    assert corrected["rating_corrections"] == 1 and corrected["ratings"]["ratings"]["baseline"] == 2
    back = preview(service, ident, {"baseline": 3, "candidate": 4})
    workforce_trial(service, ident, save_body(back))
    fresh = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    assert fresh["ratings"] == original["ratings"] and fresh["review_sha256"] != original["review_sha256"]
    with pytest.raises(ValueError, match="changed"):
        workforce_trial(service, ident, {"action": "approve", "review_sha256": original["review_sha256"], "confirmed": True})
    assert store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_trial_rated'",
                            (status["trial_id"],)).fetchone()["detail"] == before
    assert store.workforce_improvement_proposal(ident)["state"] == "pending"
    assert next(t for t in store.workforce() if t["id"] == team_id)["revision"]
    assert store.request_budget(status["trial_id"])["used"] == 2
    events = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_trial_rating_corrected'",
                              (status["trial_id"],)).fetchall()
    assert len(events) == 2 and "Synthetic result" not in json.dumps([r["detail"] for r in events])


@pytest.mark.parametrize("changes", [
    {"reason": "short"}, {"reason": "api_key=example with a sufficiently long reason"},
    {"ratings": {"baseline": True, "candidate": 4}}, {"ratings": {"baseline": 3, "candidate": 4}},
    {"ratings": {"baseline": 0, "candidate": 4}}, {"unexpected": True},
])
def test_invalid_corrections_do_not_write(trial_fixture, monkeypatch, changes):
    service, store, _, ident, _ = trial_fixture
    status = rated_trial(service, store, ident, monkeypatch)
    body = {"action": "rating_correction_preview", "ratings": {"baseline": 2, "candidate": 4},
            "reason": "Correct the source score after reviewing the saved result."} | changes
    with pytest.raises(ValueError):
        workforce_trial(service, ident, body)
    assert store.db.execute("SELECT count(*) FROM events WHERE task_id=? AND kind='workforce_trial_rating_corrected'",
                            (status["trial_id"],)).fetchone()[0] == 0


def test_changed_result_or_approved_proposal_cannot_correct(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    status = rated_trial(service, store, ident, monkeypatch)
    review = preview(service, ident)
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed fixture result", status["sides"]["baseline"]["job_id"]))
    with pytest.raises(ValueError):
        workforce_trial(service, ident, save_body(review))


def test_approved_proposal_cannot_correct(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    rated_trial(service, store, ident, monkeypatch)
    review = preview(service, ident)
    approval = workforce_trial(service, ident, {"action": "approval_preview"})["review"]
    workforce_trial(service, ident, {"action": "approve", "review_sha256": approval["review_sha256"], "confirmed": True})
    with pytest.raises(ValueError, match="pending"):
        workforce_trial(service, ident, save_body(review))


def test_correction_survives_reopen_and_corrupt_history_fails_closed(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    status = rated_trial(service, store, ident, monkeypatch)
    workforce_trial(service, ident, save_body(preview(service, ident)))
    path = store.db.execute("PRAGMA database_list").fetchone()["file"]
    reopened = Store(Path(path))
    try:
        assert rating_history(reopened, status["trial_id"])["ratings"] == {"baseline": 2, "candidate": 4}
        with reopened.db:
            reopened.db.execute("UPDATE events SET detail='{}' WHERE task_id=? AND kind='workforce_trial_rating_corrected'",
                                (status["trial_id"],))
        with pytest.raises(ValueError, match="history is invalid"):
            rating_history(reopened, status["trial_id"])
        with pytest.raises(ValueError, match="history is invalid"):
            workforce_trial(service, ident, {"action": "approval_preview"})
    finally:
        reopened.db.close()
