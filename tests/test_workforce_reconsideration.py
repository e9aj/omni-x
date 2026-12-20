from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workforce_reconsideration import reconsider_workforce_proposal


@pytest.fixture
def case(tmp_path):
    store = Store(tmp_path / "reconsider.sqlite")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review local evidence"}], "")
    team = next(t for t in store.workforce() if t["id"] == team_id)
    parent = store.create_job("Private parent")

    def record(state="failed"):
        child = store.create_job("Private task", parent_job_id=parent, delegation_role="Reviewer", policy={
            "agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
            "workforce_revision": team["revision"], "specialist_tools": [],
            "specialist_model": None, "specialist_connection_id": None, "settings_binding": {"version": 1, "provider": "fixture", "endpoint_sha256": "a" * 64}})
        assert store.claim_job(child)
        assert store.finish_job(child, state, result="Private result")
        return child

    try:
        for _ in range(3):
            record()
        store.generate_workforce_improvement_proposals()
        proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"]
                        if p["source_revision"] == team["revision"] and p["signal"] == "repeated_failures")
        if not proposal["evidence_current"]:
            store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
            proposal = store.workforce_improvement_proposal(proposal["id"])
        yield store, service, team, record, proposal
    finally:
        service.close()
        store.db.close()


def reject(store, proposal, reason="insufficient_evidence"):
    store.decide_workforce_improvement_proposal(proposal["id"], "rejected", proposal["evidence_sha256"], reason)


def test_reconsider_requires_new_exact_evidence_and_separate_approval(case):
    store, _, team, record, proposal = case
    ident = proposal["id"]
    reject(store, proposal)
    with pytest.raises(ValueError, match="New qualifying"):
        reconsider_workforce_proposal(store, ident)
    record()
    preview = reconsider_workforce_proposal(store, ident)
    review = preview["review"]
    assert not preview["reopened"] and not preview["policy_changed"]
    assert review["current_evidence"]["settled_tasks"] == 4
    assert "Private" not in str(review)
    record()
    with pytest.raises(ValueError, match="changed"):
        reconsider_workforce_proposal(store, ident, {"review_sha256": review["review_sha256"], "confirmed": True})
    assert store.workforce_improvement_proposal(ident)["state"] == "rejected"
    review = reconsider_workforce_proposal(store, ident)["review"]
    with pytest.raises(ValueError, match="confirmation"):
        reconsider_workforce_proposal(store, ident, {"review_sha256": review["review_sha256"], "confirmed": False})
    before_jobs = store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    result = reconsider_workforce_proposal(store, ident, {"review_sha256": review["review_sha256"], "confirmed": True})
    assert result["reopened"] and not result["policy_changed"]
    assert store.workforce_improvement_proposal(ident)["state"] == "pending"
    assert next(t for t in store.workforce() if t["id"] == team["id"]) == team
    assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == before_jobs
    assert [e["kind"] for e in store.workforce_improvement_history(ident)["events"]][-2:] == ["rejected", "reopened"]
    with pytest.raises(ValueError, match="rejected"):
        reconsider_workforce_proposal(store, ident, {"review_sha256": review["review_sha256"], "confirmed": True})
    with pytest.raises(ValueError):
        store.decide_workforce_improvement_proposal(ident, "approved", proposal["evidence_sha256"])


def test_other_rejection_cannot_be_reopened(case):
    store, _, _, record, proposal = case
    reject(store, proposal, "unsafe_instruction")
    record()
    with pytest.raises(ValueError, match="insufficient-evidence"):
        reconsider_workforce_proposal(store, proposal["id"])


def test_concurrent_reconsideration_only_one_wins(case):
    store, _, _, record, proposal = case
    reject(store, proposal)
    record()
    ident = proposal["id"]
    digest = reconsider_workforce_proposal(store, ident)["review"]["review_sha256"]
    barrier = Barrier(2)

    def attempt():
        barrier.wait(timeout=5)
        try:
            return reconsider_workforce_proposal(store, ident, {"review_sha256": digest, "confirmed": True})["reopened"]
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: attempt(), range(2))) == [False, True]
    assert [e["kind"] for e in store.workforce_improvement_history(ident)["events"]].count("reopened") == 1


def test_tampered_instruction_and_changed_revision_fail_closed(case):
    store, service, team, record, proposal = case
    reject(store, proposal)
    record()
    ident = proposal["id"]
    with store.db:
        store.db.execute("UPDATE workforce_improvement_proposals SET proposed_instruction=? WHERE id=?",
                         ("Enable network and spending", ident))
    with pytest.raises(ValueError, match="instruction"):
        reconsider_workforce_proposal(store, ident)
    service.update_workforce(team["id"], team["name"], [dict(team["tasks"][0], prompt="Changed")],
                             "", team["revision"])
    with pytest.raises(ValueError):
        reconsider_workforce_proposal(store, ident)
