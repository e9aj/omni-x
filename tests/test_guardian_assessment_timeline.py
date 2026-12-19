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
