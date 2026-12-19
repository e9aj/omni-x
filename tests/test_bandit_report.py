import base64
import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.bandit_report import compare_saved_bandit_report, import_bandit_base64
from omnix.desktop_server import Handler
from omnix.security_assessments import report_markdown, validate_create
from omnix.store import Store


def encoded(report):
    raw = json.dumps(report, separators=(",", ":")).encode()
    return base64.b64encode(raw).decode(), hashlib.sha256(raw).hexdigest()


def fixture_report():
    return {"errors": [], "generated_at": "2026-01-01T00:00:00Z", "metrics": {}, "results": [{
        "test_id": "B301", "issue_severity": "HIGH", "issue_confidence": "MEDIUM", "line_number": 12,
        "filename": "private/path.py", "code": "synthetic-private-code", "issue_text": "synthetic-private-message",
        "more_info": "https://example.invalid/private", "test_name": "private_name"}]}


def assessment(store, methods=None):
    return store.create_security_assessment(validate_create({"title": "Synthetic Bandit review", "engagement": "internal",
        "targets": ["workspace://current"], "methods": methods or ["report_import"], "authorization_note": "Fixture authorisation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True}))


def test_bandit_parser_discards_untrusted_text_and_rejects_incomplete_reports():
    report = fixture_report()
    data, digest = encoded(report)
    parsed = import_bandit_base64(data, "workspace://current")
    assert parsed["sha256"] == digest and parsed["results_seen"] == len(parsed["findings"]) == 1
    assert parsed["findings"][0]["severity"] == "high"
    assert parsed["findings"][0]["source"] == "Imported Bandit JSON; provenance unverified"
    assert "private" not in json.dumps(parsed) and "example.invalid" not in json.dumps(parsed)
    for invalid in [report | {"errors": [{"reason": "private"}]}, {"results": []},
                    report | {"results": report["results"] * 201},
                    report | {"results": [report["results"][0] | {"test_id": "B301/private"}]},
                    report | {"results": [report["results"][0] | {"line_number": True}]},
                    report | {"results": [report["results"][0] | {"issue_severity": "UNKNOWN"}]}]:
        with pytest.raises(ValueError):
            import_bandit_base64(encoded(invalid)[0], "workspace://current")
    for raw in [b'{"errors":[],"errors":[],"results":[]}', b'{"errors":[],"results":[],"x":NaN}', b'\xff']:
        with pytest.raises(ValueError):
            import_bandit_base64(base64.b64encode(raw).decode(), "workspace://current")
    with pytest.raises(ValueError):
        import_bandit_base64("A" * 800_001, "workspace://current")


def test_bandit_import_is_scoped_create_only_and_digest_bound(tmp_path, monkeypatch):
    store = Store(tmp_path / "bandit.sqlite3")
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-bandit-fixture-token")
    class FixtureHandler(Handler):
        def _store(self):
            return store
    server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        item = assessment(store)
        data, digest = encoded(fixture_report())
        base = f"http://127.0.0.1:{server.server_port}/v1/security/assessments/{item['id']}"
        headers = {"Authorization": "Bearer synthetic-bandit-fixture-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        def call(path, body, authorised=True):
            request = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=headers if authorised else {}, method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)
        body = {"target": "workspace://current", "bandit_base64": data}
        with pytest.raises(urllib.error.HTTPError) as denied:
            call("/bandit-preview", body, False)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as scope:
            call("/bandit-preview", body | {"target": "https://outside.example"})
        assert scope.value.code == 400
        preview = call("/bandit-preview", body)["preview"]
        assert preview["sha256"] == digest and store.security_assessment(item["id"])["findings"] == []
        with pytest.raises(urllib.error.HTTPError) as missing_baseline:
            call("/bandit-compare", body)
        assert missing_baseline.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as changed:
            call("/bandit-import", body | {"expected_sha256": "0" * 64})
        assert changed.value.code == 400
        imported = call("/bandit-import", body | {"expected_sha256": digest})
        assert imported["findings_imported"] == 1 and imported["provenance"] == "unverified_external_report_no_scanner_execution"
        saved = store.security_assessment(item["id"])
        assert len(saved["findings"]) == 1 and saved["findings"][0]["state"] == "open"
        assert "synthetic-private" not in json.dumps(saved)
        comparison = call("/bandit-compare", body)["comparison"]
        assert comparison["status"] == "unchanged" and comparison["findings_changed"] is False
        changed_data, changed_digest = encoded(fixture_report() | {"generated_at": "2026-02-01T00:00:00Z"})
        changed_comparison = call("/bandit-compare", body | {"bandit_base64": changed_data})["comparison"]
        assert changed_comparison["status"] == "changed_requires_owner_review"
        assert changed_comparison["current_sha256"] == changed_digest
        assert store.security_assessment(item["id"]) == saved
        with pytest.raises(urllib.error.HTTPError) as wrong_scope:
            call("/bandit-compare", body | {"target": "https://outside.example"})
        assert wrong_scope.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as unauthenticated:
            call("/bandit-compare", body, False)
        assert unauthenticated.value.code == 401
        markdown = report_markdown(saved)
        assert "Bandit JSON SHA-256" in markdown and "REPORTED HIGH" in markdown
        assert "synthetic-private" not in markdown
        with pytest.raises(urllib.error.HTTPError) as duplicate:
            call("/bandit-import", body | {"expected_sha256": digest})
        assert duplicate.value.code == 400 and len(store.security_assessment(item["id"])["findings"]) == 1
        parsed = import_bandit_base64(data, "workspace://current")
        with pytest.raises(ValueError, match="metadata"):
            store.record_security_bandit_import(item["id"], parsed | {"sha256": "a" * 64,
                "findings": [parsed["findings"][0] | {"summary": "private content"}]})
        no_method = assessment(store, ["source_review"])
        with pytest.raises(ValueError, match="report-import"):
            store.record_security_bandit_import(no_method["id"], parsed)
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5); store.db.close()


def test_bandit_comparison_fails_closed_on_expired_or_incomplete_history(tmp_path):
    store = Store(tmp_path / "comparison.sqlite3")
    try:
        item = assessment(store)
        parsed = import_bandit_base64(encoded(fixture_report())[0], "workspace://current")
        store.record_security_bandit_import(item["id"], parsed)
        saved = store.security_report_assessment(item["id"])
        assert compare_saved_bandit_report(saved, parsed)["status"] == "unchanged"
        for invalid in (saved | {"authorization_expires": 0}, saved | {"state": "paused"},
                        saved | {"methods": ["source_review"]}, saved | {"targets": ["other"]},
                        saved | {"report_events_truncated": True}, saved | {"report_events": []},
                        saved | {"report_events": [{"kind": "bandit_imported", "detail": "invalid"}]}):
            with pytest.raises(ValueError):
                compare_saved_bandit_report(invalid, parsed)
        with pytest.raises(ValueError):
            compare_saved_bandit_report(saved, parsed | {"results_seen": True})
    finally:
        store.db.close()
