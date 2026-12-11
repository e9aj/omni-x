import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from omnix.desktop_server import Handler
from omnix.security_assessments import report_markdown, review_python_source, validate_create, validate_finding
from omnix.store import Store


def assessment_payload(**overrides):
    value = {
        "title": "Synthetic local review", "engagement": "authorised_test",
        "targets": ["http://127.0.0.1:8080"], "methods": ["source_review", "dependency_review"],
        "authorization_note": "fixture approval", "authorization_expires": time.time() + 3600,
        "authorization_attested": True,
    }
    return value | overrides


def finding_payload(**overrides):
    value = {"title": "Fixture dependency advisory", "severity": "medium", "target": "http://127.0.0.1:8080",
             "source": "Synthetic review", "summary": "A fixture dependency requires a supported update.",
             "recommendation": "Update the pinned fixture dependency and rerun its tests."}
    return value | overrides


def test_assessment_scope_rejects_wildcards_ranges_credentials_and_remote_http():
    for target in ("https://*.example.com", "192.0.2.0/24", "http://example.com", "https://user:pass@example.com", "https://example.com/path"):
        with pytest.raises(ValueError):
            validate_create(assessment_payload(targets=[target]))
    with pytest.raises(ValueError, match="explicit current authorisation"):
        validate_create(assessment_payload(authorization_expires=time.time() - 1))
    with pytest.raises(ValueError, match="assessment type"):
        validate_create(assessment_payload(engagement=[]))
    with pytest.raises(ValueError, match="methods"):
        validate_create(assessment_payload(methods=[[]]))
    with pytest.raises(ValueError, match="explicit current authorisation"):
        validate_create(assessment_payload(authorization_expires=float("nan")))
    draft = validate_create(assessment_payload(authorization_attested=False, authorization_note="", authorization_expires=None))
    assert draft["state"] == "draft" and "authorization_note" not in draft


def test_assessment_findings_are_allowlisted_bounded_and_secret_screened():
    assessment = validate_create(assessment_payload())
    with pytest.raises(ValueError, match="outside"):
        validate_finding(finding_payload(target="https://other.example"), assessment)
    with pytest.raises(ValueError, match="credential"):
        validate_finding(finding_payload(summary="api_key=synthetic-secret"), assessment)
    with pytest.raises(ValueError, match="severity"):
        validate_finding(finding_payload(severity=[]), assessment)
    assert validate_finding(finding_payload(), assessment)["severity"] == "medium"


def test_local_python_pattern_review_is_single_file_bounded_and_does_not_store_source(tmp_path):
    source = tmp_path / "fixture.py"
    source.write_text('result = eval(user_input)\npassword = "example-secret-value-12345"\n', encoding="utf-8")
    review = review_python_source(tmp_path, "fixture.py")
    assert review["rule_set"] == "omnix-python-patterns-v1"
    assert review["bytes"] < 2_000_000 and len(review["findings"]) == 2
    assert {item["rule_id"] for item in review["findings"]} == {"python.dynamic-evaluation", "python.hardcoded-secret"}
    assert all("example-secret-value" not in item["summary"] for item in review["findings"])
    with pytest.raises(ValueError):
        review_python_source(tmp_path, "../fixture.py")
    with pytest.raises(ValueError, match="unsupported document type"):
        review_python_source(tmp_path, "fixture.md")
    large = tmp_path / "large.py"
    large.write_bytes(b"#" + b"a" * 2_000_000)
    with pytest.raises(ValueError, match="exceeds the 25 MB limit"):
        review_python_source(tmp_path, "large.py")


def test_internal_assessment_accepts_only_current_workspace_python_review_scope():
    payload = assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"])
    assert validate_create(payload)["state"] == "authorised"
    with pytest.raises(ValueError, match="only for internal source review"):
        validate_create(payload | {"methods": ["source_review", "network_discovery"]})
    with pytest.raises(ValueError, match="only for internal source review"):
        validate_create(payload | {"engagement": "authorised_test"})


