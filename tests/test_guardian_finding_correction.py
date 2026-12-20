"""Synthetic local Guardian correction and provenance tests."""
from concurrent.futures import ThreadPoolExecutor
import json
import time

import pytest

from omnix.security_assessments import validate_create
from omnix.store import Store


def fixture(store):
    assessment = store.create_security_assessment(validate_create({
        "title": "Synthetic assessment", "engagement": "internal", "targets": ["workspace://current"],
        "methods": ["source_review"], "authorization_note": "Synthetic authorisation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))
    finding = store.add_security_finding(assessment["id"], {
        "title": "Original observation", "severity": "low", "target": "workspace://current",
        "source": "Manual review", "summary": "Synthetic summary", "recommendation": "Review locally",
    })
    assessment = store.security_assessment(assessment["id"])
    return assessment, finding


def request(assessment, finding):
    return {"title": "Corrected observation", "severity": finding["severity"], "summary": finding["summary"],
            "recommendation": finding["recommendation"], "expected_updated": finding["updated"],
            "expected_assessment_updated": assessment["updated"], "owner_acknowledged": True}


def test_correction_preserves_prior_record_and_requires_fresh_triage(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        assessment, finding = fixture(store)
        finding = store.transition_security_finding(assessment["id"], finding["id"], "triaged", "open", finding["updated"])
        assessment = store.security_assessment(assessment["id"])
        body = request(assessment, finding)
        saved = store.correct_security_finding(assessment["id"], finding["id"], body)
        assert saved["state"] == "open" and saved["title"] == body["title"]
        assert saved["target"] == finding["target"] and saved["source"] == finding["source"]
        assert saved["updated"] > finding["updated"]
        event = store.db.execute("SELECT detail FROM security_assessment_events WHERE finding_id=? AND kind='finding_metadata_corrected'",
                                 (finding["id"],)).fetchone()
        detail = json.loads(event["detail"])
        assert detail["previous"]["title"] == "Original observation" and detail["previous_state"] == "triaged"
        history = store.security_finding_history(assessment["id"], finding["id"], {"before": None, "expected_updated": saved["updated"]})
        correction = history["events"][0]
        assert correction["kind"] == "finding_metadata_corrected" and correction["changed_fields"] == ["title"]
        assert "previous" not in correction and "Original observation" not in json.dumps(history)
        with pytest.raises(ValueError, match="changed"):
            store.correct_security_finding(assessment["id"], finding["id"], body)
    finally:
        store.db.close()


def test_correction_rejects_unreviewed_unsafe_scope_and_decision_records(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        assessment, finding = fixture(store)
        body = request(assessment, finding)
        for patch in ({"owner_acknowledged": False}, {"target": "workspace://other"}, {"expected_updated": True},
                      {"expected_assessment_updated": 1}, {"summary": "password=example"},
                      {"title": finding["title"]}, {"severity": "unknown"}):
            with pytest.raises(ValueError):
                store.correct_security_finding(assessment["id"], finding["id"], body | patch)
        with store.db:
            store.db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) VALUES (?,?,'finding_remediation_updated','{}',?)",
                             (assessment["id"], finding["id"], time.time()))
        with pytest.raises(ValueError, match="decisions"):
            store.correct_security_finding(assessment["id"], finding["id"], body)
    finally:
        store.db.close()


def test_correction_rejects_nonmanual_and_expired_authorisation(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        assessment, finding = fixture(store)
        body = request(assessment, finding)
        with store.db:
            store.db.execute("UPDATE security_assessment_findings SET source='Imported SARIF; test' WHERE id=?", (finding["id"],))
        with pytest.raises(ValueError, match="manually"):
            store.correct_security_finding(assessment["id"], finding["id"], body)
        with store.db:
            store.db.execute("UPDATE security_assessment_findings SET source='Manual review' WHERE id=?", (finding["id"],))
            store.db.execute("UPDATE security_assessments SET authorization_expires=1 WHERE id=?", (assessment["id"],))
        with pytest.raises(ValueError, match="authorised"):
            store.correct_security_finding(assessment["id"], finding["id"], body)
    finally:
        store.db.close()


def test_concurrent_corrections_are_single_use(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        assessment, finding = fixture(store)
        body = request(assessment, finding)
        def attempt(_):
            try:
                store.correct_security_finding(assessment["id"], finding["id"], body)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(attempt, range(2))) == [False, True]
    finally:
        store.db.close()

def test_legacy_sensitive_metadata_is_not_duplicated_or_returned(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        assessment, finding = fixture(store)
        with store.db:
            store.db.execute("UPDATE security_assessment_findings SET summary=? WHERE id=?", ("password=example", finding["id"]))
        body = request(assessment, finding)
        saved = store.correct_security_finding(assessment["id"], finding["id"], body)
        assert saved["summary"] == finding["summary"]
        detail = json.loads(store.db.execute("SELECT detail FROM security_assessment_events WHERE finding_id=? AND kind='finding_metadata_corrected'",
                                             (finding["id"],)).fetchone()[0])
        assert detail["previous"]["summary"] == "[redacted]"
        assert "password=example" not in json.dumps(store.security_assessment(assessment["id"]))
        timeline = store.security_assessment_timeline(assessment["id"], {"before": None,
            "expected_updated": store.security_assessment(assessment["id"])["updated"], "category": "decisions"})
        assert timeline["events"][0]["kind"] == "finding_metadata_corrected"
    finally:
        store.db.close()
