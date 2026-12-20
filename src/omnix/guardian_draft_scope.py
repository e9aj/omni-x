"""Review and copy a bounded saved scope into a new, unauthorised draft."""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid

from .security_assessments import validate_saved_assessment_create

_ID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}")
_DIGEST = re.compile(r"[a-f0-9]{64}")


def review_draft_scope(db, source_id: str, body: object) -> dict:
    """Preview or create an exact scope subset. Called under the Store lock."""
    fields = {"action", "expected_updated", "title", "targets", "methods"}
    if not isinstance(body, dict) or not isinstance(body.get("action"), str) or body["action"] not in {"preview", "create"}:
        raise ValueError("draft scope review fields are invalid")
    creating = body["action"] == "create"
    if (set(body) != (fields | {"review_sha256", "owner_acknowledged"} if creating else fields)
            or not isinstance(source_id, str) or not _ID.fullmatch(source_id)
            or type(body["expected_updated"]) not in (int, float)
            or not math.isfinite(body["expected_updated"]) or body["expected_updated"] <= 0):
        raise ValueError("draft scope review fields are invalid")
    if creating and (body["owner_acknowledged"] is not True or not isinstance(body["review_sha256"], str)
                     or not _DIGEST.fullmatch(body["review_sha256"])):
        raise ValueError("explicit review of the exact draft scope is required")
    title = body["title"]
    if not isinstance(title, str) or any(ord(char) < 32 or ord(char) == 127 for char in title):
        raise ValueError("draft title is invalid")

    def prepare():
        source = db.execute("SELECT engagement,targets_json,methods_json,updated FROM security_assessments WHERE id=?", (source_id,)).fetchone()
        if not source or source["updated"] != body["expected_updated"]:
            raise ValueError("source assessment changed; reload and review the scope again")
        source_targets, source_methods = json.loads(source["targets_json"]), json.loads(source["methods_json"])
        targets, methods = body["targets"], body["methods"]
        if (not isinstance(targets, list) or not 1 <= len(targets) <= 20 or any(not isinstance(x, str) or x not in source_targets for x in targets)
                or not isinstance(methods, list) or not 1 <= len(methods) <= len(source_methods)
                or any(not isinstance(x, str) or x not in source_methods for x in methods)):
            raise ValueError("draft scope must be an exact subset of the saved assessment")
        clean = validate_saved_assessment_create({"title": title.strip(), "engagement": source["engagement"],
            "targets": targets, "methods": methods, "authorization_expires": None, "state": "draft"})
        review = {"source_id": source_id, "source_updated": source["updated"], **clean}
        digest = hashlib.sha256(json.dumps(review, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        return review, digest

    if not creating:
        review, digest = prepare()
        return {"review": review, "review_sha256": digest}
    with db:
        db.execute("BEGIN IMMEDIATE")
        review, digest = prepare()
        if digest != body["review_sha256"]:
            raise ValueError("draft scope differs from the reviewed preview")
        provenance = json.dumps({"source_id": source_id, "source_updated": review["source_updated"], "review_sha256": digest},
                                sort_keys=True, separators=(",", ":"))
        if db.execute("SELECT 1 FROM security_assessment_events WHERE kind='draft_scope_copied' AND detail=? LIMIT 1", (provenance,)).fetchone():
            raise ValueError("this exact draft was already created; refresh assessments before retrying")
        ident, now = str(uuid.uuid4()), time.time()
        db.execute("INSERT INTO security_assessments(id,title,engagement,targets_json,methods_json,authorization_expires,state,created,updated) VALUES (?,?,?,?,?,NULL,'draft',?,?)",
                   (ident, review["title"], review["engagement"], json.dumps(review["targets"]), json.dumps(review["methods"]), now, now))
        db.execute("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'created','Assessment record created; no scan started',?)", (ident, now))
        db.execute("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'draft_scope_copied',?,?)", (ident, provenance, now))
    return {"id": ident, "state": "draft", "review_sha256": digest}
