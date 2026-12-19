"""Synthetic, local-only Guardian finding history review."""
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from omnix.guardian_finding_history import finding_history_event
from omnix.security_assessments import validate_create
from omnix.store import Store


def setup_finding(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    assessment = store.create_security_assessment(validate_create({
        "title": "Synthetic review", "engagement": "internal", "targets": ["workspace://current"],
        "methods": ["source_review"], "authorization_note": "Synthetic authorisation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))
    finding = store.add_security_finding(assessment["id"], {
        "title": "Fixture observation", "severity": "low", "target": "workspace://current",
        "source": "Manual review", "summary": "Synthetic private summary", "recommendation": "Review locally",
    })
    return store, assessment["id"], finding


def test_real_decisions_are_projected_without_owner_text(tmp_path):
    store, aid, finding = setup_finding(tmp_path)
    due = (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()
    finding = store.transition_security_finding(aid, finding["id"], "triaged", "open", finding["updated"])
    finding = store.record_security_remediation(aid, finding["id"], {
        "owner": "Synthetic team", "due_date": "2030-01-01", "plan": "Private plan text",
        "verification_note": "Private verification text", "expected_updated": finding["updated"],
    })
    finding = store.accept_security_risk(aid, finding["id"], {
        "rationale": "Synthetic owner rationale for review", "review_due_date": due,
        "expected_updated": finding["updated"],
    })
    finding = store.transition_security_finding(aid, finding["id"], "triaged", "accepted", finding["updated"],
                                               "risk_reassessment", "Synthetic owner reason for reopening.")
    before = store.db.total_changes
    page = store.security_finding_history(aid, finding["id"], {"before": None, "expected_updated": finding["updated"]})
    assert store.db.total_changes == before
    assert [event["kind"] for event in page["events"]] == [
        "finding_reopened", "finding_state_changed", "finding_risk_accepted",
        "finding_remediation_updated", "finding_state_changed", "finding_recorded"]
    assert page["events"][0]["cause"] == "risk_reassessment"
    assert page["events"][3]["verification_note_recorded"] is True
    assert "Private" not in json.dumps(page) and "Synthetic owner" not in json.dumps(page)
    assert page["next_before"] is None
    store.db.close()


def test_paging_is_revision_bound_and_cannot_cross_findings(tmp_path):
    store, aid, finding = setup_finding(tmp_path)
    other = store.add_security_finding(aid, {
        "title": "Other observation", "severity": "low", "target": "workspace://current",
        "source": "Manual review", "summary": "Synthetic observation", "recommendation": "Review locally",
    })
    with store.db:
        for _ in range(30):
            store.db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) VALUES (?,?,'finding_state_changed',?,?)",
                             (aid, finding["id"], "Finding state changed to triaged", time.time()))
    request = {"before": None, "expected_updated": finding["updated"]}
    first = store.security_finding_history(aid, finding["id"], request)
    assert len(first["events"]) == 25 and first["next_before"] == first["events"][-1]["id"]
    second = store.security_finding_history(aid, finding["id"], request | {"before": first["next_before"]})
    assert len(second["events"]) == 6 and second["next_before"] is None
    other_page = store.security_finding_history(aid, other["id"], request | {"expected_updated": other["updated"]})
    with pytest.raises(ValueError, match="cursor"):
        store.security_finding_history(aid, finding["id"], request | {"before": other_page["events"][0]["id"]})
    with pytest.raises(ValueError, match="changed"):
        store.security_finding_history(aid, finding["id"], request | {"expected_updated": finding["updated"] + 1})
    for invalid in ({"before": True, "expected_updated": finding["updated"]}, request | {"extra": 1}):
        with pytest.raises(ValueError):
            store.security_finding_history(aid, finding["id"], invalid)
    store.db.close()


def test_corrupt_history_fails_closed():
    row = {"id": 1, "created": 1, "kind": "finding_reopened", "detail": '{"from_state":[],"cause":"other"}'}
    with pytest.raises(ValueError):
        finding_history_event(row)
    with pytest.raises(ValueError):
        finding_history_event(row | {"kind": "finding_state_changed", "detail": "private text"})
