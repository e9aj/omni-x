"""Local synthetic carry-forward scope, revision and provenance checks."""
from concurrent.futures import ThreadPoolExecutor
import time

import pytest

from omnix.security_assessments import validate_create
from omnix.store import Store


def assessment(store, target="workspace://current"):
    return store.create_security_assessment(validate_create({
        "title": "Synthetic assessment", "engagement": "internal", "targets": [target],
        "methods": ["source_review"], "authorization_note": "Synthetic authorisation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))


def fixture(store):
    source = assessment(store)
    finding = store.add_security_finding(source["id"], {
        "title": "Synthetic observation", "severity": "low", "target": "workspace://current",
        "source": "Manual review", "summary": "Synthetic summary", "recommendation": "Review locally",
    })
    finding = store.transition_security_finding(source["id"], finding["id"], "triaged", "open", finding["updated"])
    source = store.security_assessment(source["id"])
    destination = assessment(store)
    body = {"source_assessment_id": source["id"], "source_finding_id": finding["id"],
            "expected_source_updated": source["updated"], "expected_finding_updated": finding["updated"],
            "expected_destination_updated": destination["updated"], "title": "Reviewed observation", "severity": "low",
            "summary": "Redacted summary", "recommendation": "Review locally", "owner_acknowledged": True}
    return source, finding, destination, body


def test_carry_forward_creates_open_record_without_inherited_decisions(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        source, finding, destination, body = fixture(store)
        result = store.carry_forward_security_finding(destination["id"], body)
        saved = store.security_assessment(destination["id"])["findings"][0]
        assert saved["id"] == result["id"] and saved["state"] == "open"
        assert saved["target"] == finding["target"] and saved["source"] == f'Carry-forward {finding["id"]}'
        assert saved["remediation"] is None and saved["risk_acceptance"] is None
        assert store.security_assessment(source["id"])["findings"][0]["state"] == "triaged"
        fresh = store.security_assessment(destination["id"])
        with pytest.raises(ValueError, match="already carried"):
            store.carry_forward_security_finding(destination["id"], body | {"expected_destination_updated": fresh["updated"]})
        with pytest.raises(ValueError, match="reserved"):
            store.add_security_finding(destination["id"], {"title": "Fake", "severity": "low", "target": finding["target"],
                "source": saved["source"], "summary": "Synthetic", "recommendation": "Review"})
    finally:
        store.db.close()


def test_carry_forward_rejects_stale_scope_unsafe_text_and_unreviewed_requests(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        _, _, destination, body = fixture(store)
        for patch in ({"owner_acknowledged": False}, {"expected_source_updated": 1}, {"expected_finding_updated": 1},
                      {"expected_destination_updated": 1}, {"summary": "password=example"}, {"target": "other"}):
            with pytest.raises(ValueError):
                store.carry_forward_security_finding(destination["id"], body | patch)
        other = assessment(store, "https://example.org/")
        with pytest.raises(ValueError, match="outside"):
            store.carry_forward_security_finding(other["id"], body | {"expected_destination_updated": other["updated"]})
        assert not store.security_assessment(destination["id"])["findings"]
    finally:
        store.db.close()


def test_concurrent_carry_forward_does_not_duplicate(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        _, _, destination, body = fixture(store)
        def attempt(_):
            try:
                store.carry_forward_security_finding(destination["id"], body)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(attempt, range(2))) == [False, True]
        assert len(store.security_assessment(destination["id"])["findings"]) == 1
    finally:
        store.db.close()
