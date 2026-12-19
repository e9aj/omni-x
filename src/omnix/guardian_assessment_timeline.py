"""Revision-bound, text-free assessment activity for local owner review."""
from __future__ import annotations

import json
import math

from .guardian_finding_history import EVENT_KINDS

PAGE_SIZE = 25
KINDS = frozenset(EVENT_KINDS) | {
    "created", "state_changed", "authorization_renewed", "draft_authorised",
    "closure_acknowledged", "source_review_completed", "secret_review_completed",
    "dependency_review_completed", "passive_http_review_completed", "sarif_imported", "bandit_imported",
}
TIMELINE_CATEGORIES = {
    "reviews": frozenset({"source_review_completed", "secret_review_completed", "dependency_review_completed",
                          "passive_http_review_completed", "sarif_imported", "bandit_imported"}),
    "decisions": frozenset(EVENT_KINDS),
    "authorisation": frozenset({"created", "state_changed", "authorization_renewed",
                                 "draft_authorised", "closure_acknowledged"}),
}


def read_assessment_timeline(db, assessment_id: str, body: object) -> dict:
    if not isinstance(body, dict) or set(body) not in (
            {"before", "expected_updated"}, {"before", "expected_updated", "category"}):
        raise ValueError("assessment timeline request is invalid")
    before, updated = body["before"], body["expected_updated"]
    category = body.get("category", "all")
    if not isinstance(category, str) or category not in {"all", *TIMELINE_CATEGORIES}:
        raise ValueError("assessment timeline category is invalid")
    if (before is not None and (type(before) is not int or not 0 < before < 2**53)
            or type(updated) not in (int, float) or not 0 < updated <= 253402300799 or not math.isfinite(updated)):
        raise ValueError("assessment timeline revision or cursor is invalid")
    row = db.execute("SELECT updated FROM security_assessments WHERE id=?", (assessment_id,)).fetchone()
    if not row or row["updated"] != updated:
        raise ValueError("assessment changed; refresh before reviewing activity")
    kinds = TIMELINE_CATEGORIES.get(category)
    if before is not None:
        cursor = db.execute("SELECT kind FROM security_assessment_events WHERE assessment_id=? AND id=?",
                            (assessment_id, before)).fetchone()
        if not cursor or kinds is not None and cursor["kind"] not in kinds:
            raise ValueError("assessment timeline cursor is invalid")
    # Bind the fixed, server-owned kind list as data. The SQL remains constant
    # for every category, including the unfiltered view.
    kind_filter = json.dumps(sorted(kinds)) if kinds is not None else None
    parameters = (assessment_id, before, before, kind_filter, kind_filter, PAGE_SIZE + 1)
    rows = db.execute(
        "SELECT id,kind,created FROM security_assessment_events WHERE assessment_id=? "
        "AND (? IS NULL OR id < ?) AND (? IS NULL OR kind IN (SELECT value FROM json_each(?))) "
        "ORDER BY id DESC LIMIT ?", parameters).fetchall()
    events = []
    for event in rows[:PAGE_SIZE]:
        ident, created = event["id"], event["created"]
        if (type(ident) is not int or not 0 < ident < 2**53 or type(created) not in (int, float)
                or not 0 < created <= 253402300799 or not math.isfinite(created)):
            raise ValueError("assessment timeline event is invalid")
        events.append({"id": ident, "created": created, "kind": event["kind"] if event["kind"] in KINDS else "unrecognised"})
    return {"assessment_id": assessment_id, "updated": updated, "events": events,
            "next_before": events[-1]["id"] if len(rows) > PAGE_SIZE else None,
            "provenance": "saved_activity_not_independent_verification",
            **({"category": category} if "category" in body else {})}
