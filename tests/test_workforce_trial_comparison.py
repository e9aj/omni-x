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
