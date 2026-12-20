"""Controlled Workforce evaluations never contact a provider in these tests."""
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workforce_trial import workforce_trial


@pytest.fixture
def trial_fixture(tmp_path, monkeypatch):
    store = Store(tmp_path / "trial.sqlite")
    settings = Settings(provider="omniroute", model="fixture:free", free_models=["fixture:free"],
                        mode="FREE", allow_paid=False, tool_policy="ask")
    current = [settings]
    service = TaskService(settings, store, tmp_path, settings_provider=lambda: current[0])
    monkeypatch.setattr(service, "start", lambda: None)
    def no_network(*args, **kwargs):
        raise AssertionError("Unexpected provider access")
    monkeypatch.setattr("omnix.routing.execute_provider", no_network)
    monkeypatch.setattr("omnix.runtime.SkillsManager.relevant_context", no_network)
    ident = store.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review evidence carefully"}], "")
    team = next(t for t in store.workforce() if t["id"] == ident)
    parent = store.create_job("Fixture parent")
    for _ in range(3):
        job = store.create_job("Fixture assignment", parent_job_id=parent, delegation_role="Reviewer",
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": ident,
                    "workforce_revision": team["revision"], "specialist_tools": [],
                    "specialist_model": None, "specialist_connection_id": None, "settings_binding": {"version": 1, "provider": "fixture", "endpoint_sha256": "a" * 64}})
        assert store.claim_job(job)
        assert store.finish_job(job, "failed")
    store.generate_workforce_improvement_proposals()
    proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"]
                    if p["signal"] == "repeated_failures")
    if not proposal["evidence_current"]:
        store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
    yield service, store, current, proposal["id"], ident
    service.close()
    store.db.close()


def start_trial(service, ident):
    case = "Explain the evidence needed to review a local change."
    plan = workforce_trial(service, ident, {"action": "preview", "test_case": case})
    body = {"action": "start", "test_case": case, "review_sha256": plan["review_sha256"], "confirmed": True}
    return plan, body, workforce_trial(service, ident, body)


def test_explicit_trial_records_real_usage_and_separate_owner_ratings(trial_fixture, monkeypatch):
    service, store, _, ident, team_id = trial_fixture
    case = "Explain the evidence needed to review a local change."
    plan = workforce_trial(service, ident, {"action": "preview", "test_case": case})
    assert workforce_trial(service, ident, {"action": "status"}) == {"state": "none"}
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "start", "test_case": case,
                                         "review_sha256": plan["review_sha256"], "confirmed": False})
    _, body, started = start_trial(service, ident)
    with pytest.raises(ValueError, match="already exists"):
        workforce_trial(service, ident, body)
    calls = []
    def fake_provider(settings, messages, tools, parameters, on_delta, cancel_event, **kwargs):
        assert settings.mode == "FREE" and not settings.allow_paid and settings.tool_policy == "deny"
        assert tools == [] and parameters["max_tokens"] <= 512
        calls.append(messages)
        return {"model": settings.model, "choices": [{"message": {"content": "Create a reviewed fixture answer."}}],
                "usage": {"prompt_tokens": 31, "completion_tokens": 9}}
    monkeypatch.setattr("omnix.routing.execute_provider", fake_provider)
    queued = workforce_trial(service, ident, {"action": "status"})
    for side in ("baseline", "candidate"):
        service._run(queued["sides"][side]["job_id"])
    status = workforce_trial(service, ident, {"action": "status"})
    assert status["state"] == "settled" and len(calls) == 2, [
        store.job(s["job_id"])["error"] for s in status["sides"].values()]
    assert all(s["state"] == "completed" and s["reported_tokens"] == 40 and s["duration_seconds"] >= 0
               for s in status["sides"].values())
    assert store.request_budget(started["trial_id"])["used"] == 2
    review = workforce_trial(service, ident, {"action": "review"})
    assert review["results"]["baseline"] == "Create a reviewed fixture answer."
    rating = {"action": "rate", "snapshot_sha256": review["snapshot_sha256"],
              "ratings": {"baseline": 3, "candidate": 4}, "confirmed": True}
    assert workforce_trial(service, ident, rating)["state"] == "rated"
    with pytest.raises(ValueError, match="already rated"):
        workforce_trial(service, ident, rating)
    assert store.workforce_improvement_proposal(ident)["state"] == "pending"
    assert next(t for t in store.workforce() if t["id"] == team_id)["revision"] == plan["source_revision"]
    events = store.db.execute("SELECT detail FROM events WHERE kind LIKE 'workforce_trial_%'").fetchall()
    encoded = json.dumps([r["detail"] for r in events])
    assert case not in encoded and "fixture answer" not in encoded and plan["baseline"] not in encoded


