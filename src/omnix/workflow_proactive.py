"""Local, opt-in suggestions for failed runs of unchanged saved workflows.

No execution or provider interfaces are used here. Only fixed metadata is
recorded in the event ledger; run results, errors and workflow text are omitted.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time

_LEDGER = "proactive_workflow_assistance"
_ID = re.compile(r"[a-f0-9-]{36}")
_SHA = re.compile(r"[a-f0-9]{64}")
_ACTIONS = ("agent", "external_agent", "integration", "approval", "text")


class WorkflowRunAlreadyBound(ValueError):
    """A second worker must not claim or terminate an already bound run."""


def workflow_revision(definition: object) -> str:
    return hashlib.sha256(json.dumps(definition, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def bind_workflow_run(db, run_id: str, workflow_id: str, revision: str) -> None:
    if not all(isinstance(value, str) and pattern.fullmatch(value)
               for value, pattern in ((run_id, _ID), (workflow_id, _ID), (revision, _SHA))):
        raise ValueError("Workflow run binding is invalid.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM events WHERE task_id=? AND kind='workflow_run_revision_bound' LIMIT 1", (run_id,)).fetchone():
            raise WorkflowRunAlreadyBound("This workflow run is already bound to a worker.")
        run = db.execute("SELECT workflow_id,state FROM workflow_runs WHERE id=?", (run_id,)).fetchone()
        workflow = db.execute("SELECT definition_json,updated FROM workflows WHERE id=?", (workflow_id,)).fetchone()
        if not run or run["workflow_id"] != workflow_id or run["state"] != "running" or not workflow:
            raise ValueError("The workflow run is no longer current.")
        if workflow_revision(json.loads(workflow["definition_json"])) != revision:
            raise ValueError("The saved workflow changed before execution.")
        detail = json.dumps({"workflow_id": workflow_id, "revision": revision, "updated": workflow["updated"]},
                            sort_keys=True, separators=(",", ":"))
        db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workflow_run_revision_bound',?,?)",
                   (run_id, detail, time.time()))


def _consent(db):
    row = db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workflow_proactive_consent' ORDER BY id DESC LIMIT 1",
                     (_LEDGER,)).fetchone()
    if not row:
        return False, 0
    try:
        data = json.loads(row["detail"])
        if set(data) == {"enabled", "after_event"} and type(data["enabled"]) is bool and type(data["after_event"]) is int and data["after_event"] >= 0:
            return data["enabled"], data["after_event"]
    except (TypeError, ValueError, KeyError):
        pass
    raise ValueError("Workflow suggestion consent is unreadable.")


def _suggestions(db, consent, *, event_id=None, before=None, dismissed=False):
    if not consent[0]:
        return [], None
    # A later run, even if still running or cancelled, makes this failure stale.
    # The binding must match the saved revision and its exact update timestamp.
    rows = db.execute("""WITH decisions AS (
        SELECT detail,MAX(id) AS id FROM events WHERE task_id=?
        AND kind IN ('workflow_proactive_dismissed','workflow_proactive_restored') GROUP BY detail
      )
      SELECT e.id,r.id AS run_id,r.workflow_id,b.detail,w.definition_json,w.updated,d.kind AS decision
      FROM events e JOIN workflow_runs r ON r.id=e.task_id
      JOIN workflows w ON w.id=r.workflow_id
      JOIN events b ON b.task_id=r.id AND b.kind='workflow_run_revision_bound'
      LEFT JOIN decisions x ON x.detail=CAST(e.id AS TEXT)
      LEFT JOIN events d ON d.id=x.id
      WHERE e.kind='workflow_run_failed' AND e.detail='failed' AND e.id>? AND r.state='failed'
        AND CASE WHEN json_valid(b.detail) THEN json_extract(b.detail,'$.workflow_id') END=r.workflow_id
        AND CASE WHEN json_valid(b.detail) THEN json_extract(b.detail,'$.updated') END=w.updated
        AND NOT EXISTS (SELECT 1 FROM workflow_runs newer WHERE newer.workflow_id=r.workflow_id
          AND (newer.created>r.created OR (newer.created=r.created AND newer.rowid>r.rowid)))
        AND (COALESCE(d.kind,'')='workflow_proactive_dismissed')=?
        AND (? IS NULL OR e.id=?) AND (? IS NULL OR e.id<?)
      ORDER BY e.id DESC LIMIT 21""", (_LEDGER, consent[1], int(dismissed), event_id, event_id, before, before)).fetchall()
    result = []
    for row in rows[:20]:
        try:
            binding = json.loads(row["detail"])
            revision = workflow_revision(json.loads(row["definition_json"]))
            if (set(binding) != {"workflow_id", "revision", "updated"} or binding["workflow_id"] != row["workflow_id"]
                    or binding["updated"] != row["updated"] or binding["revision"] != revision):
                continue
        except (TypeError, ValueError, KeyError):
            continue
        if not all(isinstance(value, str) and _ID.fullmatch(value) for value in (row["run_id"], row["workflow_id"])):
            continue
        result.append({"event_id": row["id"], "run_id": row["run_id"], "workflow_id": row["workflow_id"],
                       "revision": revision, "kind": "workflow_failure",
                       "draft": f"Review failed saved workflow {row['workflow_id']} (run {row['run_id']}). "
                                "Help me identify the evidence and possible effects to review before deciding on any next step. "
                                "Do not rerun the workflow, change permissions or spend money."})
    return result, rows[19]["id"] if len(rows) > 20 else None


def _failure_evidence(db, suggestion):
    """Project the bound saved definition and run onto fixed, non-content metadata."""
    row = db.execute("""SELECT r.state,r.created,r.finished,w.definition_json
        FROM workflow_runs r JOIN workflows w ON w.id=r.workflow_id
        WHERE r.id=? AND r.workflow_id=? AND length(w.definition_json)<=1000000""",
        (suggestion["run_id"], suggestion["workflow_id"])).fetchone()
    if (not row or row["state"] != "failed"
            or any(type(row[key]) not in (int, float) or not math.isfinite(row[key]) or row[key] <= 0
                   for key in ("created", "finished")) or row["finished"] < row["created"]):
        raise ValueError("The saved workflow run evidence is unavailable.")
    definition = json.loads(row["definition_json"])
    if not isinstance(definition, dict) or workflow_revision(definition) != suggestion["revision"]:
        raise ValueError("The saved workflow revision changed.")
    nodes = definition.get("nodes")
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 100:
        raise ValueError("The saved workflow structure is invalid.")
    counts = dict.fromkeys(_ACTIONS, 0)
    names, dependencies = set(), []
    for node in nodes:
        if (not isinstance(node, dict) or not isinstance(node.get("id"), str) or not 1 <= len(node["id"]) <= 100
                or node["id"] in names or node.get("action", "agent") not in _ACTIONS):
            raise ValueError("The saved workflow structure is invalid.")
        names.add(node["id"])
        counts[node.get("action", "agent")] += 1
        links = node.get("depends_on", [])
        if (not isinstance(links, list) or len(links) > 100 or any(not isinstance(link, str) for link in links)
                or len(set(links)) != len(links)):
            raise ValueError("The saved workflow dependencies are invalid.")
        dependencies.extend(links)
    if any(link not in names for link in dependencies):
        raise ValueError("The saved workflow dependencies are invalid.")
    return {"run_id": suggestion["run_id"], "workflow_id": suggestion["workflow_id"],
            "revision": suggestion["revision"], "started": row["created"], "finished": row["finished"],
            "planned_steps": len(nodes), "dependency_links": len(dependencies), "actions": counts}


def workflow_proactive_request(store, body):
    action = body.get("action") if isinstance(body, dict) else None
    actions = {"workflow_list", "workflow_dismissed", "workflow_consent", "workflow_review", "workflow_dismiss", "workflow_restore"}
    if not isinstance(action, str) or action not in actions:
        raise ValueError("Invalid workflow assistance request.")
    expected = {"action"}
    if action == "workflow_consent":
        expected.add("enabled")
        if type(body.get("enabled")) is not bool:
            raise ValueError("Invalid workflow assistance consent.")
    elif action in {"workflow_review", "workflow_dismiss", "workflow_restore"}:
        expected.add("event_id")
        if type(body.get("event_id")) is not int or not 0 < body["event_id"] <= 9007199254740991:
            raise ValueError("Invalid workflow assistance event.")
    elif "before" in body:
        expected.add("before")
        if body["before"] is not None and (type(body["before"]) is not int or not 0 < body["before"] <= 9007199254740991):
            raise ValueError("Invalid workflow assistance cursor.")
    if set(body) != expected:
        raise ValueError("Invalid workflow assistance fields.")
    with store._lock:
        db = store.db
        write = action in {"workflow_consent", "workflow_dismiss", "workflow_restore"}
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            consent = _consent(db)
            if action == "workflow_consent" and body["enabled"] != consent[0]:
                watermark = db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workflow_proactive_consent',?,?)",
                           (_LEDGER, json.dumps({"enabled": body["enabled"], "after_event": watermark}), time.time()))
                consent = body["enabled"], watermark
            if action in {"workflow_review", "workflow_dismiss", "workflow_restore"}:
                matches, _ = _suggestions(db, consent, event_id=body["event_id"], dismissed=action == "workflow_restore")
                if not matches:
                    raise ValueError("This workflow suggestion is no longer available. Refresh the list.")
                if action == "workflow_review":
                    result = {"suggestion": matches[0], "evidence": _failure_evidence(db, matches[0])}
                else:
                    kind = "workflow_proactive_restored" if action == "workflow_restore" else "workflow_proactive_dismissed"
                    db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                               (_LEDGER, kind, str(body["event_id"]), time.time()))
            if action != "workflow_review":
                items, cursor = _suggestions(db, consent, before=body.get("before"), dismissed=action == "workflow_dismissed")
                result = {"enabled": consent[0], "suggestions": items, "next_before": cursor}
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
