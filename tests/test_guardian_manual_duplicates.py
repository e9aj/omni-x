"""Synthetic, local-only checks for duplicate manual Guardian findings."""
from concurrent.futures import ThreadPoolExecutor
import time

import pytest

from omnix.security_assessments import validate_create
from omnix.store import Store


def create_assessment(store):
    return store.create_security_assessment(validate_create({
        "title": "Synthetic assessment", "engagement": "internal", "targets": ["workspace://current"],
        "methods": ["source_review"], "authorization_note": "Synthetic authorisation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))


def draft():
    return {"title": "Synthetic observation", "severity": "low", "target": "workspace://current",
            "source": "Manual review", "summary": "Synthetic summary", "recommendation": "Review locally"}


def test_duplicate_is_rejected_but_distinct_and_other_assessments_are_allowed(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        first, second = create_assessment(store), create_assessment(store)
        saved = store.add_security_finding(first["id"], draft())
        with pytest.raises(ValueError, match="identical saved finding"):
            store.add_security_finding(first["id"], draft() | {"title": "  Synthetic observation  "})
        assert len(store.security_assessment(first["id"])["findings"]) == 1
        assert store.add_security_finding(first["id"], draft() | {"summary": "Different observation"})["id"] != saved["id"]
        assert store.add_security_finding(second["id"], draft())["id"] != saved["id"]
    finally:
        store.db.close()


def test_duplicate_check_serialises_separate_connections(tmp_path):
    path = tmp_path / "fixture.sqlite3"
    store = Store(path)
    assessment = create_assessment(store)
    store.db.close()

    def attempt(_):
        connection = Store(path)
        try:
            connection.add_security_finding(assessment["id"], draft())
            return True
        except ValueError as exc:
            assert "identical saved finding" in str(exc)
            return False
        finally:
            connection.db.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(attempt, range(2))) == [False, True]
