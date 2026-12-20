"""Explicit read-only inspection of the exact next Goal evidence handoff."""
import hashlib
import re

from .goal_handoff_preview import goal_step_prompt_parts
from .store import _valid_goal_checkpoint_shape


def reviewed_goal_handoff_text(service, goal_id: str, expected_sha256: str) -> dict:
    if (not isinstance(goal_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", goal_id)
            or not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)):
        raise ValueError("Invalid handoff review request.")
    store = service.store
    # Read a single SQLite snapshot. No task, event, approval or budget is changed.
    with store._lock:
        store.db.execute("BEGIN")
        try:
            goal = store.get_goal(goal_id)
            if (not goal or goal["state"] not in {"draft", "paused"} or not _valid_goal_checkpoint_shape(
                    goal["steps"], goal["acceptance_criteria"], goal["current_step"])):
                raise ValueError("A valid stopped goal is required.")
            index = goal["current_step"]
            step = goal["steps"][index]
            if step["state"] != "pending" or step.get("job_id"):
                raise ValueError("The next milestone is no longer available for review.")
            _, _, _, handoff = goal_step_prompt_parts(service, goal, index)
            digest = hashlib.sha256(handoff.encode("utf-8")).hexdigest()
            if not handoff or len(handoff) > 10_000 or digest != expected_sha256:
                raise ValueError("The evidence handoff changed. Inspect it again.")
            return {"goal_id": goal_id, "step_id": step["id"], "step_index": index,
                    "handoff_sha256": digest, "text": handoff}
        finally:
            store.db.rollback()
