import json

from omnix.store import Store, _improved_specialist_prompt
from omnix.workforce_matched_comparison import matched_candidate_comparison


def test_matches_real_route_and_recorded_scope_without_copying_task_content(tmp_path):
    store = Store(tmp_path / "matched.sqlite")
    try:
        team_id = store.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review evidence"}], "")

        def team():
            return next(t for t in store.workforce() if t["id"] == team_id)

        original = team()
        prompt = _improved_specialist_prompt(original["tasks"][0], "repeated_failures", "")
        store.update_workforce(team_id, original["name"], [dict(original["tasks"][0], prompt=prompt)], "", original["revision"])
        candidate = team()

        def outcomes(version, specifications):
            parent = store.create_job("Private parent")
            for state, route, tools, tokens in specifications:
                assignment = f"Shared task context (user supplied):\nPrivate task\n\nSpecialist assignment:\n{version['tasks'][0]['prompt']}"
                child = store.create_job(assignment, parent_job_id=parent, delegation_role="Reviewer", policy={
                    "agent_id": version["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_revision": version["revision"], "specialist_tools": tools,
                    "specialist_model": None, "specialist_connection_id": None, "settings_binding": {"version": 1, "provider": "fixture", "endpoint_sha256": "a" * 64}})
                assert store.claim_job(child)
                assert store.finish_job(child, state, result="Private result")
                if tokens:
                    store.record_usage(child, "fixture-provider", route, tokens, 0)
                store.evaluate_task_learning(child, 4 if state == "completed" else 2, "Private feedback")

        outcomes(candidate, [("completed", "same", [], 20)] * 3 + [
            ("completed", "other", [], 100), ("completed", "same", ["write_file"], 100),
            ("completed", "same", [], 0)])
        store.update_workforce(team_id, original["name"], original["tasks"], "", candidate["revision"])
        source = team()
        outcomes(source, [("failed", "same", [], 10)] * 3 + [
            ("failed", "same", [], 10), ("completed", "unmatched", [], 10)])
        store.generate_workforce_improvement_proposals()
        proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"]
                        if p["source_revision"] == source["revision"] and p["signal"] == "repeated_failures")
        if not proposal["evidence_current"]:
            store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
        proposal = store.workforce_improvement_proposal(proposal["id"])
        result = matched_candidate_comparison(store.db, proposal, candidate["revision"])
        assert result["status"] == "matched"
        assert result["matched_per_side"] == 3
        assert result["baseline_excluded"] == 2 and result["candidate_excluded"] == 3
        assert "coverage" not in result  # Preserve the saved matched decision schema.
        assert result["deltas"]["failure_rate"] == -1
        assert result["deltas"]["owner_rating"] == 2
        assert result["deltas"]["provider_tokens"] == 10
        assert len(result["sample_sha256"]) == 64
        assert "Private" not in json.dumps(result)
        assert store.workforce_improvement_comparison(proposal["id"])["outcome_review"]["candidate_comparison"]["matched"] == result
        # Identical provider/model labels can refer to different gateways.
        # Neither a changed endpoint nor an unbound legacy job is comparable.
        for binding in ({"version": 1, "provider": "fixture", "endpoint_sha256": "b" * 64},
                        {"version": 1, "provider": "other", "endpoint_sha256": "a" * 64},
                        {"version": 1, "provider": "fixture", "endpoint_sha256": "invalid"}, None):
            with store.db:
                store.db.execute("UPDATE jobs SET policy_json=json_set(policy_json,'$.settings_binding',json(?)) "
                                 "WHERE json_extract(policy_json,'$.workforce_revision')=?",
                                 (json.dumps(binding), candidate["revision"]))
            different = matched_candidate_comparison(store.db, proposal, candidate["revision"])
            assert different["status"] == "insufficient" and different["matched_per_side"] == 0
            assert sum(different["coverage"]["right"].values()) == different["candidate_excluded"]
        with store.db:
            store.db.execute("UPDATE jobs SET policy_json=json_set(policy_json,'$.settings_binding',json(?)) "
                             "WHERE json_extract(policy_json,'$.workforce_revision')=?",
                             (json.dumps({"version": 1, "provider": "fixture", "endpoint_sha256": "a" * 64}), candidate["revision"]))
        # A changed assignment or an unverified instruction suffix cannot count
        # as evidence of comparable work, even with the same route and usage.
        with store.db:
            store.db.execute("UPDATE jobs SET prompt=replace(prompt,'Private task','Different task') "
                             "WHERE json_extract(policy_json,'$.workforce_revision')=?", (candidate["revision"],))
        different = matched_candidate_comparison(store.db, proposal, candidate["revision"])
        assert different["status"] == "insufficient" and different["matched_per_side"] == 0
        with store.db:
            store.db.execute("UPDATE jobs SET prompt=replace(prompt,'Different task','Private task') "
                             "WHERE json_extract(policy_json,'$.workforce_revision')=?", (candidate["revision"],))
        with store.db:
            store.db.execute("UPDATE usage SET model='changed' WHERE task_id IN (SELECT id FROM jobs WHERE "
                             "json_extract(policy_json,'$.workforce_revision')=?)", (candidate["revision"],))
        insufficient = matched_candidate_comparison(store.db, proposal, candidate["revision"])
        assert insufficient["status"] == "insufficient" and insufficient["deltas"] is None
    finally:
        store.db.close()
