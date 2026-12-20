import json
from datetime import datetime, timedelta, timezone

import pytest

from omnix.guardian_risk_inspection import inspect_risk_decision
from test_guardian_retest import approved_finding


def test_historical_risk_decisions_are_explicit_scoped_read_only(tmp_path):
    store, aid, finding = approved_finding(tmp_path)
    try:
        today = datetime.now(timezone.utc).date()
        accepted = store.accept_security_risk(aid, finding["id"], {
            "rationale": "Fixture owner accepts the documented residual risk.",
            "review_due_date": (today + timedelta(days=1)).isoformat(), "expected_updated": finding["updated"]})
        first = store.security_finding_history(aid, finding["id"], {
            "before": None, "expected_updated": accepted["updated"]})["events"][0]
        renewed = store.review_accepted_security_risk(aid, finding["id"], {
            "rationale": "Fixture owner reviewed the revised mitigation plan.",
            "review_due_date": (today + timedelta(days=2)).isoformat(), "expected_updated": accepted["updated"],
            "owner_acknowledged": True})
        request = {"expected_updated": renewed["updated"], "event_id": first["id"]}
        before = store.security_assessment(aid)
        result = inspect_risk_decision(store, aid, finding["id"], request)
        assert result["kind"] == "finding_risk_accepted"
        assert result["rationale"] == "Fixture owner accepts the documented residual risk."
        assert result["provenance"] == "owner_attested_unverified"
        assert store.security_assessment(aid) == before
        assert result["rationale"] not in json.dumps(store.security_finding_history(aid, finding["id"], {
            "before": None, "expected_updated": renewed["updated"]}))
        for a, f, body in (("other", finding["id"], request), (aid, "other", request),
                           (aid, finding["id"], request | {"expected_updated": accepted["updated"]}),
                           (aid, finding["id"], request | {"event_id": True}),
                           (aid, finding["id"], request | {"event_id": 999999})):
            with pytest.raises(ValueError):
                inspect_risk_decision(store, a, f, body)
    finally:
        store.db.close()


def test_past_dates_supported_but_sensitive_or_invalid_saved_text_is_withheld(tmp_path):
    store, aid, finding = approved_finding(tmp_path)
    try:
        accepted = store.accept_security_risk(aid, finding["id"], {
            "rationale": "Fixture owner accepts the documented residual risk.",
            "review_due_date": datetime.now(timezone.utc).date().isoformat(), "expected_updated": finding["updated"]})
        event = store.db.execute("SELECT id,detail FROM security_assessment_events WHERE assessment_id=? "
                                 "AND finding_id=? AND kind='finding_risk_accepted'", (aid, finding["id"])).fetchone()
        original = json.loads(event["detail"])
        request = {"expected_updated": accepted["updated"], "event_id": event["id"]}
        for change in ({"rationale": "password=synthetic-value"}, {"rationale": "Contact a@example.test for details"},
                       {"rationale": "Fixture owner\u202ereviewed this risk"}, {"review_due_date": "2020-02-31"}):
            with store.db:
                store.db.execute("UPDATE security_assessment_events SET detail=? WHERE id=?",
                                 (json.dumps(original | change), event["id"]))
            with pytest.raises(ValueError, match="safely displayed"):
                inspect_risk_decision(store, aid, finding["id"], request)
        with store.db:
            store.db.execute("UPDATE security_assessment_events SET detail=? WHERE id=?",
                             (json.dumps(original | {"review_due_date": "2020-01-01"}), event["id"]))
        assert inspect_risk_decision(store, aid, finding["id"], request)["review_due_date"] == "2020-01-01"
    finally:
        store.db.close()
