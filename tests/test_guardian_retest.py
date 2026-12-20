"""Local synthetic assessment retests and stale verification protection."""
import json
import time

import pytest

from omnix.guardian_retest import record_retest, retest_metadata, validate_retest
from omnix.security_assessments import report_markdown, validate_create
from omnix.store import Store


def approved_finding(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    assessment = store.create_security_assessment(validate_create({
        "title": "Synthetic review", "engagement": "internal", "targets": ["workspace://current"],
        "methods": ["source_review"], "authorization_note": "Synthetic authorisation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))
    aid = assessment["id"]
    finding = store.add_security_finding(aid, {
        "title": "Fixture observation", "severity": "low", "target": "workspace://current",
        "source": "Manual review", "summary": "Synthetic observation", "recommendation": "Review locally",
    })
    finding = store.transition_security_finding(aid, finding["id"], "triaged", "open", finding["updated"])
    finding = store.record_security_remediation(aid, finding["id"], {
        "owner": "Fixture team", "due_date": None, "plan": "Synthetic plan",
        "verification_note": "Earlier owner verification", "expected_updated": finding["updated"],
    })
    finding = store.transition_security_finding(aid, finding["id"], "remediation_approved", "triaged", finding["updated"])
    return store, aid, finding


def body(finding):
    return {"expected_updated": finding["updated"], "expected_plan_updated": finding["remediation"]["updated"],
            "outcome": "fail", "method": "Local manual review", "reference": "Fixture ticket",
            "observation": "Synthetic issue remains", "owner_acknowledged": True}


def test_retest_invalidates_previous_fix_and_requires_fresh_note(tmp_path):
    store, aid, finding = approved_finding(tmp_path)
    try:
        request = body(finding)
        revised = record_retest(store, aid, finding["id"], request)
        assert revised["state"] == "remediation_approved"
        assert not revised["remediation"]["verification_current"]
        assert revised["latest_retest"]["outcome"] == "fail"
        with pytest.raises(ValueError, match="changed"):
            record_retest(store, aid, finding["id"], request)
        with pytest.raises(ValueError, match="verification"):
            store.transition_security_finding(aid, finding["id"], "fixed", "remediation_approved", revised["updated"])
        remediation = {"owner": "Fixture team", "due_date": None, "plan": "Synthetic plan",
                       "verification_note": "Earlier owner verification", "expected_updated": revised["updated"]}
        with pytest.raises(ValueError, match="fresh"):
            store.record_security_remediation(aid, finding["id"], remediation)
        page = store.security_finding_history(aid, finding["id"], {"before": None, "expected_updated": revised["updated"]})
        assert page["events"][0]["outcome"] == "fail"
        assert "Synthetic issue remains" not in json.dumps(page)
        report = report_markdown(store.security_report_assessment(aid))
        assert "Latest outcome: fail" in report
        assert "Synthetic issue remains" not in report and "Fixture ticket" not in report
        fresh = store.record_security_remediation(aid, finding["id"], remediation | {"verification_note": "New owner verification"})
        assert fresh["remediation"]["verification_current"]
        with pytest.raises(ValueError, match="passing structured retest"):
            store.transition_security_finding(aid, finding["id"], "fixed", "remediation_approved", fresh["updated"])
        passed = record_retest(store, aid, finding["id"], body(fresh) | {"outcome": "pass", "observation": "Synthetic regression passed"})
        remediation["expected_updated"] = passed["updated"]
        fresh = store.record_security_remediation(aid, finding["id"], remediation | {"verification_note": "Verified after passing retest"})
        fixed = store.transition_security_finding(aid, finding["id"], "fixed", "remediation_approved", fresh["updated"])
        assert fixed["state"] == "fixed"
    finally:
        store.db.close()


def test_retest_rejects_invalid_scope_revisions_and_sensitive_text(tmp_path):
    store, aid, finding = approved_finding(tmp_path)
    try:
        request = body(finding)
        for changes in ({"outcome": "unknown"}, {"owner_acknowledged": False}, {"expected_updated": True},
                        {"method": "password=fixture-secret"}, {"reference": "person@example.com"},
                        {"observation": "bad\ntext"}, {"extra": 1}, {"expected_plan_updated": float("nan")}):
            with pytest.raises(ValueError):
                validate_retest(request | changes)
        with pytest.raises(ValueError, match="revision"):
            record_retest(store, aid, finding["id"], request | {"expected_plan_updated": 1})
        with pytest.raises(ValueError, match="in-scope"):
            record_retest(store, aid, "missing", request)
        with pytest.raises(ValueError):
            retest_metadata('{"outcome":"fail"}')
        result = record_retest(store, aid, finding["id"], request | {"outcome": "inconclusive"})
        assert result["latest_retest"]["outcome"] == "inconclusive"
    finally:
        store.db.close()


def test_passing_retest_is_inspectable_but_does_not_verify_or_close(tmp_path):
    from omnix.guardian_retest_inspection import inspect_retest

    store, aid, finding = approved_finding(tmp_path)
    try:
        failed = record_retest(store, aid, finding["id"], body(finding))
        passed = record_retest(store, aid, finding["id"], body(failed) | {
            "outcome": "pass", "observation": "Synthetic regression passed"})
        assert passed["state"] == "remediation_approved"
        assert passed["latest_retest"]["outcome"] == "pass"
        assert not passed["remediation"]["verification_current"]
        with pytest.raises(ValueError, match="verification"):
            store.transition_security_finding(aid, finding["id"], "fixed", "remediation_approved", passed["updated"])
        history = store.security_finding_history(aid, finding["id"], {"before": None, "expected_updated": passed["updated"]})
        event = history["events"][0]
        assert event["outcome"] == "pass"
        assert "Synthetic regression passed" not in json.dumps(history)
        inspection = inspect_retest(store, aid, finding["id"], {"expected_updated": passed["updated"], "event_id": event["id"]})
        assert inspection["outcome"] == "pass" and inspection["observation"] == "Synthetic regression passed"
        report = report_markdown(store.security_report_assessment(aid))
        assert "Latest outcome: pass" in report
        assert "Synthetic regression passed" not in report
        remediation = {"owner": "Fixture team", "due_date": None, "plan": "Synthetic plan",
                       "verification_note": "New owner verification", "expected_updated": passed["updated"]}
        fresh = store.record_security_remediation(aid, finding["id"], remediation)
        assert fresh["remediation"]["verification_current"]
        assert store.transition_security_finding(aid, finding["id"], "fixed", "remediation_approved", fresh["updated"])["state"] == "fixed"
    finally:
        store.db.close()


@pytest.mark.parametrize("outcome", ["fail", "inconclusive"])
def test_nonpassing_retest_cannot_be_overridden_by_a_note(tmp_path, outcome):
    store, aid, finding = approved_finding(tmp_path)
    try:
        retested = record_retest(store, aid, finding["id"], body(finding) | {"outcome": outcome})
        fresh = store.record_security_remediation(aid, finding["id"], {
            "owner": "Fixture team", "due_date": None, "plan": "Synthetic plan",
            "verification_note": "New owner verification", "expected_updated": retested["updated"],
        })
        with pytest.raises(ValueError, match="passing structured retest"):
            store.transition_security_finding(aid, finding["id"], "fixed", "remediation_approved", fresh["updated"])
    finally:
        store.db.close()


def test_passing_retest_must_follow_current_plan_approval(tmp_path):
    store, aid, finding = approved_finding(tmp_path)
    try:
        passed = record_retest(store, aid, finding["id"], body(finding) | {"outcome": "pass"})
        triaged = store.transition_security_finding(aid, finding["id"], "triaged", "remediation_approved", passed["updated"])
        approved = store.transition_security_finding(aid, finding["id"], "remediation_approved", "triaged", triaged["updated"])
        assert approved["latest_retest"]["after_plan_approval"] is False
        fresh = store.record_security_remediation(aid, finding["id"], {
            "owner": "Fixture team", "due_date": None, "plan": "Synthetic plan",
            "verification_note": "New owner verification", "expected_updated": approved["updated"],
        })
        with pytest.raises(ValueError, match="passing structured retest"):
            store.transition_security_finding(aid, finding["id"], "fixed", "remediation_approved", fresh["updated"])
    finally:
        store.db.close()
