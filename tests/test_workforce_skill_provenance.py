import json

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.mark.parametrize("context,format_name", [("", "plain"), ("Shared context", "shared"), ("Shared context", "goal")])
def test_skill_candidate_verifies_actual_saved_instruction_and_rechecks(tmp_path, context, format_name):
    store = Store(tmp_path / "skill-provenance.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Local team", [{"role": "Reader", "prompt": "Review evidence.",
                                                       "allowed_tools": []}], context)
        team = next(t for t in store.workforce() if t["id"] == team_id)
        member = team["tasks"][0]
        instruction = member["prompt"]
        if format_name == "plain":
            prompt = instruction
        elif format_name == "shared":
            prompt = f"Shared task context (user supplied):\nprivate assignment\n\nSpecialist assignment:\n{instruction}"
        else:
            prompt = (f"Goal milestone:\nprivate assignment\n\nSaved Workforce context (owner-authored):\n{context}"
                      f"\n\nSpecialist role: Reader\nSaved specialist instructions:\n{instruction}")
        parent = store.create_job("synthetic parent")
        policy = {"workforce_id": team_id, "agent_id": member["agent_id"], "workforce_revision": team["revision"]}

        def complete(text):
            child = store.create_job(text, parent_job_id=parent, policy=policy, delegation_role="Reader")
            assert store.finish_job(child, "completed", result="private result")
            return child

        for _ in range(3):
            complete(prompt)
        draft = service.skill_draft_from_workforce(team_id, member["agent_id"], team["revision"])
        assert instruction in draft["instructions"]
        assert "private assignment" not in json.dumps(draft) and "private result" not in json.dumps(draft)
        forged = complete("Unrelated instructions with matching metadata")
        with pytest.raises(ValueError, match="instructions could not be verified"):
            service.skill_draft_from_workforce(team_id, member["agent_id"], team["revision"])
        store.db.execute("UPDATE jobs SET prompt=? WHERE id=?", (prompt, forged))
        store.db.commit()
        refreshed = service.skill_draft_from_workforce(team_id, member["agent_id"], team["revision"])
        assert refreshed["source_outcome_sha256"] != draft["source_outcome_sha256"]
    finally:
        service.close()
        store.db.close()


def test_plain_instruction_cannot_omit_saved_shared_context(tmp_path):
    store = Store(tmp_path / "context.sqlite3")
    try:
        team_id = store.save_workforce("Local team", [{"role": "Reader", "prompt": "Review evidence."}], "Shared context")
        team = next(t for t in store.workforce() if t["id"] == team_id)
        parent = store.create_job("synthetic parent")
        for _ in range(3):
            child = store.create_job("Review evidence.", parent_job_id=parent, delegation_role="Reader", policy={
                "workforce_id": team_id, "agent_id": team["tasks"][0]["agent_id"], "workforce_revision": team["revision"]})
            assert store.finish_job(child, "completed")
        with pytest.raises(ValueError, match="instructions could not be verified"):
            store.workforce_skill_candidate(team_id, team["tasks"][0]["agent_id"], team["revision"])
    finally:
        store.db.close()
