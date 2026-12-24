"""Saved activity coverage uses synthetic local records only."""
import json
import time

import pytest

from omnix.guardian_scope_coverage import assessment_scope_coverage
from omnix.security_assessments import review_python_source, validate_create
from omnix.store import Store


def test_scope_inventory_distinguishes_saved_activity_from_permission_and_manual_findings(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    assessment = store.create_security_assessment(validate_create({
        "title": "Synthetic scope review", "engagement": "internal",
        "targets": ["workspace://current"], "methods": ["source_review", "secret_review", "dependency_review"],
        "authorization_note": "Synthetic approval", "authorization_expires": time.time() + 3600,
        "authorization_attested": True,
    }))
    (tmp_path / "fixture.py").write_text("value = 1\n", encoding="utf-8")
    review = review_python_source(tmp_path, "fixture.py")
    store.record_security_source_review(assessment["id"], review)
    store.add_security_finding(assessment["id"], {
        "title": "Manual candidate", "severity": "low", "target": "workspace://current",
        "source": "Manual review", "summary": "Synthetic observation", "recommendation": "Review locally",
    })
    saved = store.security_report_assessment(assessment["id"])
    result = assessment_scope_coverage(saved)
    assert [(r["method"], r["recorded"]) for r in result["rows"]] == [
        ("source_review", 1), ("secret_review", 0), ("dependency_review", 0)]
    assert "fixture.py" not in json.dumps(result) and "Manual candidate" not in json.dumps(result)
    assert store.security_report_assessment(assessment["id"]) == saved
    store.db.close()


def test_scope_inventory_rejects_truncated_or_out_of_scope_history(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    assessment = store.create_security_assessment(validate_create({
        "title": "Synthetic scope review", "engagement": "internal",
        "targets": ["workspace://current"], "methods": ["source_review"],
        "authorization_note": "", "authorization_expires": None, "authorization_attested": False,
    }))
    saved = store.security_report_assessment(assessment["id"])
    with pytest.raises(ValueError, match="provenance"):
        assessment_scope_coverage(saved | {"report_events_truncated": ["source_review_completed"]})
    forged = {"kind": "secret_review_completed", "detail": json.dumps({
        "rule_set": "omnix-python-secret-candidates-v1", "sha256": "a" * 64})}
    with pytest.raises(ValueError, match="outside"):
        assessment_scope_coverage(saved | {"report_events": [forged]})
    store.db.close()


def test_imports_are_unverified_and_legacy_omissions_are_partial(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    assessment = store.create_security_assessment(validate_create({
        "title": "Synthetic report review", "engagement": "authorised_test",
        "targets": ["https://example.org"], "methods": ["report_import", "website_passive"],
        "authorization_note": "Synthetic approval", "authorization_expires": time.time() + 3600,
        "authorization_attested": True,
    }))
    saved = store.security_report_assessment(assessment["id"])
    event = {"kind": "sarif_imported", "detail": json.dumps({
        "target": "https://example.org", "sha256": "a" * 64, "results_seen": 3,
        "findings_imported": 2, "provenance": "unverified",
    })}
    coverage = assessment_scope_coverage(saved | {"report_events": [event]})
    rows = coverage["rows"]
    assert rows[0] == {"target": "https://example.org", "method": "report_import", "recorded": 1,
                       "partial": 1, "unverified_imports": 1}
    assert rows[1]["recorded"] == 0
    assert coverage["partial_reasons"] == [{"target": "https://example.org", "method": "report_import",
                                           "reason": "import_omissions", "records": 1}]
    store.db.close()
