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


def _expiry(value: object) -> bool:
    return type(value) in (int, float) and 0 < value <= 253402300799 and math.isfinite(value)


def _unique_fields(pairs: list) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate evidence field")
    return fields


def _authorisation_evidence(kind: str, raw: str | None) -> dict | None:
    """Return only recorded, structurally valid attestation fields."""
    if kind not in {"authorization_renewed", "draft_authorised"} or not isinstance(raw, str) or len(raw) > 1024:
        return None
    try:
        detail = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        return None
    if not isinstance(detail, dict) or detail.get("provenance") != "owner_attested_unverified":
        return None
    if kind == "authorization_renewed":
        if set(detail) != {"previous_expiry", "renewed_expiry", "provenance"}:
            return None
        previous, renewed = detail["previous_expiry"], detail["renewed_expiry"]
        if (previous is not None and not _expiry(previous) or not _expiry(renewed)
                or previous is not None and renewed <= previous):
            return None
        return {"previous_expiry": previous, "expiry": renewed, "provenance": "owner_attested_unverified"}
    if (set(detail) != {"new_expiry", "provenance", "scope_unchanged"}
            or detail["scope_unchanged"] is not True or not _expiry(detail["new_expiry"])):
        return None
    return {"previous_expiry": None, "expiry": detail["new_expiry"], "provenance": "owner_attested_unverified"}


def _authorisation_chain(db, assessment_id: str, current: object) -> dict:
    """Compare recorded expiry transitions without treating attestations as proof."""
    rows = db.execute(
        "SELECT kind,substr(detail,1,1025) AS detail FROM security_assessment_events "
        "WHERE assessment_id=? AND kind IN ('draft_authorised','authorization_renewed') "
        "ORDER BY id ASC LIMIT 22", (assessment_id,)
    ).fetchall()
    current_expiry = current if _expiry(current) else None
    if len(rows) > 21:
        return {"status": "unavailable", "events": None, "current_expiry": current_expiry}
    incomplete = current is not None and current_expiry is None
    inconsistent = False
    previous = None
    for index, row in enumerate(rows):
        evidence = _authorisation_evidence(row["kind"], row["detail"])
        if evidence is None:
            incomplete = True
            previous = None
            continue
        if row["kind"] == "draft_authorised":
            if index != 0:
                inconsistent = True
        else:
            # Initial creation does not record its expiry in the event detail.
            if previous is None:
                incomplete = True
            elif evidence["previous_expiry"] != previous:
                inconsistent = True
        previous = evidence["expiry"]
    if previous is not None and previous != current_expiry:
        inconsistent = True
    if not rows and current_expiry is not None:
        incomplete = True
    status = ("inconsistent" if inconsistent else "incomplete" if incomplete else
              "consistent" if rows else "no_recorded_attestation")
    return {"status": status, "events": len(rows), "current_expiry": current_expiry}


def read_assessment_timeline(db, assessment_id: str, body: object) -> dict:
    if not isinstance(body, dict) or set(body) not in (
            {"before", "expected_updated"}, {"before", "expected_updated", "category"},
            {"before", "expected_updated", "category", "authorisation_evidence"}):
        raise ValueError("assessment timeline request is invalid")
    before, updated = body["before"], body["expected_updated"]
    category = body.get("category", "all")
    if not isinstance(category, str) or category not in {"all", *TIMELINE_CATEGORIES}:
        raise ValueError("assessment timeline category is invalid")
    evidence_requested = "authorisation_evidence" in body
    if evidence_requested and (body["authorisation_evidence"] is not True or category != "authorisation"):
        raise ValueError("assessment authorisation evidence request is invalid")
    if (before is not None and (type(before) is not int or not 0 < before < 2**53)
            or type(updated) not in (int, float) or not 0 < updated <= 253402300799 or not math.isfinite(updated)):
        raise ValueError("assessment timeline revision or cursor is invalid")
    row = db.execute("SELECT updated,authorization_expires FROM security_assessments WHERE id=?", (assessment_id,)).fetchone()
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
        "SELECT id,kind,created,CASE WHEN ? THEN substr(detail,1,1025) END AS evidence FROM security_assessment_events WHERE assessment_id=? "
        "AND (? IS NULL OR id < ?) AND (? IS NULL OR kind IN (SELECT value FROM json_each(?))) "
        "ORDER BY id DESC LIMIT ?", (evidence_requested, *parameters)).fetchall()
    events = []
    for event in rows[:PAGE_SIZE]:
        ident, created = event["id"], event["created"]
        if (type(ident) is not int or not 0 < ident < 2**53 or type(created) not in (int, float)
                or not 0 < created <= 253402300799 or not math.isfinite(created)):
            raise ValueError("assessment timeline event is invalid")
        events.append({"id": ident, "created": created, "kind": event["kind"] if event["kind"] in KINDS else "unrecognised"})
    evidence = [{"id": event["id"], "detail": _authorisation_evidence(event["kind"], event["evidence"])}
                for event in rows[:PAGE_SIZE] if event["kind"] in {"authorization_renewed", "draft_authorised"}] if evidence_requested else []
    return {"assessment_id": assessment_id, "updated": updated, "events": events,
            "next_before": events[-1]["id"] if len(rows) > PAGE_SIZE else None,
            "provenance": "saved_activity_not_independent_verification",
            **({"authorisation_evidence": evidence} if evidence_requested else {}),
            **({"authorisation_chain": _authorisation_chain(db, assessment_id, row["authorization_expires"])}
               if evidence_requested else {}),
            **({"category": category} if "category" in body else {})}
