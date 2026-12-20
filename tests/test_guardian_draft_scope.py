"""A reviewed scope copy creates only an unprivileged local draft."""
from concurrent.futures import ThreadPoolExecutor
import time

import pytest

from omnix.security_assessments import validate_create
from omnix.store import Store


def source_assessment(store):
    return store.create_security_assessment(validate_create({
        "title": "Synthetic assessment", "engagement": "internal", "targets": ["workspace://current"],
        "methods": ["source_review", "dependency_review"], "authorization_note": "Synthetic owner attestation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))


def request(source):
    return {"action": "preview", "expected_updated": source["updated"], "title": "Follow-up draft",
            "targets": source["targets"], "methods": ["dependency_review"]}


def creation(store, source):
    body = request(source)
    preview = store.review_security_draft_scope(source["id"], body)
    return body | {"action": "create", "review_sha256": preview["review_sha256"], "owner_acknowledged": True}


def test_reviewed_copy_is_draft_only_and_requires_separate_authorisation(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("no network access is permitted")
    monkeypatch.setattr("socket.create_connection", no_network)
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        source = source_assessment(store)
        store.add_security_finding(source["id"], {"title": "Synthetic finding", "severity": "low", "target": "workspace://current",
            "source": "Manual review", "summary": "Synthetic summary", "recommendation": "Review locally"})
        source = store.security_assessment(source["id"])
        before = store.db.execute("SELECT COUNT(*) FROM security_assessments").fetchone()[0]
        preview = store.review_security_draft_scope(source["id"], request(source))
        assert preview["review"]["state"] == "draft" and preview["review"]["authorization_expires"] is None
        assert store.db.execute("SELECT COUNT(*) FROM security_assessments").fetchone()[0] == before
        body = request(source) | {"action": "create", "review_sha256": preview["review_sha256"], "owner_acknowledged": True}
        result = store.review_security_draft_scope(source["id"], body)
        draft = store.security_assessment(result["id"])
        assert draft["state"] == "draft" and draft["authorization_expires"] is None
        assert draft["targets"] == source["targets"] and draft["methods"] == ["dependency_review"]
        assert draft["findings"] == [] and source == store.security_assessment(source["id"])
        assert [event["kind"] for event in draft["events"]] == ["created", "draft_scope_copied"]
        with pytest.raises(ValueError, match="already created"):
            store.review_security_draft_scope(source["id"], body)
        authorised = store.authorise_draft_security_assessment(draft["id"], {
            "expected_updated": draft["updated"], "expected_state": "draft", "expected_engagement": "internal",
            "expected_targets": draft["targets"], "expected_methods": draft["methods"], "authorization_note": "Synthetic approval",
            "authorization_expires": time.time() + 3600, "owner_acknowledged": True})
        assert authorised["state"] == "authorised"
    finally:
        store.db.close()


def test_copy_rejects_changed_scope_revision_and_missing_review(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        source = source_assessment(store)
        body = creation(store, source)
        for patch in ({"owner_acknowledged": False}, {"expected_updated": 1}, {"title": "Changed draft"},
                      {"targets": ["https://example.org/"]}, {"methods": ["report_import"]},
                      {"methods": ["dependency_review", "dependency_review"]}, {"title": "password=example"},
                      {"title": "Bad\nname"}, {"review_sha256": "0" * 64}, {"state": "authorised"}):
            with pytest.raises(ValueError):
                store.review_security_draft_scope(source["id"], body | patch)
        assert store.db.execute("SELECT COUNT(*) FROM security_assessments").fetchone()[0] == 1
        store.db.execute("UPDATE security_assessments SET updated=updated+1 WHERE id=?", (source["id"],))
        store.db.commit()
        with pytest.raises(ValueError, match="changed"):
            store.review_security_draft_scope(source["id"], body)
    finally:
        store.db.close()


def test_parallel_reviewed_creation_has_one_winner(tmp_path):
    path = tmp_path / "fixture.sqlite3"
    first, second = Store(path), Store(path)
    try:
        source = source_assessment(first)
        body = creation(first, source)
        def attempt(store):
            try:
                return store.review_security_draft_scope(source["id"], body)["id"]
            except ValueError as error:
                assert "already created" in str(error)
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, (first, second)))
        assert sum(result is not None for result in results) == 1
        assert first.db.execute("SELECT COUNT(*) FROM security_assessments").fetchone()[0] == 2
    finally:
        first.db.close()
        second.db.close()
