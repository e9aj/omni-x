"""Seed completed and failed synthetic tasks in a fresh packaged-UI database."""
from __future__ import annotations

import json
import os
from pathlib import Path

from omnix.store import Store


def main() -> int:
    root = os.environ.get("OMNIX_DATA_DIR")
    if not root:
        raise SystemExit("OMNIX_DATA_DIR must point at the isolated synthetic desktop data directory")
    store = Store(Path(root) / "omnix.sqlite3")
    team_id = store.save_workforce("Synthetic learning team", [
        {"role": "Synthetic reviewer", "prompt": "Review only the synthetic fixture"},
    ], "Synthetic learning context")
    team, = [item for item in store.workforce() if item["id"] == team_id]
    agent = team["tasks"][0]
    task_id = store.create_job("Packaged task learning synthetic fixture")
    if not store.finish_job(task_id, "completed", result="Synthetic parent result; no provider was called"):
        raise SystemExit("Could not complete the synthetic learning parent")
    policy = {"agent_id": agent["agent_id"], "workforce_id": team_id, "workforce_name": team["name"], "workforce_revision": team["revision"]}
    child_id = store.create_job("Synthetic Workforce history fixture", parent_job_id=task_id, delegation_role="Synthetic reviewer", policy=policy)
    if not store.claim_job(child_id):
        raise SystemExit("Could not start the synthetic learning fixture")
    if not store.finish_job(child_id, "completed", result="Synthetic result; no provider was called"):
        raise SystemExit("Could not complete the synthetic learning fixture")
    store.record_usage(child_id, "synthetic-provider", "synthetic-model", 120, 30)
    store.db.execute("UPDATE delegations SET state='completed', result='Synthetic result; no provider was called' WHERE child_job_id=?", (child_id,))
    store.db.commit()
    adaptive_team_id = store.save_workforce("Synthetic adaptive learning team", [
        {"role": "Synthetic adaptive reviewer", "prompt": "Review only the isolated adaptive-learning fixture"},
    ], "Synthetic baseline for adaptive-learning acceptance")
    adaptive_team = next(item for item in store.workforce() if item["id"] == adaptive_team_id)
    adaptive_agent = adaptive_team["tasks"][0]
    adaptive_parent = store.create_job("Synthetic adaptive-learning history parent")
    if not store.finish_job(adaptive_parent, "completed", result="Synthetic parent; no provider was called"):
        raise SystemExit("Could not complete the adaptive-learning synthetic parent")
    adaptive_policy = {"agent_id": adaptive_agent["agent_id"], "workforce_id": adaptive_team_id,
                       "workforce_name": adaptive_team["name"], "workforce_revision": adaptive_team["revision"]}
    for index, state in enumerate(("completed", "failed", "failed")):
        auto_child = store.create_job(f"Synthetic adaptive outcome {index + 1}", parent_job_id=adaptive_parent,
                                      delegation_role="Synthetic adaptive reviewer", policy=adaptive_policy)
        if not store.claim_job(auto_child):
            raise SystemExit("Could not start the adaptive-learning synthetic outcome")
        if not store.finish_job(auto_child, state, result="Synthetic outcome; no provider was called" if state == "completed" else None,
                                error="Synthetic failure; no provider was called" if state == "failed" else None):
            raise SystemExit("Could not settle an adaptive-learning synthetic outcome")
        store.db.execute("UPDATE delegations SET state=?, result=?, error=? WHERE child_job_id=?",
                         (state, "Synthetic outcome; no provider was called" if state == "completed" else None,
                          "Synthetic failure; no provider was called" if state == "failed" else None, auto_child))
        if state == "completed":
            store.record_usage(auto_child, "synthetic-provider", "synthetic-model", 120, 30)
    store.db.commit()
    proposals = store.generate_workforce_improvement_proposals()
    if len(proposals) != 1:
        raise SystemExit("Could not seed the bounded synthetic Workforce improvement proposal")

    # A separate synthetic, already-applied revision with later deterioration
    # lets the packaged journey exercise the guarded rollback user path without
    # changing the independent approve-and-apply scenario above.
    rollback_team_id = store.save_workforce("Synthetic rollback learning team", [
        {"role": "Synthetic rollback reviewer", "prompt": "Original synthetic baseline instruction"},
    ], "Synthetic rollback baseline context")
    rollback_team = next(item for item in store.workforce() if item["id"] == rollback_team_id)
    rollback_agent = rollback_team["tasks"][0]
    rollback_policy = {"agent_id": rollback_agent["agent_id"], "workforce_id": rollback_team_id,
                       "workforce_name": rollback_team["name"], "workforce_revision": rollback_team["revision"]}
    rollback_parent = store.create_job("Synthetic rollback baseline parent")
    for index, state in enumerate(("failed", "failed", "completed")):
        child = store.create_job(f"Synthetic rollback baseline outcome {index + 1}", parent_job_id=rollback_parent,
                                 delegation_role=rollback_agent["role"], policy=rollback_policy)
        if not store.finish_job(child, state, result="Synthetic baseline outcome" if state == "completed" else None,
                                error="Synthetic baseline failure" if state == "failed" else None):
            raise SystemExit("Could not seed synthetic rollback baseline outcomes")
    rollback_proposals = store.generate_workforce_improvement_proposals()
    rollback_proposal = next((store.workforce_improvement_proposal(item) for item in rollback_proposals
                              if store.workforce_improvement_proposal(item)["workforce_id"] == rollback_team_id), None)
    if not rollback_proposal:
        raise SystemExit("Could not generate the synthetic rollback proposal")
    store.decide_workforce_improvement_proposal(
        rollback_proposal["id"], "approved", rollback_proposal["evidence_sha256"])
    revised_tasks = [dict(rollback_agent, prompt=rollback_proposal["proposed_instruction"])]
    store.update_workforce(rollback_team_id, rollback_team["name"], revised_tasks,
                           rollback_team["shared_context"], rollback_team["revision"], rollback_proposal["id"])
    applied_team = next(item for item in store.workforce() if item["id"] == rollback_team_id)
    applied_policy = {**rollback_policy, "workforce_revision": applied_team["revision"]}
    followup_parent = store.create_job("Synthetic rollback follow-up parent")
    for index in range(3):
        child = store.create_job(f"Synthetic rollback follow-up failure {index + 1}", parent_job_id=followup_parent,
                                 delegation_role=rollback_agent["role"], policy=applied_policy)
        if not store.finish_job(child, "failed", error="Synthetic follow-up failure"):
            raise SystemExit("Could not seed synthetic rollback deterioration outcomes")
    rollback_followup = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                             if item["id"] == rollback_proposal["id"])
    if rollback_followup["state"] != "applied" or not rollback_followup["deterioration_signal"]:
        raise SystemExit("Synthetic rollback proposal did not reach the expected deterioration state")

    failed_id = store.create_job("Packaged failed task learning synthetic fixture")
    if not store.finish_job(failed_id, "failed", error="Synthetic failure; no provider was called"):
        raise SystemExit("Could not seed the synthetic failed learning task")
    store.db.close()
    print(json.dumps({"completed": child_id, "failed": failed_id,
                      "improvement_proposal_id": proposals[0], "agent_id": agent["agent_id"],
                      "workforce_revision": team["revision"], "team_name": team["name"],
                      "adaptive_agent_id": adaptive_agent["agent_id"],
                      "adaptive_workforce_revision": adaptive_team["revision"],
                      "adaptive_workforce_id": adaptive_team_id,
                      "rollback_proposal_id": rollback_proposal["id"],
                      "rollback_team_id": rollback_team_id,
                      "rollback_source_revision": rollback_team["revision"],
                      "rollback_applied_revision": applied_team["revision"]}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
