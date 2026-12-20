"""Read-only saved retest inspection on disposable synthetic findings."""
import json

import pytest

from omnix.guardian_retest import record_retest
from omnix.guardian_retest_inspection import inspect_retest
from test_guardian_retest import approved_finding, body


def test_older_observation_is_exact_scoped_and_does_not_change_finding(tmp_path):
    store, assessment, finding = approved_finding(tmp_path)
    try:
        first = record_retest(store, assessment, finding["id"], body(finding))
        event_id = store.security_finding_history(assessment, finding["id"], {
            "before": None, "expected_updated": first["updated"]})["events"][0]["id"]
        second = record_retest(store, assessment, finding["id"], body(first) | {
            "outcome": "inconclusive", "observation": "Second synthetic observation"})
        request = {"expected_updated": second["updated"], "event_id": event_id}
        previous = store.security_assessment(assessment)
        result = inspect_retest(store, assessment, finding["id"], request)
        assert result["outcome"] == "fail" and result["observation"] == "Synthetic issue remains"
        assert result["provenance"] == "owner_attested_unverified"
        assert store.security_assessment(assessment) == previous
        for a, f, req in (("other", finding["id"], request), (assessment, "other", request),
                          (assessment, finding["id"], request | {"expected_updated": first["updated"]}),
                          (assessment, finding["id"], request | {"event_id": True}),
                          (assessment, finding["id"], request | {"event_id": 999999})):
            with pytest.raises(ValueError):
                inspect_retest(store, a, f, req)
        assert "Synthetic issue remains" not in json.dumps(store.security_finding_history(
            assessment, finding["id"], {"before": None, "expected_updated": second["updated"]}))
    finally:
        store.db.close()


def test_malformed_or_sensitive_saved_observations_are_withheld(tmp_path):
    store, assessment, finding = approved_finding(tmp_path)
    try:
        updated = record_retest(store, assessment, finding["id"], body(finding))
        event = store.db.execute("SELECT id,detail FROM security_assessment_events WHERE assessment_id=? "
                                 "AND finding_id=? AND kind='finding_retest_recorded'",
                                 (assessment, finding["id"])).fetchone()
        detail = json.loads(event["detail"])
        for replacement in (detail | {"observation": "password=synthetic"}, detail | {"reference": "a@example.test"},
                            detail | {"provenance": "verified"}, detail | {"outcome": "unknown"}):
            with store.db:
                store.db.execute("UPDATE security_assessment_events SET detail=? WHERE id=?",
                                 (json.dumps(replacement), event["id"]))
            with pytest.raises(ValueError, match="safely displayed"):
                inspect_retest(store, assessment, finding["id"], {
                    "expected_updated": updated["updated"], "event_id": event["id"]})
    finally:
        store.db.close()