def test_assessment_crud_state_machine_and_redacted_report_are_local(tmp_path):
    store = Store(tmp_path / "assessments.sqlite3")
    draft = validate_create(assessment_payload(authorization_attested=False, authorization_note="", authorization_expires=None))
    record = store.create_security_assessment(draft)
    assert record["state"] == "draft" and record["findings"] == []
    with pytest.raises(ValueError, match="not permitted"):
        store.transition_security_assessment(record["id"], "active", "draft")
    authorised = store.create_security_assessment(validate_create(assessment_payload()))
    active = store.transition_security_assessment(authorised["id"], "active", "authorised")
    finding = store.add_security_finding(active["id"], validate_finding(finding_payload(), active))
    reviewed = store.transition_security_finding(active["id"], finding["id"], "triaged", "open")
    approved = store.transition_security_finding(active["id"], finding["id"], "remediation_approved", "triaged")
    fixed = store.transition_security_finding(active["id"], finding["id"], "fixed", "remediation_approved")
    assert (reviewed["state"], approved["state"], fixed["state"]) == ("triaged", "remediation_approved", "fixed")
    with pytest.raises(ValueError, match="changed"):
        store.transition_security_finding(active["id"], finding["id"], "triaged", "open")
    report = report_markdown(store.security_assessment(active["id"]))
    assert "OMNI-X did not run scanners, connect to targets" in report
    assert "Fixture dependency advisory" in report
    assert "fixture approval" not in report
    assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0


def test_security_report_keeps_user_markdown_inert(tmp_path):
    store = Store(tmp_path / "markdown.sqlite3")
    item = store.create_security_assessment(validate_create(assessment_payload(title="Assessment title")))
    finding = store.add_security_finding(item["id"], validate_finding(finding_payload(
        title="Finding title", summary="- forged bullet\n[forged link](https://example.invalid)\n`inline`\n<script>alert(1)</script>"), item))
    report = report_markdown(store.security_assessment(item["id"]))
    assert "\\- forged bullet" in report
    assert "\\[forged link\\](https://example.invalid)" in report
    assert "\\`inline\\`" in report
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in report
    assert finding["state"] == "open"
    store.db.close()


