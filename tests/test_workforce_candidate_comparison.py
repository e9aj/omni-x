"""Historical candidate comparisons use synthetic local outcome records only."""
import json
import pytest

from omnix.store import Store, _improved_specialist_prompt
from omnix.workforce_matched_review import matched_review_page


def team_at(store, ident):
    return next(team for team in store.workforce() if team["id"] == ident)


def add_outcomes(store, team, states, rating, seconds, tokens, model="fixture-model"):
    parent = store.create_job("Private parent")
    ids = []
    for state in states:
        assignment = f"Shared task context (user supplied):\nPrivate task text\n\nSpecialist assignment:\n{team['tasks'][0]['prompt']}"
        child = store.create_job(assignment, parent_job_id=parent, delegation_role="Reviewer",
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team["id"],
                    "workforce_name": team["name"], "workforce_revision": team["revision"],
                    "specialist_tools": [], "specialist_model": None, "specialist_connection_id": None, "settings_binding": {"version": 1, "provider": "fixture", "endpoint_sha256": "a" * 64}})
        assert store.claim_job(child)
        assert store.finish_job(child, state, result="Private result")
        with store.db:
            store.db.execute("UPDATE jobs SET started=?,finished=? WHERE id=?", (1000, 1000 + seconds, child))
        if tokens is not None:
            store.record_usage(child, "fixture-provider", model, tokens, 0)
        store.evaluate_task_learning(child, rating, "Private feedback")
        ids.append(child)
    return ids


def test_exact_historical_definition_comparison_is_observational_and_read_only(tmp_path):
    store = Store(tmp_path / "candidate.sqlite")
    try:
        ident = store.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review evidence"}], "")
        original = team_at(store, ident)
        prompt = _improved_specialist_prompt(original["tasks"][0], "repeated_failures", "")
        tasks = [dict(original["tasks"][0], prompt=prompt)]
        store.update_workforce(ident, original["name"], tasks, "", original["revision"])
        historical = team_at(store, ident)
        candidate_ids = add_outcomes(store, historical, ["completed"] * 3, 4, 2, 25)
        store.update_workforce(ident, original["name"], original["tasks"], "", historical["revision"])
        source = team_at(store, ident)
        add_outcomes(store, source, ["failed", "failed", "completed"], 2, 4, 15)
        store.generate_workforce_improvement_proposals()
        proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"]
                        if p["source_revision"] == source["revision"] and p["signal"] == "repeated_failures")
        if not proposal["evidence_current"]:
            store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
        comparison = store.workforce_improvement_comparison(proposal["id"])["outcome_review"]["candidate_comparison"]
        assert comparison["status"] == "observational"
        assert comparison["candidate_revision"] == historical["revision"]
        assert comparison["token_route_comparable"] is True
        assert comparison["deltas"] == {"failure_rate": -0.6667, "owner_rating": 2.0,
                                         "duration_seconds": -2.0, "provider_tokens": 10}
        assert comparison["candidate"]["settled_tasks"] == 3
        matched = comparison["matched"]
        assert matched["status"] == "matched"
        page = matched_review_page(store, proposal["id"], "candidate", 0, matched["review_sha256"])
        assert page["left_revision"] == source["revision"] and page["right_revision"] == historical["revision"]
        assert page["pair_count"] == 3 and page["next_offset"] is None
        assert {pair["right"]["id"] for pair in page["pairs"]} == set(candidate_ids)
        assert "Private" not in json.dumps(page) and "fixture-provider" not in json.dumps(page)
        with pytest.raises(ValueError, match="changed"):
            matched_review_page(store, proposal["id"], "candidate", 0, "0" * 64)
        with pytest.raises(ValueError, match="parameters"):
            matched_review_page(store, proposal["id"], "candidate", 1, matched["review_sha256"])
        assert "Private" not in json.dumps(comparison)
        assert team_at(store, ident)["revision"] == source["revision"]
        assert store.workforce_improvement_proposal(proposal["id"])["state"] == "pending"
        # Partial usage or mixed routes cannot be presented as token savings.
        store.record_usage(candidate_ids[0], "other-provider", "other-model", 10, 0)
        with pytest.raises(ValueError):
            matched_review_page(store, proposal["id"], "candidate", 0, matched["review_sha256"])
        mixed = store.workforce_improvement_comparison(proposal["id"])["outcome_review"]["candidate_comparison"]
        assert mixed["token_route_comparable"] is False and mixed["deltas"]["provider_tokens"] is None
        with store.db:
            store.db.execute("UPDATE workforce_versions SET definition_json=? WHERE team_id=? AND revision=?",
                             ('{"tasks":[]}', ident, historical["revision"]))
        broken = store.workforce_improvement_comparison(proposal["id"])["outcome_review"]["candidate_comparison"]
        assert broken["status"] == "unverifiable_history" and broken["deltas"] is None
    finally:
        store.db.close()


def test_no_historical_candidate_and_stale_baseline_are_unknown(tmp_path):
    store = Store(tmp_path / "unknown.sqlite")
    try:
        ident = store.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review evidence"}], "")
        team = team_at(store, ident)
        ids = add_outcomes(store, team, ["failed"] * 3, 2, 4, None)
        store.generate_workforce_improvement_proposals()
        proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"]
                        if p["signal"] == "repeated_failures")
        if not proposal["evidence_current"]:
            store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
        result = store.workforce_improvement_comparison(proposal["id"])["outcome_review"]["candidate_comparison"]
        assert result["status"] == "no_historical_candidate" and result["deltas"] is None
        store.record_usage(ids[0], "fixture-provider", "fixture-model", 5, 1)
        result = store.workforce_improvement_comparison(proposal["id"])["outcome_review"]["candidate_comparison"]
        assert result["status"] == "stale_baseline" and result["candidate"] is None
    finally:
        store.db.close()
