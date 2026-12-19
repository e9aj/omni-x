"""Opt-in local suggestions from durable Goal allowance events.

Only event identifiers and consent decisions are recorded. No provider, task,
permission or scheduling APIs are called by this module.
"""
import json
import time

_LEDGER = "proactive_assistance"


def _consent(db):
    row = db.execute("SELECT detail FROM events WHERE task_id=? AND kind='proactive_consent' ORDER BY id DESC LIMIT 1", (_LEDGER,)).fetchone()
    if not row:
        return False, 0
    try:
        data = json.loads(row["detail"])
        if type(data["enabled"]) is bool and type(data["after_event"]) is int and data["after_event"] >= 0:
            return data["enabled"], data["after_event"]
    except (TypeError, ValueError, KeyError):
        pass
    raise ValueError("Local assistance consent is unreadable. Review the local event ledger.")


def _suggestions(db, after_event, event_id=None, *, dismissed=False, before=None, limit=20):
    sql = """WITH latest_decisions AS (
          SELECT detail,MAX(id) AS id FROM events WHERE task_id=?
            AND kind IN ('proactive_dismissed','proactive_restored') GROUP BY detail
        ) SELECT e.id,e.task_id,g.current_step FROM events e
        JOIN goals g ON g.id=e.task_id
        JOIN request_budgets r ON r.id=g.id JOIN token_budgets t ON t.id=g.id
        LEFT JOIN latest_decisions l ON l.detail=CAST(e.id AS TEXT)
        LEFT JOIN events decision ON decision.id=l.id
        WHERE e.kind='goal_allowance_exhausted' AND e.id>? AND g.state='paused'
          AND g.updated<=e.created AND (r.used>=r.limit_count OR t.reserved>=t.limit_count)
          AND COALESCE(decision.kind,'') """
    args = [_LEDGER, after_event]
    sql += "= 'proactive_dismissed'" if dismissed else "!= 'proactive_dismissed'"
    if event_id is not None:
        sql += " AND e.id=?"
        args.append(event_id)
    if before is not None:
        sql += " AND e.id<?"
        args.append(before)
    rows = db.execute(sql + " ORDER BY e.id DESC LIMIT ?", [*args, limit]).fetchall()
    return [{"event_id": row["id"], "goal_id": row["task_id"], "milestone": row["current_step"] + 1,
             "draft": (f"Review paused Goal {row['task_id']} at milestone {row['current_step'] + 1}. "
                       "Its shared allowance was exhausted. Help me identify what evidence to review and "
                       "what options to consider once I supply the saved checkpoint. Do not resume the goal, "
                       "change permissions or increase spending.")}
            for row in rows]


def proactive_request(store, body):
    if not isinstance(body, dict) or body.get("action") not in {"list", "dismissed", "consent", "review", "dismiss", "restore"}:
        raise ValueError("Invalid local assistance request.")
    action = body["action"]
    expected = {"action"} | ({"enabled"} if action == "consent" else {"event_id"} if action in {"review", "dismiss", "restore"} else set())
    if action in {"list", "dismissed"} and "before" in body:
        expected.add("before")
    if set(body) != expected or (action == "consent" and type(body["enabled"]) is not bool):
        raise ValueError("Invalid local assistance request.")
    if action in {"list", "dismissed"} and body.get("before") is not None and (
            type(body["before"]) is not int or not 1 <= body["before"] <= 9007199254740991):
        raise ValueError("Invalid local assistance cursor.")
    if action in {"review", "dismiss", "restore"} and (type(body["event_id"]) is not int or not 1 <= body["event_id"] <= 9007199254740991):
        raise ValueError("Invalid local assistance event.")
    with store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if action in {"consent", "dismiss", "restore"} else "BEGIN")
        try:
            enabled, watermark = _consent(db)
            if action == "consent" and body["enabled"] != enabled:
                enabled = body["enabled"]
                # Start with future events only when consent is granted.
                watermark = db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'proactive_consent',?,?)",
                           (_LEDGER, json.dumps({"enabled": enabled, "after_event": watermark}), time.time()))
            if action in {"review", "dismiss", "restore"}:
                matches = _suggestions(db, watermark, body["event_id"], dismissed=action == "restore") if enabled else []
                if not matches:
                    raise ValueError("This local suggestion is no longer available. Refresh the list.")
                if action == "review":
                    result = {"suggestion": matches[0]}
                else:
                    kind = "proactive_restored" if action == "restore" else "proactive_dismissed"
                    db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                               (_LEDGER, kind, str(body["event_id"]), time.time()))
            if action == "dismissed" or (action == "list" and "before" in body):
                rows = _suggestions(db, watermark, dismissed=action == "dismissed",
                                    before=body.get("before"), limit=21) if enabled else []
                result = {"enabled": enabled, "suggestions": rows[:20],
                          "next_before": rows[19]["event_id"] if len(rows) > 20 else None}
            elif action != "review":
                result = {"enabled": enabled, "suggestions": _suggestions(db, watermark) if enabled else []}
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
