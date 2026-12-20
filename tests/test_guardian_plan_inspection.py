import json

import pytest

from omnix.guardian_plan_inspection import inspect_plan_revision
from test_guardian_retest import approved_finding


def test_inspect_exact_saved_plan_and_approval_without_mutation(tmp_path):
    store, aid, finding = approved_finding(tmp_path)
    try:
        first = store.security_finding_history(aid, finding["id"], {
            "before": None, "expected_updated": finding["updated"]})["events"]
        original = next(e for e in first if e["kind"] == "finding_remediation_updated")
        triaged = store.transition_security_finding(aid, finding["id"], "triaged", "remediation_approved", finding["updated"])
        revised = store.record_security_remediation(aid, finding["id"], {
            "owner": "Fixture team", "due_date": "2030-02-01", "plan": "Revised synthetic plan",
            "verification_note": "", "due_change_reason": "The fixture review needs a revised date.",
            "expected_updated": triaged["updated"]})
        latest = store.security_finding_history(aid, finding["id"], {
            "before": None, "expected_updated": revised["updated"]})["events"][0]
        before = store.security_assessment(aid)
        request = {"expected_updated": revised["updated"], "event_id": original["id"]}
        old = inspect_plan_revision(store, aid, finding["id"], request)
        new = inspect_plan_revision(store, aid, finding["id"], request | {"event_id": latest["id"]})
        assert old["plan"] == "Synthetic plan" and old["approval_event_id"] is not None
        assert new["plan"] == "Revised synthetic plan" and new["approval_event_id"] is None
        assert new["due_change_reason"] == "The fixture review needs a revised date."
        assert store.security_assessment(aid) == before
        assert "Synthetic plan" not in json.dumps(first)
        for a, f, body in (("other", finding["id"], request), (aid, "other", request),
                           (aid, finding["id"], request | {"expected_updated": finding["updated"]}),
                           (aid, finding["id"], request | {"event_id": True}),
                           (aid, finding["id"], request | {"event_id": first[0]["id"]})):
            with pytest.raises(ValueError):
                inspect_plan_revision(store, a, f, body)
    finally:
        store.db.close()


def test_sensitive_or_malformed_saved_plans_are_withheld(tmp_path):
    store, aid, finding = approved_finding(tmp_path)
    try:
        event = store.db.execute("SELECT id,detail FROM security_assessment_events WHERE assessment_id=? "
                                 "AND finding_id=? AND kind='finding_remediation_updated'", (aid, finding["id"])).fetchone()
        detail = json.loads(event["detail"])
        for changed in ({"plan": "password=synthetic"}, {"owner": "person@example.test"},
                        {"verification_note": "unsafe\u202etext"}, {"due_date": "2030-02-31"},
                        {"extra": "unexpected"}):
            with store.db:
                store.db.execute("UPDATE security_assessment_events SET detail=? WHERE id=?",
                                 (json.dumps(detail | changed), event["id"]))
            with pytest.raises(ValueError, match="safely displayed"):
                inspect_plan_revision(store, aid, finding["id"], {"expected_updated": finding["updated"], "event_id": event["id"]})
    finally:
        store.db.close()
