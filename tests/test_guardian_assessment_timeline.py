import json
import time

import pytest

from omnix.security_assessments import validate_create
from omnix.store import Store


def create_assessment(store):
    return store.create_security_assessment(validate_create({
        "title": "Synthetic timeline", "engagement": "internal", "targets": ["workspace://current"],
        "methods": ["source_review"], "authorization_note": "Private synthetic note",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))


def test_timeline_is_bounded_redacted_and_revision_bound(tmp_path):
    store = Store(tmp_path / "timeline.sqlite3")
    first, other = create_assessment(store), create_assessment(store)
    with store.db:
        for _ in range(30):
            store.db.execute(
                "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'source_review_completed',?,?)",
                (first["id"], "Private source and credential text", time.time()))
    request = {"before": None, "expected_updated": first["updated"]}
    changes = store.db.total_changes
    page = store.security_assessment_timeline(first["id"], request)
    assert len(page["events"]) == 25 and page["next_before"] == page["events"][-1]["id"]
    older = store.security_assessment_timeline(first["id"], request | {"before": page["next_before"]})
    assert len(older["events"]) == 6 and older["next_before"] is None
    assert all(set(event) == {"id", "kind", "created"} for event in page["events"])
    assert "Private" not in json.dumps(page) and store.db.total_changes == changes
    other_page = store.security_assessment_timeline(other["id"], {"before": None, "expected_updated": other["updated"]})
    with pytest.raises(ValueError, match="cursor"):
        store.security_assessment_timeline(first["id"], request | {"before": other_page["events"][0]["id"]})
    with pytest.raises(ValueError, match="changed"):
        store.security_assessment_timeline(first["id"], request | {"expected_updated": first["updated"] + 1})
    for invalid in (request | {"before": True}, request | {"extra": 1}, request | {"expected_updated": float("nan")},
                    request | {"expected_updated": 10**400}):
        with pytest.raises(ValueError):
            store.security_assessment_timeline(first["id"], invalid)
    store.db.close()


def test_unknown_event_kind_does_not_leak(tmp_path):
    store = Store(tmp_path / "unknown.sqlite3")
    assessment = create_assessment(store)
    with store.db:
        store.db.execute("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,?,?,?)",
                         (assessment["id"], "private unknown kind", "private detail", time.time()))
    page = store.security_assessment_timeline(assessment["id"], {"before": None, "expected_updated": assessment["updated"]})
    assert page["events"][0]["kind"] == "unrecognised"
    assert "private" not in json.dumps(page).lower()
    store.db.close()


def test_category_filters_before_pagination_and_binds_cursor(tmp_path):
    store = Store(tmp_path / "categories.sqlite3")
    assessment = create_assessment(store)
    with store.db:
        for _ in range(30):
            for kind in ("source_review_completed", "finding_state_changed", "state_changed"):
                store.db.execute(
                    "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,?,?,?)",
                    (assessment["id"], kind, "Private synthetic text", time.time()))
    request = {"before": None, "expected_updated": assessment["updated"], "category": "reviews"}
    changes = store.db.total_changes
    first = store.security_assessment_timeline(assessment["id"], request)
    assert first["category"] == "reviews" and len(first["events"]) == 25
    assert {event["kind"] for event in first["events"]} == {"source_review_completed"}
    second = store.security_assessment_timeline(assessment["id"], request | {"before": first["next_before"]})
    assert len(second["events"]) == 5 and second["next_before"] is None
    decisions = store.security_assessment_timeline(assessment["id"], request | {"category": "decisions"})
    assert {event["kind"] for event in decisions["events"]} == {"finding_state_changed"}
    with pytest.raises(ValueError, match="cursor"):
        store.security_assessment_timeline(assessment["id"], request | {"before": decisions["next_before"]})
    for category in ("unknown", None, [], True):
        with pytest.raises(ValueError, match="category"):
            store.security_assessment_timeline(assessment["id"], request | {"category": category})
    assert "Private" not in json.dumps(first) and store.db.total_changes == changes
    store.db.close()


def test_authorisation_evidence_is_opt_in_redacted_and_revision_bound(tmp_path):
    store = Store(tmp_path / "authorisation.sqlite3")
    assessment = create_assessment(store)
    expiry = assessment["authorization_expires"] + 3600
    renewal = {
        "expected_updated": assessment["updated"], "expected_state": assessment["state"],
        "expected_engagement": assessment["engagement"], "expected_targets": assessment["targets"],
        "expected_methods": assessment["methods"], "authorization_note": "Private synthetic reference",
        "authorization_expires": expiry, "owner_acknowledged": True,
    }
    renewed = store.renew_security_authorization(assessment["id"], renewal)
    request = {"before": None, "expected_updated": renewed["updated"], "category": "authorisation"}
    changes = store.db.total_changes
    ordinary = store.security_assessment_timeline(assessment["id"], request)
    assert "authorisation_evidence" not in ordinary
    page = store.security_assessment_timeline(assessment["id"], request | {"authorisation_evidence": True})
    assert page["events"] == ordinary["events"]
    assert page["authorisation_evidence"] == [{
        "id": page["events"][0]["id"], "detail": {
            "previous_expiry": assessment["authorization_expires"], "expiry": expiry,
            "provenance": "owner_attested_unverified",
        },
    }]
    assert page["authorisation_chain"] == {"status": "incomplete", "events": 1, "current_expiry": expiry}
    assert "Private" not in json.dumps(page) and "workspace://" not in json.dumps(page)
    assert store.db.total_changes == changes
    with pytest.raises(ValueError, match="changed"):
        store.security_assessment_timeline(assessment["id"], request | {
            "expected_updated": assessment["updated"], "authorisation_evidence": True})
    for change in ({"authorisation_evidence": False}, {"authorisation_evidence": 1},
                   {"category": "reviews", "authorisation_evidence": True}):
        with pytest.raises(ValueError, match="evidence"):
            store.security_assessment_timeline(assessment["id"], request | change)
    store.db.close()


def test_expiry_chain_checks_links_current_value_and_bounds(tmp_path):
    store = Store(tmp_path / "chain.sqlite3")
    assessment = create_assessment(store)
    ident = assessment["id"]
    start = assessment["authorization_expires"] - 20
    middle = assessment["authorization_expires"] - 10
    end = assessment["authorization_expires"]
    request = {"before": None, "expected_updated": assessment["updated"], "category": "authorisation",
               "authorisation_evidence": True}

    def record(kind, detail):
        store.db.execute("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,?,?,?)",
                         (ident, kind, json.dumps(detail), time.time()))

    with store.db:
        record("draft_authorised", {"new_expiry": start, "scope_unchanged": True, "provenance": "owner_attested_unverified"})
        record("authorization_renewed", {"previous_expiry": start, "renewed_expiry": middle, "provenance": "owner_attested_unverified"})
        record("authorization_renewed", {"previous_expiry": middle, "renewed_expiry": end, "provenance": "owner_attested_unverified"})
    read = lambda: store.security_assessment_timeline(ident, request)["authorisation_chain"]
    assert read() == {"status": "consistent", "events": 3, "current_expiry": end}
    with store.db:
        record("authorization_renewed", {"previous_expiry": start, "renewed_expiry": end + 10, "provenance": "owner_attested_unverified"})
    assert read()["status"] == "inconsistent"
    with store.db:
        for _ in range(18):
            record("authorization_renewed", {})
    assert read() == {"status": "unavailable", "events": None, "current_expiry": end}
    store.db.close()


def test_authorisation_evidence_rejects_malformed_or_untrusted_detail(tmp_path):
    store = Store(tmp_path / "malformed.sqlite3")
    assessment = create_assessment(store)
    valid = {"new_expiry": time.time() + 3600, "provenance": "owner_attested_unverified", "scope_unchanged": True}
    details = [json.dumps(valid), "Private synthetic text", json.dumps(valid | {"extra": "Private"}),
               json.dumps(valid | {"new_expiry": True}), json.dumps(valid | {"scope_unchanged": False}),
               "x" * 2000, json.dumps(valid | {"provenance": "verified"})]
    with store.db:
        for detail in details:
            store.db.execute("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'draft_authorised',?,?)",
                             (assessment["id"], detail, time.time()))
    page = store.security_assessment_timeline(assessment["id"], {
        "before": None, "expected_updated": assessment["updated"], "category": "authorisation",
        "authorisation_evidence": True})
    assert all(entry["detail"] is None for entry in page["authorisation_evidence"][:-1])
    assert page["authorisation_evidence"][-1]["detail"]["expiry"] == valid["new_expiry"]
    assert "Private" not in json.dumps(page)
    store.db.close()
