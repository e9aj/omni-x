"""Owner-reviewed, durable admission window for Goal milestone dispatch.

The window limits new job claims, including specialist children. It never
interrupts work already running. Absence of a window preserves existing goals.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time


def dispatch_window(steps: list) -> dict | None:
    if not steps or not isinstance(steps[0], dict):
        raise ValueError("goal dispatch window checkpoint is invalid")
    value = steps[0].get("dispatch_window")
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != {"seconds", "started_at"}
            or type(value["seconds"]) is not int or not 60 <= value["seconds"] <= 86400
            or (value["started_at"] is not None and
                (type(value["started_at"]) not in (int, float) or not math.isfinite(value["started_at"])
                 or value["started_at"] <= 0))):
        raise ValueError("goal dispatch window checkpoint is invalid")
    return value


def dispatch_expired(steps: list, now: float) -> bool:
    window = dispatch_window(steps)
    # A configured window without a start is not valid for dispatch.
    return bool(window and (window["started_at"] is None
                or now < window["started_at"]
                or now >= window["started_at"] + window["seconds"]))


def goal_dispatch_window_request(store, body: dict) -> dict:
    if not isinstance(body, dict):
        raise ValueError("dispatch window request is invalid")
    action = body.get("action")
    fields = {"action", "goal_id", "seconds"}
    if action == "save":
        fields |= {"review_sha256", "confirmed"}
    elif action != "preview":
        raise ValueError("dispatch window action is invalid")
    if (set(body) != fields or not isinstance(body["goal_id"], str)
            or not re.fullmatch(r"[0-9a-f-]{36}", body["goal_id"])
            or (body["seconds"] is not None and
                (type(body["seconds"]) is not int or not 60 <= body["seconds"] <= 86400))):
        raise ValueError("dispatch window fields are invalid")
    if action == "save" and (body["confirmed"] is not True or not isinstance(body["review_sha256"], str)
                              or not re.fullmatch(r"[a-f0-9]{64}", body["review_sha256"])):
        raise ValueError("dispatch window confirmation is required")
    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        row = store.db.execute("SELECT state,current_step,steps_json,acceptance_json,updated FROM goals WHERE id=?",
                               (body["goal_id"],)).fetchone()
        if not row or row["state"] != "draft" or row["current_step"] != 0:
            raise ValueError("only an unstarted draft can change its dispatch window")
        steps = json.loads(row["steps_json"])
        from .store import _valid_goal_checkpoint_shape
        if (not _valid_goal_checkpoint_shape(steps, json.loads(row["acceptance_json"]), 0)
                or any(s.get("job_id") or s.get("attempts") or s.get("state") != "pending" for s in steps)):
            raise ValueError("goal checkpoint is not an untouched draft")
        existing = dispatch_window(steps)
        if existing and existing["started_at"] is not None:
            raise ValueError("a started dispatch window cannot be changed")
        checkpoint = {"goal_id": body["goal_id"], "steps": steps, "criteria": json.loads(row["acceptance_json"]),
                      "updated": row["updated"], "seconds": body["seconds"]}
        digest = hashlib.sha256(json.dumps(checkpoint, sort_keys=True, ensure_ascii=False,
                                           separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        if action == "preview":
            return {"goal_id": body["goal_id"], "current_seconds": existing["seconds"] if existing else None,
                    "seconds": body["seconds"], "review_sha256": digest}
        if digest != body["review_sha256"]:
            raise ValueError("goal changed since dispatch window review; preview again")
        if body["seconds"] is None:
            steps[0].pop("dispatch_window", None)
        else:
            steps[0]["dispatch_window"] = {"seconds": body["seconds"], "started_at": None}
        now = time.time()
        store.db.execute("UPDATE goals SET steps_json=?,updated=? WHERE id=?",
                         (json.dumps(steps, ensure_ascii=False), now, body["goal_id"]))
        store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_dispatch_window_reviewed',?,?)",
                         (body["goal_id"], "Owner reviewed the dispatch window; no work started", now))
    return {"goal": store.get_goal(body["goal_id"])}