def test_source_review_evidence_and_candidates_are_persisted_without_source_text(tmp_path):
    source = tmp_path / "reviewed.py"
    source.write_text("result = eval(request_value)\n", encoding="utf-8")
    item = validate_create(assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"]))
    store = Store(tmp_path / "source-review.sqlite3")
    assessment = store.create_security_assessment(item)
    review = review_python_source(tmp_path, "reviewed.py")
    updated = store.record_security_source_review(assessment["id"], review)
    assert len(updated["findings"]) == 1
    assert "reviewed.py" in updated["events"][-1]["detail"]
    report = report_markdown(updated)
    assert "bounded, read-only Python pattern review" in report
    assert review["sha256"] in report
    assert "request_value" not in report
    assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    store.db.close()


def test_source_review_export_redacts_sensitive_filename(tmp_path):
    source = tmp_path / "password=synthetic-secret.py"
    source.write_text("pass\n", encoding="utf-8")
    item = validate_create(assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"]))
    store = Store(tmp_path / "redacted-path.sqlite3")
    assessment = store.create_security_assessment(item)
    review = review_python_source(tmp_path, source.name)
    report = report_markdown(store.record_security_source_review(assessment["id"], review))
    assert "password=synthetic-secret.py" not in report
    assert "[REDACTED SECRET]" in report
    store.db.close()


def test_source_review_export_keeps_markdown_code_delimiters_inert(tmp_path):
    source = tmp_path / "reviewed`path.py"
    source.write_text("pass\n", encoding="utf-8")
    item = validate_create(assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"]))
    store = Store(tmp_path / "inert-path.sqlite3")
    assessment = store.create_security_assessment(item)
    report = report_markdown(store.record_security_source_review(assessment["id"], review_python_source(tmp_path, source.name)))
    assert "reviewed`path.py" not in report
    assert "reviewed&#96;path.py" in report
    store.db.close()


def test_source_review_store_rejects_malformed_finding_metadata_and_caps_findings(tmp_path):
    source = tmp_path / "reviewed.py"
    source.write_text("result = eval(value)\n", encoding="utf-8")
    item = validate_create(assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"]))
    store = Store(tmp_path / "bounded-findings.sqlite3")
    assessment = store.create_security_assessment(item)
    review = review_python_source(tmp_path, source.name)
    malformed = review | {"findings": [review["findings"][0] | {"line": 2}]}
    with pytest.raises(ValueError, match="finding is invalid"):
        store.record_security_source_review(assessment["id"], malformed)
    with store.db:
        store.db.executemany(
            "INSERT INTO security_assessment_findings(id,assessment_id,title,severity,target,source,summary,recommendation,state,created,updated) VALUES (?,?,?,?,?,?,?,?, 'open',?,?)",
            ((f"fixture-{index}", assessment["id"], "Fixture finding", "low", "workspace://current", "fixture", "summary", "review", 1.0, 1.0) for index in range(1000)),
        )
    with pytest.raises(ValueError, match="1,000 finding limit"):
        store.record_security_source_review(assessment["id"], review)
    store.db.close()


def test_assessment_api_is_authenticated_and_never_executes_jobs(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    store = Store()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "sample.py").write_text("result = eval(user_input)\n", encoding="utf-8")
    server.tasks = SimpleNamespace(store=store, workspace=workspace)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"

    def call(method, path, body=None, authorised=True):
        headers = {"Origin": "tauri://localhost", "Authorization": "Bearer test-token"} if authorised else {}
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
        return urllib.request.urlopen(request, timeout=3)

    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            call("GET", "/v1/security/assessments", authorised=False)
        assert denied.value.code == 401
        response = call("POST", "/v1/security/assessments", assessment_payload())
        item = json.loads(response.read())["assessment"]
        assert response.status == 201 and item["state"] == "authorised"
        with pytest.raises(urllib.error.HTTPError) as outside:
            call("POST", f"/v1/security/assessments/{item['id']}/findings", finding_payload(target="https://outside.example"))
        assert outside.value.code == 400
        finding = json.loads(call("POST", f"/v1/security/assessments/{item['id']}/findings", finding_payload()).read())["finding"]
        report = json.loads(call("GET", f"/v1/security/assessments/{item['id']}/report").read())["markdown"]
        assert finding["state"] == "open" and "did not run scanners" in report
        local_payload = assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"])
        local_item = json.loads(call("POST", "/v1/security/assessments", local_payload).read())["assessment"]
        scan = json.loads(call("POST", f"/v1/security/assessments/{local_item['id']}/source-review", {"path": "sample.py"}).read())
        assert scan["execution"] == "read_only_local_python_pattern_review_no_code_or_network_execution"
        assert scan["finding_count"] == 1 and scan["assessment"]["findings"][0]["state"] == "open"
        local_report = json.loads(call("GET", f"/v1/security/assessments/{local_item['id']}/report").read())["markdown"]
        assert "bounded, read-only Python pattern review" in local_report
        assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    finally:
        server.shutdown(); server.server_close(); thread.join(5); store.db.close()


def test_assessment_schema_migration_preserves_existing_database(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE preserved_user_data (value TEXT NOT NULL)")
    db.execute("INSERT INTO preserved_user_data VALUES ('keep')")
    db.commit(); db.close()
    store = Store(path)
    assert store.db.execute("SELECT value FROM preserved_user_data").fetchone()[0] == "keep"
    backups = list(tmp_path.glob("legacy.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert backup.execute("SELECT value FROM preserved_user_data").fetchone()[0] == "keep"
    finally:
        backup.close(); store.db.close()
