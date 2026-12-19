import base64
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.desktop_server import Handler
from omnix.guardian_report_preflight import report_import_status
from omnix.security_assessments import validate_create
from omnix.store import Store


def test_report_preflight_rejects_incomplete_or_invalid_history():
    target = "workspace://current"
    parsed = {"target": target, "sha256": "a" * 64}
    detail = {"target": target, "sha256": "a" * 64, "results_seen": 1,
              "findings_imported": 1, "provenance": "unverified"}
    assessment = {"state": "active", "authorization_expires": time.time() + 60,
                  "methods": ["report_import"], "targets": [target], "report_events": []}
    assert report_import_status(assessment, parsed) == "available"
    event = {"kind": "bandit_imported", "detail": json.dumps(detail)}
    assert report_import_status(assessment | {"report_events": [event]}, parsed) == "already_imported"
    for change in ({"authorization_expires": 0}, {"state": "paused"}, {"methods": []},
                   {"targets": []}, {"report_events_truncated": ["bandit_imported"]},
                   {"report_events": [event | {"detail": "invalid"}]},
                   {"report_events": [event | {"detail": json.dumps(detail | {"results_seen": True})}]}):
        with pytest.raises(ValueError):
            report_import_status(assessment | change, parsed)
    with pytest.raises(ValueError):
        report_import_status(assessment, parsed | {"sha256": "invalid"})


@pytest.mark.parametrize("kind", ["bandit", "sarif"])
def test_local_report_preview_identifies_existing_import_without_writing(tmp_path, monkeypatch, kind):
    store = Store(tmp_path / "fixture.sqlite3")
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-report-preflight-token")

    class FixtureHandler(Handler):
        def _store(self):
            return store

    server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        item = store.create_security_assessment(validate_create({
            "title": "Local report fixture", "engagement": "internal", "targets": ["workspace://current"],
            "methods": ["report_import"], "authorization_note": "Fixture scope",
            "authorization_expires": time.time() + 3600, "authorization_attested": True}))
        report = ({"errors": [], "results": []} if kind == "bandit" else
                  {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "fixture"}}, "results": []}]})
        encoded = base64.b64encode(json.dumps(report).encode()).decode()
        body = {"target": "workspace://current", f"{kind}_base64": encoded}
        base = f"http://127.0.0.1:{server.server_port}/v1/security/assessments/{item['id']}"
        def call(action, payload):
            request = urllib.request.Request(base + "/" + action, data=json.dumps(payload).encode(),
                headers={"Authorization": "Bearer synthetic-report-preflight-token", "Origin": "tauri://localhost",
                         "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)

        preview = call(kind + "-preview", body)["preview"]
        assert preview["import_status"] == "available"
        assert not store.security_assessment(item["id"])["findings"]
        call(kind + "-import", body | {"expected_sha256": preview["sha256"]})
        saved = store.security_assessment(item["id"])
        repeated = call(kind + "-preview", body)["preview"]
        assert repeated["import_status"] == "already_imported"
        assert store.security_assessment(item["id"]) == saved
        with pytest.raises(urllib.error.HTTPError) as duplicate:
            call(kind + "-import", body | {"expected_sha256": preview["sha256"]})
        assert duplicate.value.code == 400
        changed = base64.b64encode(json.dumps(report | {"fixture": "changed"}).encode()).decode()
        assert call(kind + "-preview", body | {f"{kind}_base64": changed})["preview"]["import_status"] == "available"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        store.db.close()
