"""Opt-in local suggestions from durable Goal allowance, restart and review events.

Only event identifiers and consent decisions are recorded. No provider, task,
permission or scheduling APIs are called by this module.
"""
import json
import time

_LEDGER = "proactive_assistance"


def _consent(db, kind="proactive_consent"):
    row = db.execute("SELECT detail FROM events WHERE task_id=? AND kind=? ORDER BY id DESC LIMIT 1", (_LEDGER, kind)).fetchone()
    if not row:
        return False, 0
    try:
        data = json.loads(row["detail"])
        if type(data["enabled"]) is bool and type(data["after_event"]) is int and data["after_event"] >= 0:
            return data["enabled"], data["after_event"]
    except (TypeError, ValueError, KeyError):
        pass
    raise ValueError("Local assistance consent is unreadable. Review the local event ledger.")


def _suggestions(db, allowance, restart, rejection, event_id=None, *, dismissed=False, before=None, limit=20):
    sql = """WITH latest_decisions AS (
          SELECT detail,MAX(id) AS id FROM events WHERE task_id=?
            AND kind IN ('proactive_dismissed','proactive_restored') GROUP BY detail
        ) SELECT e.id,e.task_id,e.kind,g.current_step FROM events e
        JOIN goals g ON g.id=e.task_id
        LEFT JOIN request_budgets r ON r.id=g.id LEFT JOIN token_budgets t ON t.id=g.id
        LEFT JOIN latest_decisions l ON l.detail=CAST(e.id AS TEXT)
        LEFT JOIN events decision ON decision.id=l.id
        WHERE g.state='paused' AND g.updated<=e.created AND (
          (e.kind='goal_allowance_exhausted' AND ? AND e.id>? AND
            (r.used>=r.limit_count OR t.reserved>=t.limit_count))
          OR (e.kind='goal_restart_review_required' AND ? AND e.id>?)
          OR (e.kind='goal_milestone_rejected' AND ? AND e.id>? AND
            CASE WHEN g.current_step >= 0 AND json_valid(g.steps_json) THEN
              json_extract(g.steps_json, '$[' || g.current_step || '].state')='rejected'
            ELSE 0 END))
          AND COALESCE(decision.kind,'') """
    args = [_LEDGER, allowance[0], allowance[1], restart[0], restart[1], rejection[0], rejection[1]]
    sql += "= 'proactive_dismissed'" if dismissed else "!= 'proactive_dismissed'"
    if event_id is not None:
        sql += " AND e.id=?"
        args.append(event_id)
    if before is not None:
        sql += " AND e.id<?"
        args.append(before)
    rows = db.execute(sql + " ORDER BY e.id DESC LIMIT ?", [*args, limit]).fetchall()
    result = []
    for row in rows:
        kind = {"goal_restart_review_required": "restart", "goal_milestone_rejected": "rejection",
                "goal_allowance_exhausted": "allowance"}[row["kind"]]
        reason = {
            "restart": ("The previous process was interrupted. Help me identify the saved task and possible "
                        "effects to review before deciding whether to retry."),
            "allowance": ("Its shared allowance was exhausted. Help me identify what evidence to review and "
                          "what options to consider once I supply the saved checkpoint."),
            "rejection": ("The milestone result was rejected. Help me review the saved criterion and "
                          "rejection evidence before drafting a possible revision."),
        }[kind]
        result.append({"event_id": row["id"], "goal_id": row["task_id"], "milestone": row["current_step"] + 1,
                       "kind": kind,
                       "draft": (f"Review paused Goal {row['task_id']} at milestone {row['current_step'] + 1}. "
                                 f"{reason} Do not resume the goal, change permissions or increase spending.")})
    return result


def proactive_request(store, body):
    if isinstance(body, dict) and isinstance(body.get("action"), str) and body["action"].startswith("workflow_"):
        from .workflow_proactive import workflow_proactive_request
        return workflow_proactive_request(store, body)
    if not isinstance(body, dict) or body.get("action") not in {"list", "dismissed", "consent", "restart_consent", "rejection_consent", "review", "dismiss", "restore"}:
        raise ValueError("Invalid local assistance request.")
    action = body["action"]
    expected = {"action"} | ({"enabled"} if action in {"consent", "restart_consent", "rejection_consent"} else {"event_id"} if action in {"review", "dismiss", "restore"} else set())
    if action in {"list", "dismissed"} and "before" in body:
        expected.add("before")
    if set(body) != expected or (action in {"consent", "restart_consent", "rejection_consent"} and type(body["enabled"]) is not bool):
        raise ValueError("Invalid local assistance request.")
    if action in {"list", "dismissed"} and body.get("before") is not None and (
            type(body["before"]) is not int or not 1 <= body["before"] <= 9007199254740991):
        raise ValueError("Invalid local assistance cursor.")
    if action in {"review", "dismiss", "restore"} and (type(body["event_id"]) is not int or not 1 <= body["event_id"] <= 9007199254740991):
        raise ValueError("Invalid local assistance event.")
    with store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if action in {"consent", "restart_consent", "rejection_consent", "dismiss", "restore"} else "BEGIN")
        try:
            allowance = _consent(db)
            restart = _consent(db, "proactive_restart_consent")
            rejection = _consent(db, "proactive_rejection_consent")
            if action in {"consent", "restart_consent", "rejection_consent"}:
                current, consent_kind = {
                    "consent": (allowance, "proactive_consent"),
                    "restart_consent": (restart, "proactive_restart_consent"),
                    "rejection_consent": (rejection, "proactive_rejection_consent"),
                }[action]
            if action in {"consent", "restart_consent", "rejection_consent"} and body["enabled"] != current[0]:
                # Start with future events only when consent is granted.
                watermark = db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                           (_LEDGER, consent_kind, json.dumps({"enabled": body["enabled"], "after_event": watermark}), time.time()))
                if action == "consent":
                    allowance = (body["enabled"], watermark)
                elif action == "restart_consent":
                    restart = (body["enabled"], watermark)
                else:
                    rejection = (body["enabled"], watermark)
            enabled, restart_enabled, rejection_enabled = allowance[0], restart[0], rejection[0]
            if action in {"review", "dismiss", "restore"}:
                matches = _suggestions(db, allowance, restart, rejection, body["event_id"], dismissed=action == "restore")
                if not matches:
                    raise ValueError("This local suggestion is no longer available. Refresh the list.")
                if action == "review":
                    result = {"suggestion": matches[0]}
                else:
                    kind = "proactive_restored" if action == "restore" else "proactive_dismissed"
                    db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                               (_LEDGER, kind, str(body["event_id"]), time.time()))
            if action == "dismissed" or (action == "list" and "before" in body):
                rows = _suggestions(db, allowance, restart, rejection, dismissed=action == "dismissed",
                                    before=body.get("before"), limit=21)
                result = {"enabled": enabled, "restart_enabled": restart_enabled, "rejection_enabled": rejection_enabled, "suggestions": rows[:20],
                          "next_before": rows[19]["event_id"] if len(rows) > 20 else None}
            elif action != "review":
                result = {"enabled": enabled, "restart_enabled": restart_enabled, "rejection_enabled": rejection_enabled, "suggestions": _suggestions(db, allowance, restart, rejection)}
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