def test_changed_route_or_evidence_cannot_dispatch(trial_fixture, monkeypatch):
    service, store, current, ident, _ = trial_fixture
    _, _, started = start_trial(service, ident)
    status = workforce_trial(service, ident, {"action": "status"})
    current[0] = replace(current[0], model="other:free", free_models=["other:free"])
    service._run(status["sides"]["baseline"]["job_id"])
    assert store.job(status["sides"]["baseline"]["job_id"])["state"] == "failed"
    assert store.request_budget(started["trial_id"])["used"] == 0
    current[0] = replace(current[0], model="fixture:free", free_models=["fixture:free"], mode="SMART")
    service._run(status["sides"]["candidate"]["job_id"])
    assert store.job(status["sides"]["candidate"]["job_id"])["state"] == "failed"
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "review"})


def test_stale_preview_and_tool_calls_fail_closed(trial_fixture, monkeypatch):
    service, store, current, ident, _ = trial_fixture
    case = "Review a synthetic fixture."
    plan = workforce_trial(service, ident, {"action": "preview", "test_case": case})
    with pytest.raises(ValueError, match="changed"):
        workforce_trial(service, ident, {"action": "start", "test_case": case + " changed",
                                        "review_sha256": plan["review_sha256"], "confirmed": True})
    start_trial(service, ident)
    def tool_response(settings, messages, tools, parameters, on_delta, cancel_event, **kwargs):
        return {"model": settings.model, "choices": [{"message": {"content": "", "tool_calls": [
            {"id": "test", "type": "function", "function": {"name": "run_command", "arguments": "{}"}}]}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3}}
    monkeypatch.setattr("omnix.routing.execute_provider", tool_response)
    monkeypatch.setattr("omnix.tools.ToolRegistry.call", lambda *a, **k: pytest.fail("tool invoked"))
    status = workforce_trial(service, ident, {"action": "status"})
    service._run(status["sides"]["baseline"]["job_id"])
    assert store.job(status["sides"]["baseline"]["job_id"])["state"] == "failed"
    assert workforce_trial(service, ident, {"action": "status"})["sides"]["baseline"]["result_sha256"] is None


def test_concurrent_start_is_single_and_survives_reopen(trial_fixture):
    service, store, _, ident, _ = trial_fixture
    case = "Review a synthetic local example."
    plan = workforce_trial(service, ident, {"action": "preview", "test_case": case})
    body = {"action": "start", "test_case": case, "review_sha256": plan["review_sha256"], "confirmed": True}
    def start():
        try:
            return workforce_trial(service, ident, body)["trial_id"]
        except ValueError:
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: start(), range(4)))
    assert len([r for r in results if r]) == 1
    reopened = Store(store.path)
    try:
        from omnix.workforce_trial import _summary
        status = _summary(reopened, ident)
        assert status["trial_id"] == next(r for r in results if r)
        assert all(s["state"] == "queued" for s in status["sides"].values())
        assert reopened.request_budget(status["trial_id"])["used"] == 0
    finally:
        reopened.db.close()


def test_changed_source_revision_blocks_queued_trial(trial_fixture):
    service, store, _, ident, team_id = trial_fixture
    _, _, started = start_trial(service, ident)
    team = next(t for t in store.workforce() if t["id"] == team_id)
    tasks = [dict(t, prompt="A different reviewed instruction") for t in team["tasks"]]
    store.update_workforce(team_id, team["name"], tasks, team["shared_context"], team["revision"])
    status = workforce_trial(service, ident, {"action": "status"})
    for side in status["sides"].values():
        service._run(side["job_id"])
    assert all(s["state"] == "failed" for s in workforce_trial(service, ident, {"action": "status"})["sides"].values())
    assert store.request_budget(started["trial_id"])["used"] == 0


def test_unexpected_model_and_unreported_usage_are_not_comparable(trial_fixture, monkeypatch):
    service, store, _, ident, _ = trial_fixture
    start_trial(service, ident)
    def mismatched(settings, *args, **kwargs):
        return {"model": "untrusted upstream identity", "choices": [{"message": {"content": "Private result"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2}}
    monkeypatch.setattr("omnix.routing.execute_provider", mismatched)
    status = workforce_trial(service, ident, {"action": "status"})
    service._run(status["sides"]["baseline"]["job_id"])
    def no_usage(settings, *args, **kwargs):
        return {"model": settings.model, "choices": [{"message": {"content": "Private result"}}], "usage": {}}
    monkeypatch.setattr("omnix.routing.execute_provider", no_usage)
    service._run(status["sides"]["candidate"]["job_id"])
    status = workforce_trial(service, ident, {"action": "status"})
    assert status["sides"]["baseline"]["state"] == "failed"
    assert status["sides"]["candidate"]["reported_tokens"] is None
    with pytest.raises(ValueError):
        workforce_trial(service, ident, {"action": "review"})
    assert not store.db.execute("SELECT 1 FROM usage WHERE model='untrusted upstream identity'").fetchone()
    assert not store.db.execute("SELECT 1 FROM events WHERE detail LIKE '%untrusted upstream identity%'").fetchone()
