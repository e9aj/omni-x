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


def test_retest_requires_current_authorisation_and_uninterrupted_plan_approval(tmp_path):
    store, aid, finding = approved_finding(tmp_path)
    try:
        with store.db:
            store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, aid))
        with pytest.raises(ValueError):
            record_retest(store, aid, finding["id"], body(finding))
        with store.db:
            store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() + 3600, aid))
            event = store.db.execute("SELECT detail FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
                "AND kind='finding_remediation_updated' ORDER BY id DESC LIMIT 1", (aid, finding["id"])).fetchone()
            original = json.loads(event["detail"])
            for plan in ("Changed synthetic plan", original["plan"]):
                store.db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) "
                    "VALUES (?,?,'finding_remediation_updated',?,?)", (aid, finding["id"], json.dumps(original | {"plan": plan}), time.time()))
            stamp = store.db.execute("SELECT created FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
                "AND kind='finding_remediation_updated' ORDER BY id DESC LIMIT 1", (aid, finding["id"])).fetchone()[0]
        with pytest.raises(ValueError, match="approval must be renewed"):
            record_retest(store, aid, finding["id"], body(finding) | {"expected_plan_updated": stamp})
        assert not store.security_assessment(aid)["findings"][0].get("latest_retest")
    finally:
        store.db.close()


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

def test_worklist_routes_changed_plans_and_nonpassing_or_stale_retests(tmp_path):
    from omnix.security_assessments import remediation_worklist

    store, aid, finding = approved_finding(tmp_path)
    try:
        def action():
            return remediation_worklist(store.security_assessment(aid))["items"][0]["next_action"]

        def save_plan(current, plan, note=None):
            note = note or f"New owner verification {current['updated']}"
            return store.record_security_remediation(aid, current["id"], {
                "owner": "Fixture team", "due_date": None, "plan": plan,
                "verification_note": note, "expected_updated": current["updated"],
            })

        assert finding["remediation"]["approval_current"]
        failed = record_retest(store, aid, finding["id"], body(finding))
        fresh_note = save_plan(failed, "Synthetic plan")
        assert action() == "review_retest"
        passed = record_retest(store, aid, finding["id"], body(fresh_note) | {"outcome": "pass"})
        verified = save_plan(passed, "Synthetic plan")
        assert action() == "review_fix"
        # Simulate an older installation with a plan edit after approval.
        # The current write API already blocks such edits.
        def legacy_plan(current, plan):
            with store.db:
                event = store.db.execute("SELECT detail FROM security_assessment_events WHERE assessment_id=? "
                    "AND finding_id=? AND kind='finding_remediation_updated' ORDER BY id DESC LIMIT 1",
                    (aid, finding["id"])).fetchone()
                detail = json.loads(event["detail"]) | {"plan": plan}
                stamp = current["updated"] + 1
                store.db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) "
                    "VALUES (?,?,'finding_remediation_updated',?,?)", (aid, finding["id"], json.dumps(detail), stamp))
                store.db.execute("UPDATE security_assessment_findings SET updated=? WHERE id=?", (stamp, finding["id"]))
                store.db.execute("UPDATE security_assessments SET updated=? WHERE id=?", (stamp, aid))
            return store.security_assessment(aid)["findings"][0]
        changed = legacy_plan(verified, "Changed synthetic plan")
        assert not changed["remediation"]["approval_current"]
        assert action() == "review_approval"
        reverted = legacy_plan(changed, "Synthetic plan")
        assert not reverted["remediation"]["approval_current"]
        assert action() == "review_approval"
        with pytest.raises(ValueError, match="plan changed"):
            store.transition_security_finding(aid, finding["id"], "fixed", "remediation_approved", reverted["updated"])
        triaged = store.transition_security_finding(aid, finding["id"], "triaged", "remediation_approved", reverted["updated"])
        approved = store.transition_security_finding(aid, finding["id"], "remediation_approved", "triaged", triaged["updated"])
        assert approved["remediation"]["approval_current"]
        assert action() == "review_retest"
        retested = record_retest(store, aid, finding["id"], body(approved) | {"outcome": "pass"})
        assert action() == "record_verification"
        save_plan(retested, "Synthetic plan")
        assert action() == "review_fix"
    finally:
        store.db.close()
