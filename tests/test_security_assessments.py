import json
import base64
import hashlib
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from omnix.desktop_server import Handler
from omnix.security_assessments import assessment_closure_review, compare_saved_npm_lockfile, compare_saved_python_directory_review, compare_saved_python_review, compare_saved_requirements_review, compare_saved_sarif_report, import_sarif_base64, remediation_worklist, report_markdown, review_passive_https_headers, review_python_directory, review_python_source, review_python_secret_candidates, review_python_secret_directory, review_python_requirements, review_python_pyproject, review_npm_package_json, review_npm_lockfile, validate_create, validate_finding, validate_remediation, validate_risk_acceptance, validate_risk_review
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


def transition_finding(store, assessment_id, finding_id, state, expected_state, *, expected_updated=None,
                       reopen_cause=None, reopen_reason=None):
    """Use the displayed revision for existing state-machine tests."""
    if expected_updated is None:
        current = store.security_assessment(assessment_id)
        finding = next((item for item in current["findings"] if item["id"] == finding_id), None) if current else None
        expected_updated = finding["updated"] if finding else 0.0
    return store.transition_security_finding(assessment_id, finding_id, state, expected_state, expected_updated,
                                             reopen_cause, reopen_reason)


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


def test_store_rechecks_normalised_assessment_scope_and_expiry_before_persistence(tmp_path):
    store = Store(tmp_path / "assessment-store-boundary.sqlite3")
    approved = validate_create(assessment_payload())
    draft = validate_create(assessment_payload(
        authorization_attested=False, authorization_note="", authorization_expires=None))
    invalid = (
        approved | {"state": "active"},
        approved | {"authorization_expires": time.time() - 1},
        approved | {"authorization_expires": time.time() + 367 * 86400},
        draft | {"authorization_expires": time.time() + 3600},
        approved | {"targets": ["https://*.example.org"]},
        approved | {"targets": ["https://example.org/"]},
        approved | {"targets": ["https://example.org", "https://example.org"]},
        approved | {"methods": ["source_review", "unapproved_scanner"]},
        approved | {"methods": ["source_review", "source_review"]},
        approved | {"title": "api_key=synthetic-secret"},
        approved | {"engagement": []},
        approved | {"extra": "unreviewed"},
        approved | {"engagement": "authorised_test", "targets": ["workspace://current"]},
    )
    for candidate in invalid:
        with pytest.raises(ValueError):
            store.create_security_assessment(candidate)
    assert store.db.execute("SELECT COUNT(*) FROM security_assessments").fetchone()[0] == 0
    assert store.db.execute("SELECT COUNT(*) FROM security_assessment_events").fetchone()[0] == 0
    saved = store.create_security_assessment(approved)
    assert saved["state"] == "authorised" and saved["targets"] == approved["targets"]
    saved_draft = store.create_security_assessment(draft)
    assert saved_draft["state"] == "draft" and saved_draft["authorization_expires"] is None
    store.db.close()


def test_draft_authorisation_requires_exact_scope_fresh_owner_attestation_and_cas(tmp_path):
    store = Store(tmp_path / "draft-authorisation.sqlite3")
    draft = store.create_security_assessment(validate_create(assessment_payload(
        authorization_attested=False, authorization_note="", authorization_expires=None)))
    body = {"expected_updated": draft["updated"], "expected_state": "draft",
            "expected_engagement": draft["engagement"], "expected_targets": draft["targets"],
            "expected_methods": draft["methods"], "authorization_note": "Synthetic owner approval reference",
            "authorization_expires": time.time() + 86400, "owner_acknowledged": True}
    for invalid in (body | {"owner_acknowledged": False},
                    body | {"expected_targets": ["https://outside.example"]},
                    body | {"expected_methods": ["network_discovery"]},
                    body | {"expected_updated": draft["updated"] + 1},
                    body | {"authorization_expires": time.time() - 1},
                    body | {"authorization_note": "api_key=synthetic-private-marker"}):
        with pytest.raises(ValueError):
            store.authorise_draft_security_assessment(draft["id"], invalid)
    unchanged = store.security_assessment(draft["id"])
    assert unchanged["state"] == "draft" and unchanged["authorization_expires"] is None
    assert unchanged["events"] == draft["events"]
    authorised = store.authorise_draft_security_assessment(draft["id"], body)
    assert authorised["state"] == "authorised"
    assert authorised["targets"] == draft["targets"] and authorised["methods"] == draft["methods"]
    assert authorised["findings"] == []
    assert authorised["events"][-1]["kind"] == "draft_authorised"
    assert "Synthetic owner approval reference" not in str(authorised)
    report_assessment = store.security_report_assessment(draft["id"])
    assert "Draft authorised later: yes" in report_markdown(report_assessment)
    forged = dict(report_assessment, report_events=[event | {"detail": "{}"}
        if event["kind"] == "draft_authorised" else event for event in report_assessment["report_events"]])
    with pytest.raises(ValueError, match="draft authorisation provenance"):
        report_markdown(forged)
    with pytest.raises(ValueError):
        store.authorise_draft_security_assessment(draft["id"], body)
    store.db.close()


def test_owner_can_renew_exact_assessment_scope_without_resuming_or_erasing_findings(tmp_path):
    store = Store(tmp_path / "assessment-renewal.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], finding_payload())
    paused = store.transition_security_assessment(assessment["id"], "paused", "authorised")
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?",
                         (time.time() - 1, assessment["id"]))
    before = store.security_assessment(assessment["id"])
    renewal = {"expected_updated": before["updated"], "expected_state": "paused",
               "expected_engagement": before["engagement"], "expected_targets": before["targets"],
               "expected_methods": before["methods"], "authorization_note": "Synthetic owner permission renewed",
               "authorization_expires": time.time() + 86400, "owner_acknowledged": True}
    for invalid in (renewal | {"owner_acknowledged": False},
                    renewal | {"expected_updated": finding["updated"]},
                    renewal | {"expected_targets": ["https://outside.example"]},
                    renewal | {"expected_methods": ["network_discovery"]},
                    renewal | {"expected_state": "active"},
                    renewal | {"authorization_note": "api_key=synthetic-private-marker"},
                    renewal | {"authorization_expires": time.time() - 1}):
        with pytest.raises(ValueError):
            store.renew_security_authorization(assessment["id"], invalid)
    assert store.security_assessment(assessment["id"]) == before
    renewed = store.renew_security_authorization(assessment["id"], renewal)
    assert renewed["state"] == "paused" and renewed["targets"] == before["targets"]
    assert renewed["methods"] == before["methods"] and renewed["updated"] > before["updated"]
    assert renewed["authorization_expires"] == renewal["authorization_expires"]
    assert renewed["findings"] == before["findings"]
    event = renewed["events"][-1]
    assert event["kind"] == "authorization_renewed"
    assert "Synthetic owner permission" not in event["detail"]
    assert "outside.example" not in event["detail"]
    assert "owner_attested_unverified" in event["detail"]
    report_assessment = store.security_report_assessment(assessment["id"])
    report = report_markdown(report_assessment)
    assert "Owner-attested renewals: 1" in report
    forged = dict(report_assessment, report_events=[event | {"detail": "{}"}
        if event["kind"] == "authorization_renewed" else event for event in report_assessment["report_events"]])
    with pytest.raises(ValueError, match="authorisation provenance"):
        report_markdown(forged)
    with pytest.raises(ValueError, match="extend the current expiry"):
        store.renew_security_authorization(assessment["id"], renewal | {
            "expected_updated": renewed["updated"], "authorization_expires": time.time() + 3600})
    with pytest.raises(ValueError, match="changed"):
        store.renew_security_authorization(assessment["id"], renewal)
    assert store.security_assessment(assessment["id"])["events"] == renewed["events"]
    store.db.close()


def test_assessment_findings_are_allowlisted_bounded_and_secret_screened():
    assessment = validate_create(assessment_payload())
    with pytest.raises(ValueError, match="outside"):
        validate_finding(finding_payload(target="https://other.example"), assessment)
    with pytest.raises(ValueError, match="credential"):
        validate_finding(finding_payload(summary="api_key=synthetic-secret"), assessment)
    with pytest.raises(ValueError, match="severity"):
        validate_finding(finding_payload(severity=[]), assessment)
    assert validate_finding(finding_payload(), assessment)["severity"] == "medium"
    for field, value in (("title", "Contact person@example.org"),
                         ("source", "Report\nforged line"),
                         ("summary", "Hidden\u202ereversed text"),
                         ("recommendation", "Review\x00this fixture")):
        with pytest.raises(ValueError, match=f"finding {field}"):
            validate_finding(finding_payload(**{field: value}), assessment)
    prose = validate_finding(finding_payload(summary="First synthetic line\nSecond synthetic line\twith context"), assessment)
    assert "\n" in prose["summary"] and "\t" in prose["summary"]


def test_local_requirements_review_is_bounded_heuristic_and_discards_source(tmp_path):
    source = tmp_path / "requirements.txt"
    raw = ("pinned==1.2.3 # reviewed locally\n"
           "loose>=2.0\n"
           "range==3.*\n"
           "-e git+https://example.invalid/private-repo\n"
           "--extra-index-url https://user:synthetic-private-marker@example.invalid/simple\n"
           "-r nested.txt\n"
           "direct @ https://example.invalid/private.whl\n"
           "--unsupported synthetic-private-marker\n")
    source.write_bytes(raw.encode("utf-8"))
    review = review_python_requirements(tmp_path, source.name)
    assert review["candidate_count"] == len(review["findings"]) == 7
    assert review["truncated"] is False and review["bytes"] == len(raw.encode())
    assert [item["rule_id"] for item in review["findings"]] == [
        "requirements.unpinned-version", "requirements.wildcard-version",
        "requirements.editable-install", "requirements.index-option",
        "requirements.nested-file", "requirements.direct-reference", "requirements.unparsed-line"]
    assert not any(value in json.dumps(review) for value in (
        "pinned==1.2.3", "loose>=", "private-repo", "synthetic-private-marker", "private.whl"))
    for invalid in ("../requirements.txt", "C:/requirements.txt", "other.txt",
                    "api_key=synthetic-secret/requirements.txt"):
        with pytest.raises(ValueError):
            review_python_requirements(tmp_path, invalid)
    with pytest.raises(ValueError, match="size limit|unavailable"):
        review_python_requirements(tmp_path, source.name, max_bytes=10)
    source.write_text("loose\n" * 51, encoding="utf-8")
    capped = review_python_requirements(tmp_path, source.name)
    assert capped["candidate_count"] == 51 and capped["truncated"] is True
    assert len(capped["findings"]) == 50


def test_requirements_review_store_rechecks_scope_and_fixed_metadata(tmp_path):
    source = tmp_path / "requirements.txt"
    source.write_text("private-package>=1\n", encoding="utf-8")
    store = Store(tmp_path / "dependency-review.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["dependency_review"])))
    other = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    review = review_python_requirements(tmp_path, source.name)
    before = store.security_assessment(assessment["id"])
    with pytest.raises(ValueError, match="dependency-review authorisation"):
        store.record_security_dependency_review(other["id"], review)
    for forged in (review | {"findings": [review["findings"][0] | {"summary": "private-package"}]},
                   review | {"candidate_count": 2},
                   review | {"candidate_count": 2, "findings": review["findings"] * 2},
                   review | {"path": "password=synthetic-secret/requirements.txt"}):
        with pytest.raises(ValueError):
            store.record_security_dependency_review(assessment["id"], forged)
    assert store.security_assessment(assessment["id"]) == before
    saved = store.record_security_dependency_review(assessment["id"], review)
    assert len(saved["findings"]) == 1 and saved["findings"][0]["state"] == "open"
    assert store.record_security_dependency_review(assessment["id"], review) == saved
    event = saved["events"][-1]
    assert event["kind"] == "dependency_review_completed"
    assert "private-package" not in json.dumps(saved)
    report = report_markdown(store.security_report_assessment(assessment["id"]))
    assert "did not resolve or install packages" in report
    assert "private-package" not in report
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?",
                         (time.time() - 1, assessment["id"]))
    source.write_text("different-package>=2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="dependency-review authorisation"):
        store.record_security_dependency_review(assessment["id"], review_python_requirements(tmp_path, source.name))
    store.db.close()


def test_requirements_comparison_uses_complete_saved_evidence_without_mutation(tmp_path):
    source = tmp_path / "requirements.txt"
    source.write_bytes(b"synthetic-package>=1\n")
    store = Store(tmp_path / "dependency-comparison.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["dependency_review"])))
    store.record_security_dependency_review(assessment["id"], review_python_requirements(tmp_path, source.name))
    with store.db:
        store.db.executemany(
            "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'finding_recorded','synthetic metadata',?)",
            [(assessment["id"], time.time()) for _ in range(101)])
    saved = store.security_report_assessment(assessment["id"])
    assert not any(event["kind"] == "dependency_review_completed" for event in saved["events"])
    before = store.security_assessment(assessment["id"])
    same = compare_saved_requirements_review(tmp_path, saved, source.name)
    assert same["status"] == "unchanged" and same["current_candidate_count"] == 1
    assert same["baseline_sha256"] == same["current_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    altered_events = [dict(event) for event in saved["report_events"]]
    altered_detail = json.loads(altered_events[-1]["detail"])
    altered_detail["candidate_count"] = 0
    altered_detail["findings_recorded"] = 0
    altered_events[-1]["detail"] = json.dumps(altered_detail)
    assert compare_saved_requirements_review(tmp_path, saved | {"report_events": altered_events}, source.name)["status"] == "changed_requires_owner_review"
    source.write_bytes(b"synthetic-package==2.0\n")
    changed = compare_saved_requirements_review(tmp_path, saved, source.name)
    assert changed["status"] == "changed_requires_owner_review"
    assert changed["baseline_sha256"] != changed["current_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert changed["baseline_candidate_count"] == 1 and changed["current_candidate_count"] == 0
    assert changed["finding_states_changed"] is False
    assert "synthetic-package" not in json.dumps(changed)
    assert store.security_assessment(assessment["id"]) == before
    with pytest.raises(ValueError, match="complete saved"):
        compare_saved_requirements_review(tmp_path, saved | {"report_events_truncated": ["dependency_review_completed"]}, source.name)
    forged_events = [dict(event) for event in saved["report_events"]]
    forged_events[-1]["detail"] = '{"path":"requirements.txt","sha256":"forged"}'
    with pytest.raises(ValueError, match="provenance is invalid"):
        compare_saved_requirements_review(tmp_path, saved | {"report_events": forged_events}, source.name)
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, assessment["id"]))
    with pytest.raises(ValueError, match="authorisation"):
        compare_saved_requirements_review(tmp_path, store.security_report_assessment(assessment["id"]), source.name)
    store.db.close()


def test_pyproject_review_reads_only_bounded_pep621_metadata_and_discard_values(tmp_path):
    source = tmp_path / "pyproject.toml"
    source.write_text('''[build-system]
requires = ["build-tool>=1"]
[project]
dependencies = ["pinned==2.0", "loose>=3", "direct @ https://example.invalid/private-package.whl"]
dynamic = ["optional-dependencies"]
[project.optional-dependencies]
dev = ["dev-package~=1"]
''', encoding="utf-8")
    review = review_python_pyproject(tmp_path, source.name)
    assert review["rule_set"] == "omnix-pyproject-heuristics-v1"
    assert review["declaration_count"] == 6 and review["candidate_count"] == 5
    assert [item["rule_id"] for item in review["findings"]] == [
        "pyproject.unpinned-dependency", "pyproject.unpinned-dependency",
        "pyproject.direct-reference", "pyproject.unpinned-dependency",
        "pyproject.dynamic-dependencies"]
    assert [item["entry"] for item in review["findings"]] == [1, 3, 4, 5, 6]
    assert not any(value in json.dumps(review) for value in (
        "private-package", "loose", "dev-package", "build-tool", "example.invalid"))
    for invalid in ("../pyproject.toml", "C:/pyproject.toml", "other.toml",
                    "password=synthetic-secret/pyproject.toml"):
        with pytest.raises(ValueError):
            review_python_pyproject(tmp_path, invalid)
    with pytest.raises(ValueError, match="size limit|unavailable"):
        review_python_pyproject(tmp_path, source.name, max_bytes=10)
    source.write_text('[project]\ndependencies = ["loose>=1"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="invalid UTF-8 TOML"):
        review_python_pyproject(tmp_path, source.name)
    source.write_text('[tool.poetry.dependencies]\npython = ">=3.11"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="no supported PEP 621"):
        review_python_pyproject(tmp_path, source.name)
    source.write_text('[project]\ndependencies = [' + ','.join(f'"fixture-{index}>=1"' for index in range(51)) + ']\n', encoding="utf-8")
    capped = review_python_pyproject(tmp_path, source.name)
    assert capped["declaration_count"] == capped["candidate_count"] == 51
    assert capped["truncated"] is True and len(capped["findings"]) == 50


def test_pyproject_review_persists_fixed_metadata_and_supports_read_only_recheck(tmp_path):
    source = tmp_path / "pyproject.toml"
    source.write_text('[project]\ndependencies = ["fixture-package>=1"]\n', encoding="utf-8")
    store = Store(tmp_path / "pyproject-review.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["dependency_review"])))
    other = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    review = review_python_pyproject(tmp_path, source.name)
    with pytest.raises(ValueError, match="dependency-review authorisation"):
        store.record_security_dependency_review(other["id"], review)
    for forged in (review | {"findings": [review["findings"][0] | {"summary": "fixture-package"}]},
                   review | {"declaration_count": 0},
                   review | {"findings": [review["findings"][0] | {"entry": 0}]},
                   review | {"path": "api_key=synthetic-secret/pyproject.toml"}):
        with pytest.raises(ValueError):
            store.record_security_dependency_review(assessment["id"], forged)
    before = store.security_assessment(assessment["id"])
    saved = store.record_security_dependency_review(assessment["id"], review)
    assert len(saved["findings"]) == 1 and saved["findings"][0]["state"] == "open"
    assert store.record_security_dependency_review(assessment["id"], review) == saved
    assert "fixture-package" not in json.dumps(saved)
    report = report_markdown(store.security_report_assessment(assessment["id"]))
    assert "pyproject.toml" in report and "1 declarations" in report
    assert "fixture-package" not in report and "did not resolve or install packages" in report
    same = compare_saved_requirements_review(tmp_path, store.security_report_assessment(assessment["id"]), source.name)
    assert same["status"] == "unchanged" and same["finding_states_changed"] is False
    source.write_text('[project]\ndependencies = ["fixture-package==1.0"]\n', encoding="utf-8")
    changed = compare_saved_requirements_review(tmp_path, store.security_report_assessment(assessment["id"]), source.name)
    assert changed["status"] == "changed_requires_owner_review"
    assert changed["baseline_candidate_count"] == 1 and changed["current_candidate_count"] == 0
    assert store.security_assessment(assessment["id"]) == saved
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, assessment["id"]))
    with pytest.raises(ValueError, match="authorisation"):
        compare_saved_requirements_review(tmp_path, store.security_report_assessment(assessment["id"]), source.name)
    store.db.close()


def test_package_json_review_discards_names_and_rejects_ambiguous_manifests(tmp_path):
    folder = tmp_path / "desktop"
    folder.mkdir()
    source = folder / "package.json"
    source.write_text(json.dumps({
        "dependencies": {"synthetic-fixed": "1.2.3", "synthetic-range": "^2.0.0",
                         "synthetic-private-name": "https://example.invalid/private-package.tgz"},
        "devDependencies": {"synthetic-dev": "~3.0.0"},
    }), encoding="utf-8")
    review = review_npm_package_json(tmp_path, "desktop/package.json")
    assert review["rule_set"] == "omnix-package-json-heuristics-v1"
    assert review["declaration_count"] == 4 and review["candidate_count"] == 3
    assert [item["rule_id"] for item in review["findings"]] == [
        "npm.non-registry-reference", "npm.version-range", "npm.version-range"]
    assert not any(value in json.dumps(review) for value in (
        "synthetic-fixed", "synthetic-range", "private-package", "example.invalid", "synthetic-dev"))
    for invalid in ("../package.json", "C:/package.json", "other.json", "api_key=synthetic-secret/package.json"):
        with pytest.raises(ValueError):
            review_npm_package_json(tmp_path, invalid)
    source.write_text('{"dependencies":{"fixture":"1.0.0","fixture":"^2.0.0"}}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate keys"):
        review_npm_package_json(tmp_path, "desktop/package.json")
    source.write_text('{"dependencies":{"fixture":"^2.0.0"', encoding="utf-8")
    with pytest.raises(ValueError, match="invalid UTF-8 JSON"):
        review_npm_package_json(tmp_path, "desktop/package.json")


def test_package_json_review_scope_store_comparison_and_report(tmp_path):
    source = tmp_path / "package.json"
    source.write_text('{"dependencies":{"synthetic-package":"^1.0.0"}}', encoding="utf-8")
    store = Store(tmp_path / "package-review.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["dependency_review"])))
    review = review_npm_package_json(tmp_path, source.name)
    for forged in (review | {"findings": [review["findings"][0] | {"summary": "synthetic-package"}]},
                   review | {"declaration_count": 0},
                   review | {"findings": [review["findings"][0] | {"entry": 0}]},
                   review | {"path": "other.json"}):
        with pytest.raises(ValueError):
            store.record_security_dependency_review(assessment["id"], forged)
    saved = store.record_security_dependency_review(assessment["id"], review)
    assert len(saved["findings"]) == 1 and saved["findings"][0]["state"] == "open"
    assert store.record_security_dependency_review(assessment["id"], review) == saved
    assert "synthetic-package" not in json.dumps(saved)
    report = report_markdown(store.security_report_assessment(assessment["id"]))
    assert "package.json" in report and "1 declarations" in report and "not confirmed vulnerabilities" in report
    assert "synthetic-package" not in report
    assert compare_saved_requirements_review(tmp_path, store.security_report_assessment(assessment["id"]), source.name)["status"] == "unchanged"
    source.write_text('{"dependencies":{"synthetic-package":"1.0.0"}}', encoding="utf-8")
    changed = compare_saved_requirements_review(tmp_path, store.security_report_assessment(assessment["id"]), source.name)
    assert changed["status"] == "changed_requires_owner_review" and changed["finding_states_changed"] is False
    assert store.security_assessment(assessment["id"]) == saved
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, assessment["id"]))
    with pytest.raises(ValueError, match="authorisation"):
        compare_saved_requirements_review(tmp_path, store.security_report_assessment(assessment["id"]), source.name)
    store.db.close()


def test_package_lock_corroboration_is_bounded_local_and_metadata_only(tmp_path):
    folder = tmp_path / "desktop"
    folder.mkdir()
    manifest = folder / "package.json"
    lockfile = folder / "package-lock.json"
    manifest.write_text(json.dumps({"dependencies": {"fixed-private-name": "1.0.0", "mismatch-private-name": "^2.0.0",
                                                     "missing-private-name": "^3.0.0", "source-private-name": "file:../private-source"}}), encoding="utf-8")
    lockfile.write_text(json.dumps({"lockfileVersion": 3, "packages": {"": {"dependencies": {
        "fixed-private-name": "1.0.0", "mismatch-private-name": "^1.0.0", "missing-private-name": "^3.0.0",
        "source-private-name": "file:../private-source"}},
        "node_modules/fixed-private-name": {"version": "1.0.0", "integrity": "sha512-abc="}}}), encoding="utf-8")
    review = review_npm_lockfile(tmp_path, "desktop/package.json")
    assert review["rule_set"] == "omnix-package-lock-corroboration-v1"
    assert review["declaration_count"] == 4 and review["candidate_count"] == 3
    assert [item["rule_id"] for item in review["findings"]] == [
        "npm-lock.root-mismatch", "npm-lock.package-missing", "npm-lock.non-registry-source"]
    assert not any(value in json.dumps(review) for value in (
        "fixed-private-name", "mismatch-private-name", "missing-private-name", "source-private-name", "private-source"))
    for invalid in ("../package.json", "C:/package.json", "other.json"):
        with pytest.raises(ValueError):
            review_npm_lockfile(tmp_path, invalid)
    lockfile.write_text('{"lockfileVersion":1,"packages":{"":{}}}', encoding="utf-8")
    with pytest.raises(ValueError, match="v2/v3"):
        review_npm_lockfile(tmp_path, "desktop/package.json")


def test_package_lock_saved_provenance_comparison_and_report(tmp_path):
    manifest = tmp_path / "package.json"
    lockfile = tmp_path / "package-lock.json"
    manifest.write_text('{"dependencies":{"private-package":"^1.0.0"}}', encoding="utf-8")
    lockfile.write_text(json.dumps({"lockfileVersion": 3, "packages": {"": {"dependencies": {"private-package": "^1.0.0"}},
        "node_modules/private-package": {"version": "1.1.0", "integrity": "sha512-abc="}}}), encoding="utf-8")
    store = Store(tmp_path / "lock-review.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["dependency_review"])))
    store.record_security_dependency_review(assessment["id"], review_npm_package_json(tmp_path, manifest.name))
    review = review_npm_lockfile(tmp_path, manifest.name)
    assert review["candidate_count"] == 0
    for forged in (review | {"lock_sha256": "invalid"},
                   review | {"findings": [{"title": "forged"}], "candidate_count": 1},
                   review | {"lock_bytes": -1}, review | {"path": "other.json"}):
        with pytest.raises(ValueError):
            store.record_security_dependency_review(assessment["id"], forged)
    saved = store.record_security_dependency_review(assessment["id"], review)
    assert len(saved["findings"]) == 1
    assert store.record_security_dependency_review(assessment["id"], review) == saved
    assert "private-package" not in json.dumps(saved)
    report = report_markdown(store.security_report_assessment(assessment["id"]))
    assert "package-lock SHA-256" in report and "not confirmed vulnerabilities" in report
    assert "private-package" not in report
    same = compare_saved_npm_lockfile(tmp_path, store.security_report_assessment(assessment["id"]), manifest.name)
    assert same["status"] == "unchanged"
    assert same["baseline_lock_sha256"] == same["current_lock_sha256"] == hashlib.sha256(lockfile.read_bytes()).hexdigest()
    assert compare_saved_requirements_review(tmp_path, store.security_report_assessment(assessment["id"]), manifest.name)["status"] == "unchanged"
    lockfile.write_text(json.dumps({"lockfileVersion": 3, "packages": {"": {"dependencies": {"private-package": "^2.0.0"}}}}), encoding="utf-8")
    changed = compare_saved_npm_lockfile(tmp_path, store.security_report_assessment(assessment["id"]), manifest.name)
    assert changed["status"] == "changed_requires_owner_review" and changed["finding_states_changed"] is False
    assert changed["baseline_lock_sha256"] != changed["current_lock_sha256"] == hashlib.sha256(lockfile.read_bytes()).hexdigest()
    assert store.security_assessment(assessment["id"]) == saved
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, assessment["id"]))
    with pytest.raises(ValueError, match="authorisation"):
        compare_saved_npm_lockfile(tmp_path, store.security_report_assessment(assessment["id"]), manifest.name)
    store.db.close()


def test_store_rechecks_manual_finding_against_persisted_scope_and_sensitive_fields(tmp_path):
    store = Store(tmp_path / "finding-store-boundary.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    other = store.create_security_assessment(validate_create(assessment_payload(
        title="Different local scope", targets=["https://example.org"])))
    valid_for_other = validate_finding(finding_payload(target="https://example.org"), other)
    before = store.security_assessment(assessment["id"])
    for untrusted in (valid_for_other, finding_payload(summary="api_key=synthetic-secret"),
                      finding_payload(title="Contact person@example.org"),
                      finding_payload(source="Imported SARIF; provenance unverified"),
                      finding_payload(source="omni-x Python pattern review v1 · line 7"),
                      finding_payload() | {"unreviewed_extra": "synthetic"}):
        with pytest.raises(ValueError):
            store.add_security_finding(assessment["id"], untrusted)
    unchanged = store.security_assessment(assessment["id"])
    assert unchanged["findings"] == before["findings"] and unchanged["events"] == before["events"]
    saved = store.add_security_finding(assessment["id"], finding_payload(target="http://127.0.0.1:8080/"))
    assert saved["target"] == "http://127.0.0.1:8080"
    assert saved["summary"] == finding_payload()["summary"]
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?",
                         (time.time() - 1, assessment["id"]))
    before_expired_write = store.security_assessment(assessment["id"])
    with pytest.raises(ValueError, match="current authorised assessment"):
        store.add_security_finding(assessment["id"], finding_payload(title="Expired scope claim"))
    assert store.security_assessment(assessment["id"]) == before_expired_write
    renewed = store.renew_security_authorization(assessment["id"], {
        "expected_updated": before_expired_write["updated"], "expected_state": before_expired_write["state"],
        "expected_engagement": before_expired_write["engagement"],
        "expected_targets": before_expired_write["targets"],
        "expected_methods": before_expired_write["methods"],
        "authorization_note": "Fresh synthetic owner permission for this exact scope",
        "authorization_expires": time.time() + 86400, "owner_acknowledged": True,
    })
    new_finding = store.add_security_finding(assessment["id"], finding_payload(title="Renewed scope claim"))
    assert renewed["authorization_expires"] > time.time()
    assert new_finding["title"] == "Renewed scope claim"
    assert store.security_assessment(other["id"])["findings"] == []
    store.db.close()


def test_passive_https_review_sends_one_head_and_stores_presence_not_server_values(monkeypatch):
    captured = []
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            assert endpoint == "https://example.org" and hosts == ("example.org",) and timeout == 5
        def request(self, method, **kwargs):
            captured.append((method, kwargs))
            kwargs["on_headers"](200, [
                ("Strict-Transport-Security", "max-age=31536000; token=synthetic-private-marker"),
                ("Content-Security-Policy", "default-src 'self'"),
                ("X-Content-Type-Options", "nosniff"),
                ("Set-Cookie", "session=synthetic-private-marker"),
            ])
            return 200, b""
    monkeypatch.setattr("omnix.pinned_http.PinnedHTTP", Transport)
    review = review_passive_https_headers("https://example.org")
    assert len(captured) == 1 and captured[0][0] == "HEAD" and captured[0][1]["max_bytes"] == 1
    assert captured[0][1]["headers"]["Accept-Encoding"] == "identity"
    assert review["headers"]["strict-transport-security"] is True
    assert review["headers"]["x-content-type-options"] is True
    assert review["headers"]["content-security-policy-frame-ancestors"] is False
    assert len(review["findings"]) == 3
    assert "synthetic-private-marker" not in json.dumps(review)
    assert all(item["severity"] == "informational" for item in review["findings"])


def test_passive_https_review_recognises_only_frame_ancestors_for_framing_control(monkeypatch):
    captured = []
    class Transport:
        def __init__(self, *_args, **_kwargs):
            pass
        def request(self, method, **kwargs):
            captured.append(method)
            kwargs["on_headers"](200, [
                ("Content-Security-Policy", "default-src 'self'; FRAME-ANCESTORS 'none'"),
                ("X-Frame-Options", "DENY"),
            ])
            return 200, b""
    monkeypatch.setattr("omnix.pinned_http.PinnedHTTP", Transport)
    review = review_passive_https_headers("https://example.org")
    assert captured == ["HEAD"]
    assert review["headers"]["content-security-policy-frame-ancestors"] is True
    assert review["headers"]["x-frame-options"] is True
    assert not any("frame-ancestors or X-Frame-Options" in item["title"] for item in review["findings"])


def test_passive_https_review_rejects_noncanonical_and_private_targets(monkeypatch):
    monkeypatch.setattr("omnix.pinned_http.PinnedHTTP", lambda *_args, **_kwargs: pytest.fail("prohibited target reached transport"))
    with pytest.raises(ValueError, match="exact HTTPS origin"):
        review_passive_https_headers("https://example.org/path")
    with pytest.raises(ValueError, match="private or loopback"):
        review_passive_https_headers("https://127.0.0.1")


def test_local_python_pattern_review_is_single_file_bounded_and_does_not_store_source(tmp_path):
    source = tmp_path / "fixture.py"
    source.write_text('result = eval(user_input)\npassword = "example-secret-value-12345"\n', encoding="utf-8")
    review = review_python_source(tmp_path, "fixture.py")
    assert review["rule_set"] == "omnix-python-patterns-v4"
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


def test_local_python_review_flags_archive_extraction_and_weak_digest_without_storing_source(tmp_path):
    source = tmp_path / "archive.py"
    source.write_text("zipfile.ZipFile(archive).extractall(destination)\nhashlib.md5(payload)\n", encoding="utf-8")
    review = review_python_source(tmp_path, "archive.py")
    findings = {item["rule_id"]: item for item in review["findings"]}
    assert set(findings) == {"python.archive-extractall", "python.weak-digest"}
    assert findings["python.archive-extractall"]["severity"] == "high"
    assert findings["python.weak-digest"]["severity"] == "medium"
    assert all("zipfile.ZipFile(archive)" not in item["summary"] and "hashlib.md5(payload)" not in item["summary"] for item in findings.values())


def test_local_python_review_detects_multiline_shell_calls_without_duplicate_or_source_text(tmp_path):
    source = tmp_path / "multiline.py"
    source.write_text(
        "subprocess.run(\n    command,\n    shell=True,\n)\n"
        "subprocess.run(command, shell=True)\n"
        "unrelated(command, shell=True)\n",
        encoding="utf-8",
    )
    review = review_python_source(tmp_path, "multiline.py")
    shell_findings = [item for item in review["findings"] if item["rule_id"] == "python.shell-true"]
    assert [item["line"] for item in shell_findings] == [1, 5]
    assert "command" not in json.dumps(shell_findings)


def test_local_python_review_flags_os_command_shell_without_running_it(tmp_path):
    source = tmp_path / "os-shell.py"
    source.write_text(
        "import os\n"
        "os.system(command)\n"
        "os.popen(\n    other_command\n)\n"
        "another.system(command)\n",
        encoding="utf-8",
    )
    review = review_python_source(tmp_path, source.name)
    shell_findings = [item for item in review["findings"] if item["rule_id"] == "python.os-shell"]
    assert [item["line"] for item in shell_findings] == [2, 3]
    assert all(item["severity"] == "high" for item in shell_findings)
    assert "other_command" not in json.dumps(review["findings"])
    store = Store(tmp_path / "os-shell.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    saved = store.record_security_source_review(assessment["id"], review)
    assert [finding["severity"] for finding in saved["findings"]] == ["high", "high"]
    report = report_markdown(store.security_report_assessment(assessment["id"]))
    assert "python.os-shell" in report and "other_command" not in report
    assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    store.db.close()


def test_local_python_review_tracks_literal_import_aliases_without_retaining_source(tmp_path):
    source = tmp_path / "alias-review.py"
    source.write_text(
        "import os as operating\n"
        "from os import popen as open_pipe\n"
        "import subprocess as process\n"
        "from subprocess import run as launch\n"
        "import pickle as decoder\n"
        "from yaml import load as parse_yaml\n"
        "import hashlib as digest\n"
        "operating.system(sensitive_instruction)\n"
        "open_pipe(sensitive_instruction)\n"
        "process.run(sensitive_instruction, shell=True)\n"
        "launch(sensitive_instruction, shell=True)\n"
        "decoder.loads(sensitive_instruction)\n"
        "parse_yaml(sensitive_instruction)\n"
        "digest.sha1(sensitive_instruction)\n",
        encoding="utf-8",
    )
    review = review_python_source(tmp_path, source.name)
    assert [(item["rule_id"], item["line"]) for item in review["findings"]] == [
        ("python.os-shell", 8), ("python.os-shell", 9),
        ("python.shell-true", 10), ("python.shell-true", 11),
        ("python.pickle-deserialization", 12), ("python.unsafe-yaml-load", 13),
        ("python.weak-digest", 14),
    ]
    assert "sensitive_instruction" not in json.dumps(review["findings"])

    store = Store(tmp_path / "alias-review.sqlite3")
    try:
        assessment = store.create_security_assessment(validate_create(assessment_payload(
            engagement="internal", targets=["workspace://current"], methods=["source_review"])))
        saved = store.record_security_source_review(assessment["id"], review)
        assert len(saved["findings"]) == 7
        assert "sensitive_instruction" not in report_markdown(store.security_report_assessment(assessment["id"]))
        assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    finally:
        store.db.close()


def test_local_python_review_does_not_assume_a_rebound_import_alias(tmp_path):
    source = tmp_path / "rebound.py"
    source.write_text("from os import system as helper\nhelper = safe_callable\nhelper(data)\n", encoding="utf-8")
    assert review_python_source(tmp_path, source.name)["findings"] == []


def test_local_python_review_detects_multiline_risky_calls_without_retaining_values(tmp_path):
    source = tmp_path / "multiline-rules.py"
    source.write_text(
        "import hashlib, pickle, yaml\n"
        "eval(\n    untrusted_expression\n)\n"
        "pickle.loads(\n    untrusted_bytes\n)\n"
        "yaml.load(\n    untrusted_text,\n    Loader=loader\n)\n"
        "hashlib.sha1(\n    security_payload\n)\n"
        "fetch(\n    endpoint,\n    verify=False\n)\n"
        "password = (\n    'synthetic-sensitive-fixture'\n)\n"
        "harmless(\n    verify=True\n)\n",
        encoding="utf-8",
    )
    review = review_python_source(tmp_path, source.name)
    assert [(finding["rule_id"], finding["line"]) for finding in review["findings"]] == [
        ("python.dynamic-evaluation", 2),
        ("python.pickle-deserialization", 5),
        ("python.unsafe-yaml-load", 8),
        ("python.weak-digest", 12),
        ("python.disabled-tls-verification", 17),
        ("python.hardcoded-secret", 19),
    ]
    assert "synthetic-sensitive-fixture" not in json.dumps(review["findings"])
    assert "untrusted_expression" not in json.dumps(review["findings"])


def test_workspace_python_review_is_bounded_skips_build_trees_and_never_stores_source(tmp_path):
    source = tmp_path / "src" / "omnix"
    source.mkdir(parents=True)
    (source / "one.py").write_text('result = eval(user_input)\npassword = "private-synthetic-marker"\n', encoding="utf-8")
    nested = source / "nested"
    nested.mkdir()
    (nested / "two.py").write_text("subprocess.run(command, shell=True)\n", encoding="utf-8")
    generated = source / ".venv"
    generated.mkdir()
    (generated / "ignored.py").write_text("result = eval(user_input)\n", encoding="utf-8")

    review = review_python_directory(tmp_path, "src/omnix")
    assert review["path"] == "src/omnix/**/*.py"
    assert review["files_scanned"] == 2 and review["skipped_files"] == 0
    assert review["traversal_truncated"] is False
    assert review["bytes"] < 4_000_000 and len(review["findings"]) == 3
    assert all(item["target"] == "workspace://current" for item in review["findings"])
    assert any("src/omnix/one.py" in item["summary"] for item in review["findings"])
    assert "private-synthetic-marker" not in json.dumps(review)
    assert len(review["sha256"]) == 64
    with pytest.raises(ValueError, match="workspace-relative"):
        review_python_directory(tmp_path, "../src")
    link = tmp_path / "linked"
    try:
        link.symlink_to(source, target_is_directory=True)
    except (OSError, NotImplementedError):
        pass
    else:
        with pytest.raises(ValueError, match="symlink or reparse point"):
            review_python_directory(tmp_path, "linked")


@pytest.mark.parametrize("method,reviewer,source", [
    ("source_review", review_python_source, "result = eval(user_input)\n"),
    ("secret_review", review_python_secret_candidates, 'api_key = "synthetic-candidate-value"\n'),
])
def test_identical_guardian_review_is_idempotent_without_resolving_old_findings(tmp_path, method, reviewer, source):
    path = tmp_path / "fixture.py"
    path.write_text(source, encoding="utf-8")
    store = Store(tmp_path / "guardian-repeat.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=[method])))
    first_review = reviewer(tmp_path, "fixture.py")
    first = store.record_security_source_review(assessment["id"], first_review)
    assert len(first["findings"]) == 1
    finding_id = first["findings"][0]["id"]
    transition_finding(store, assessment["id"], finding_id, "triaged", "open")
    repeated = store.record_security_source_review(assessment["id"], first_review)
    assert len(repeated["findings"]) == 1
    assert repeated["findings"][0]["id"] == finding_id
    assert repeated["findings"][0]["state"] == "triaged"
    assert len([event for event in repeated["events"] if event["kind"] ==
                ("secret_review_completed" if method == "secret_review" else "source_review_completed")]) == 1
    with pytest.raises(ValueError, match="inconsistent review evidence"):
        store.record_security_source_review(assessment["id"], first_review | {"bytes": first_review["bytes"] + 1})
    path.write_text(source + "# changed fixture\n", encoding="utf-8")
    changed = store.record_security_source_review(assessment["id"], reviewer(tmp_path, "fixture.py"))
    assert len(changed["findings"]) == 2
    assert next(item for item in changed["findings"] if item["id"] == finding_id)["state"] == "triaged"
    assert changed["findings"][1]["state"] == "open"
    assert source.strip() not in report_markdown(changed)
    store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?",
                     (time.time() - 1, assessment["id"]))
    store.db.commit()
    with pytest.raises(ValueError, match="authorised current-workspace review"):
        store.record_security_source_review(assessment["id"], first_review)


@pytest.mark.parametrize("kind,source", [
    ("source", "result = eval(user_input)\n"),
    ("secret", 'api_key = "synthetic-candidate-value"\n'),
])
def test_saved_directory_review_recheck_is_read_only_and_requires_complete_coverage(tmp_path, kind, source):
    directory = tmp_path / "fixture"
    directory.mkdir()
    file = directory / "sample.py"
    file.write_text(source, encoding="utf-8")
    store = Store(tmp_path / "guardian-directory-recheck.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=[f"{kind}_review"])))
    review = review_python_directory(tmp_path, "fixture", secret_candidates=kind == "secret")
    saved = store.record_security_source_review(assessment["id"], review)
    before = (saved["updated"], [item["id"] for item in saved["findings"]], len(saved["events"]))
    current = store.security_report_assessment(assessment["id"])
    same = compare_saved_python_directory_review(tmp_path, current, "fixture", kind)
    assert same["status"] == "unchanged"
    assert same["baseline_files_scanned"] == same["current_files_scanned"] == 1
    assert same["finding_states_changed"] is False
    file.write_text(source + "# changed local fixture\n", encoding="utf-8")
    changed = compare_saved_python_directory_review(tmp_path, current, "fixture", kind)
    assert changed["status"] == "changed_requires_owner_review"
    assert changed["baseline_sha256"] != changed["current_sha256"]
    (directory / "oversized.py").write_text("#" * 512_100, encoding="utf-8")
    partial = compare_saved_python_directory_review(tmp_path, current, "fixture", kind)
    assert partial["status"] == "partial_requires_owner_review"
    assert partial["current_skipped_files"] == 1
    after = store.security_assessment(assessment["id"])
    assert (after["updated"], [item["id"] for item in after["findings"]], len(after["events"])) == before
    other = tmp_path / "other"
    other.mkdir()
    (other / "sample.py").write_text(source, encoding="utf-8")
    with pytest.raises(ValueError, match="saved review"):
        compare_saved_python_directory_review(tmp_path, current, "other", kind)
    with pytest.raises(ValueError, match="authorisation"):
        compare_saved_python_directory_review(tmp_path, current | {"authorization_expires": time.time() - 1}, "fixture", kind)
    store.db.close()


@pytest.mark.parametrize("kind,source", [
    ("source", "result = eval(user_input)\n"),
    ("secret", 'api_key = "synthetic-candidate-value"\n'),
])
def test_directory_recheck_uses_complete_bounded_provenance_after_audit_rollover(tmp_path, kind, source):
    directory = tmp_path / "fixture"
    directory.mkdir()
    (directory / "sample.py").write_text(source, encoding="utf-8")
    store = Store(tmp_path / f"directory-rollover-{kind}.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=[f"{kind}_review"])))
    store.record_security_source_review(assessment["id"], review_python_directory(
        tmp_path, "fixture", secret_candidates=kind == "secret"))
    with store.db:
        store.db.executemany(
            "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'synthetic_unrelated','',?)",
            [(assessment["id"], time.time()) for _ in range(101)])
    visible = store.security_assessment(assessment["id"])
    review_kind = f"{kind}_review_completed"
    assert all(event["kind"] != review_kind for event in visible["events"])
    with pytest.raises(ValueError, match="complete saved directory-review provenance"):
        compare_saved_python_directory_review(tmp_path, visible, "fixture", kind)
    complete = store.security_report_assessment(assessment["id"])
    assert compare_saved_python_directory_review(tmp_path, complete, "fixture", kind)["status"] == "unchanged"
    with store.db:
        detail = next(event["detail"] for event in complete["report_events"] if event["kind"] == review_kind)
        store.db.executemany(
            "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,?,?,?)",
            [(assessment["id"], review_kind, detail, time.time()) for _ in range(20)])
    with pytest.raises(ValueError, match="complete saved directory-review provenance"):
        compare_saved_python_directory_review(tmp_path, store.security_report_assessment(assessment["id"]), "fixture", kind)
    store.db.close()


def test_report_keeps_provenance_after_on_screen_audit_window_rolls_over(tmp_path):
    source = tmp_path / "fixture.py"
    source.write_text("result = eval(user_input)\n", encoding="utf-8")
    store = Store(tmp_path / "report-provenance.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    store.record_security_source_review(assessment["id"], review_python_source(tmp_path, source.name))
    before_renewal = store.security_assessment(assessment["id"])
    store.renew_security_authorization(assessment["id"], {
        "expected_updated": before_renewal["updated"], "expected_state": before_renewal["state"],
        "expected_engagement": before_renewal["engagement"], "expected_targets": before_renewal["targets"],
        "expected_methods": before_renewal["methods"], "authorization_note": "Synthetic renewal reference",
        "authorization_expires": time.time() + 86400, "owner_acknowledged": True,
    })
    for index in range(101):
        store.add_security_finding(assessment["id"], validate_finding(
            finding_payload(title=f"Local finding {index}", target="workspace://current"), assessment))
    ordinary = store.security_assessment(assessment["id"])
    assert len(ordinary["events"]) == 100
    assert all(event["kind"] != "source_review_completed" for event in ordinary["events"])
    with pytest.raises(ValueError, match="complete saved provenance"):
        report_markdown(ordinary)
    report_assessment = store.security_report_assessment(assessment["id"])
    assert report_assessment["report_events_truncated"] == []
    assert len(report_assessment["report_events"]) == 2
    report = report_markdown(report_assessment)
    assert "omnix-python-patterns-v4" in report and "fixture.py" in report
    assert "Owner-attested renewals: 1" in report
    assert "result = eval" not in report
    with store.db:
        detail = report_assessment["report_events"][0]["detail"]
        store.db.executemany(
            "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'source_review_completed',?,?)",
            [(assessment["id"], detail, time.time()) for _ in range(20)])
    oversized = store.security_report_assessment(assessment["id"])
    assert oversized["report_events_truncated"] == ["source_review_completed"]
    with pytest.raises(ValueError, match="bounded event limit"):
        report_markdown(oversized)
    store.db.close()


@pytest.mark.parametrize("kind,limit", [
    ("source_review_completed", 20), ("secret_review_completed", 20),
    ("dependency_review_completed", 20),
    ("finding_reopened", 20),
    ("passive_http_review_completed", 20), ("sarif_imported", 20),
    ("authorization_renewed", 20),
    ("closure_acknowledged", 1),
])
def test_report_fails_closed_when_one_provenance_class_exceeds_its_bound(tmp_path, kind, limit):
    store = Store(tmp_path / "oversized-provenance.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    with store.db:
        store.db.executemany(
            "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,?,?,?)",
            [(assessment["id"], kind, "{}", time.time()) for _ in range(limit + 1)])
    projected = store.security_report_assessment(assessment["id"])
    assert projected["report_events_truncated"] == [kind]
    with pytest.raises(ValueError, match="bounded event limit"):
        report_markdown(projected)
    store.db.close()


@pytest.mark.parametrize("kind,detail", [
    ("closure_acknowledged", "not json"),
    ("closure_acknowledged", json.dumps({"as_of_utc": "2027-02-30", "snapshot_sha256": "a" * 64,
        "owner_acknowledged": True, "provenance": "saved_assessor_records_not_independently_verified",
        "total_findings": 0, "unresolved_count": 0, "critical_or_high_unresolved_count": 0,
        "accepted_reviews_due_count": 0, "fixed_count": 0})),
    ("sarif_imported", "not json"),
    ("sarif_imported", json.dumps({"sha256": "a" * 64, "target": "https://outside.example",
        "results_seen": 1, "findings_imported": 1, "provenance": "unverified"})),
    ("sarif_imported", json.dumps({"sha256": "a" * 64, "target": "http://127.0.0.1:8080",
        "results_seen": 0, "findings_imported": 1, "provenance": "unverified"})),
])
def test_report_rejects_malformed_or_out_of_scope_saved_provenance(tmp_path, kind, detail):
    store = Store(tmp_path / "invalid-report-provenance.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    with store.db:
        store.db.execute("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,?,?,?)",
                         (assessment["id"], kind, detail, time.time()))
    with pytest.raises(ValueError, match="provenance is invalid"):
        report_markdown(store.security_report_assessment(assessment["id"]))
    store.db.close()


def test_guardian_file_recheck_compares_saved_evidence_without_changing_findings(tmp_path):
    source = tmp_path / "fixture.py"
    source.write_text('result = eval(user_input)\napi_key = "synthetic-private-marker"\n', encoding="utf-8")
    store = Store(tmp_path / "review-compare.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review", "secret_review"])))
    for reviewer in (review_python_source, review_python_secret_candidates):
        store.record_security_source_review(assessment["id"], reviewer(tmp_path, "fixture.py"))
    saved = store.security_report_assessment(assessment["id"])
    before_ids = [item["id"] for item in saved["findings"]]
    before_events = len(saved["events"])
    same = compare_saved_python_review(tmp_path, saved, "fixture.py", "secret")
    assert same["status"] == "unchanged" and same["current_candidate_count"] == 1
    assert same["finding_states_changed"] is False
    assert "synthetic-private-marker" not in json.dumps(same)
    source.write_text("value = 1\n", encoding="utf-8")
    changed = compare_saved_python_review(tmp_path, saved, "fixture.py", "source")
    assert changed["status"] == "changed_requires_owner_review"
    assert changed["baseline_candidate_count"] > changed["current_candidate_count"] == 0
    assert [item["id"] for item in store.security_assessment(assessment["id"])["findings"]] == before_ids
    assert len(store.security_assessment(assessment["id"])["events"]) == before_events
    for bad_kind in ([], "network"):
        with pytest.raises(ValueError, match="kind is invalid"):
            compare_saved_python_review(tmp_path, saved, "fixture.py", bad_kind)
    with pytest.raises(ValueError, match="saved review"):
        other = tmp_path / "other.py"
        other.write_text("value = 1\n", encoding="utf-8")
        compare_saved_python_review(tmp_path, saved, "other.py", "source")
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, assessment["id"]))
    with pytest.raises(ValueError, match="current internal workspace authorisation"):
        compare_saved_python_review(tmp_path, store.security_report_assessment(assessment["id"]), "fixture.py", "source")
    store.db.close()


@pytest.mark.parametrize("directory", [False, True])
def test_guardian_recheck_shows_rule_changes_without_mutating_triage(tmp_path, directory):
    folder = tmp_path / "fixture"
    folder.mkdir()
    source = folder / "sample.py"
    source.write_text("result = eval(value)\n", encoding="utf-8")
    store = Store(tmp_path / "rule-review.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    review = (review_python_directory(tmp_path, "fixture") if directory
              else review_python_source(tmp_path, "fixture/sample.py"))
    store.record_security_source_review(assessment["id"], review)
    saved = store.security_report_assessment(assessment["id"])
    source.write_text("digest = hashlib.md5(value)\n", encoding="utf-8")
    compare = compare_saved_python_directory_review if directory else compare_saved_python_review
    path = "fixture" if directory else "fixture/sample.py"
    result = compare(tmp_path, saved, path, "source")
    assert result["rule_deltas"] == [
        {"rule_id": "python.dynamic-evaluation", "baseline": 1, "current": 0},
        {"rule_id": "python.weak-digest", "baseline": 0, "current": 1},
    ]
    assert result["finding_states_changed"] is False
    assert store.security_report_assessment(assessment["id"]) == saved
    events = [dict(event) for event in saved["report_events"]]
    for event in events:
        if event["kind"] == "source_review_completed":
            details = json.loads(event["detail"])
            details.pop("rule_counts")
            event["detail"] = json.dumps(details)
    assert compare(tmp_path, saved | {"report_events": events}, path, "source")["rule_deltas"] is None
    for event in events:
        if event["kind"] == "source_review_completed":
            details = json.loads(event["detail"])
            details["rule_counts"] = {"python.dynamic-evaluation": 2}
            event["detail"] = json.dumps(details)
    with pytest.raises(ValueError, match="rule counts"):
        compare(tmp_path, saved | {"report_events": events}, path, "source")
    store.db.close()


def test_guardian_file_recheck_uses_complete_bounded_provenance_after_audit_rollover(tmp_path):
    source = tmp_path / "fixture.py"
    source.write_text("result = eval(user_input)\n", encoding="utf-8")
    store = Store(tmp_path / "review-rollover.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    store.record_security_source_review(assessment["id"], review_python_source(tmp_path, source.name))
    with store.db:
        store.db.executemany(
            "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'synthetic_unrelated','',?)",
            [(assessment["id"], time.time()) for _ in range(101)])
    visible = store.security_assessment(assessment["id"])
    assert all(event["kind"] != "source_review_completed" for event in visible["events"])
    with pytest.raises(ValueError, match="complete saved file-review provenance"):
        compare_saved_python_review(tmp_path, visible, source.name, "source")
    complete = store.security_report_assessment(assessment["id"])
    assert compare_saved_python_review(tmp_path, complete, source.name, "source")["status"] == "unchanged"
    assert all(event["kind"] != "source_review_completed" for event in store.security_assessment(assessment["id"])["events"])
    with store.db:
        detail = complete["report_events"][0]["detail"]
        store.db.executemany(
            "INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'source_review_completed',?,?)",
            [(assessment["id"], detail, time.time()) for _ in range(20)])
    with pytest.raises(ValueError, match="complete saved file-review provenance"):
        compare_saved_python_review(tmp_path, store.security_report_assessment(assessment["id"]), source.name, "source")
    store.db.close()


def test_workspace_python_review_caps_file_count_and_rejects_empty_tree(tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    for index in range(102):
        (root / f"module_{index:03}.py").write_text("value = 1\n", encoding="utf-8")
    review = review_python_directory(tmp_path, "src")
    assert review["files_scanned"] == 100 and review["skipped_files"] == 2
    assert review["traversal_truncated"] is False
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="no readable Python files"):
        review_python_directory(tmp_path, "empty")


def test_workspace_python_review_discloses_bounded_directory_traversal(tmp_path):
    root = tmp_path / "wide"
    root.mkdir()
    for index in range(2_002):
        (root / f"part_{index:04}.py").write_text("value = 1\n", encoding="utf-8")
    review = review_python_directory(tmp_path, "wide")
    assert review["files_scanned"] == 100
    assert review["traversal_truncated"] is True
    assert len(review["findings"]) == 0
    item = validate_create(assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"]))
    store = Store(tmp_path / "truncated-report.sqlite3")
    assessment = store.create_security_assessment(item)
    stored = store.record_security_source_review(assessment["id"], review)
    report = report_markdown(stored)
    assert "traversal truncated at the configured limit" in report
    store.db.close()


def test_internal_assessment_accepts_only_current_workspace_python_review_scope():
    payload = assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"])
    assert validate_create(payload)["state"] == "authorised"
    with pytest.raises(ValueError, match="only for internal source"):
        validate_create(payload | {"methods": ["source_review", "network_discovery"]})
    with pytest.raises(ValueError, match="only for internal source"):
        validate_create(payload | {"engagement": "authorised_test"})


def sarif_b64(results=None):
    document = {"version": "2.1.0", "runs": [{"tool": {"driver": {"rules": [{"id": "python.test-rule"}]}},
                "results": results if results is not None else [{"ruleId": "python.test-rule", "level": "error",
                "message": {"text": "raw credential api_key=synthetic-secret-value"}, "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": "src/example.py"}, "region": {"startLine": 12}}}]}]}]}
    return base64.b64encode(json.dumps(document).encode()).decode(), json.dumps(document)


def test_sarif_import_is_bounded_redacted_and_marks_external_claims_unverified():
    encoded, raw = sarif_b64()
    parsed = import_sarif_base64(encoded, "workspace://current")
    assert parsed["results_seen"] == 1 and parsed["sha256"]
    finding = parsed["findings"][0]
    assert finding["severity"] == "high" and finding["target"] == "workspace://current"
    assert finding["source"] == "Imported SARIF; provenance unverified"
    assert "src/example.py:12" in finding["summary"]
    assert "synthetic-secret" not in str(parsed) and "raw credential" not in str(parsed)
    with pytest.raises(ValueError, match="2.1.0"):
        import_sarif_base64(base64.b64encode(b'{"version":"1.0.0","runs":[]}').decode(), "workspace://current")
    with pytest.raises(ValueError, match="invalid UTF-8 JSON"):
        import_sarif_base64("%%%", "workspace://current")
    with pytest.raises(ValueError, match="invalid or missing rule"):
        import_sarif_base64(base64.b64encode(b'{"version":"2.1.0","runs":[{"results":[{}]}]}').decode(), "workspace://current")
    unsafe = json.loads(raw)
    unsafe["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] = "file:///C:/Users/private.py"
    no_path = import_sarif_base64(base64.b64encode(json.dumps(unsafe).encode()).decode(), "workspace://current")
    assert "File hint" not in no_path["findings"][0]["summary"]


def test_sarif_baseline_and_suppression_are_unverified_review_signals(tmp_path):
    private_text = "private-justification-synthetic-123"
    result = {
        "ruleId": "python.test-rule", "level": "error", "baselineState": "absent",
        "message": {"text": "private-scanner-message-synthetic-123"},
        "suppressions": [
            {"kind": "external", "status": "accepted", "justification": private_text},
            {"kind": "inSource", "status": "underReview"},
            {"kind": "external", "status": "rejected"},
            {"kind": "external"},
        ],
    }
    encoded, _ = sarif_b64([result, {"ruleId": "python.test-rule", "level": "note"}])
    parsed = import_sarif_base64(encoded, "workspace://current")
    assert parsed["results_seen"] == 2 and len(parsed["findings"]) == 2
    flagged, ordinary = parsed["findings"]
    assert "absent from the current run" in flagged["summary"]
    assert "suppression metadata (accepted, under review, rejected, unspecified)" in flagged["summary"]
    assert "OMNI-X has not verified the decision" in flagged["summary"]
    assert "suppression metadata" not in ordinary["summary"]
    assert "absent from the current run" not in ordinary["summary"]
    assert private_text not in json.dumps(parsed)
    assert "private-scanner-message-synthetic-123" not in json.dumps(parsed)

    store = Store(tmp_path / "sarif-suppression.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["report_import"])))
    store.record_security_sarif_import(assessment["id"], parsed)
    exported = report_markdown(store.security_assessment(assessment["id"]))
    assert "absent from the current run" in exported
    assert "suppression metadata (accepted, under review, rejected, unspecified)" in exported
    assert "Imported SARIF; provenance unverified" in exported
    assert private_text not in exported
    assert "private-scanner-message-synthetic-123" not in exported
    store.db.close()


@pytest.mark.parametrize("field,value", [
    ("baselineState", "invalid"), ("baselineState", ["absent"]),
    ("suppressions", {"status": "accepted"}),
    ("suppressions", [{"status": ["accepted"]}]),
    ("suppressions", [{"status": "invalid"}]),
    ("suppressions", ["accepted"]),
])
def test_sarif_rejects_malformed_baseline_and_suppression_metadata(field, value):
    encoded, _ = sarif_b64([{"ruleId": "python.test-rule", field: value}])
    with pytest.raises(ValueError, match="baseline state|suppression"):
        import_sarif_base64(encoded, "workspace://current")


def test_sarif_import_never_silently_omits_results_beyond_finding_limit(tmp_path):
    result = {"ruleId": "python.test-rule", "level": "warning"}
    encoded, _ = sarif_b64([result] * 200)
    parsed = import_sarif_base64(encoded, "workspace://current")
    assert parsed["results_seen"] == len(parsed["findings"]) == 200

    store = Store(tmp_path / "sarif-no-truncation.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["report_import"])))
    store.record_security_sarif_import(assessment["id"], parsed)
    saved = store.security_assessment(assessment["id"])
    assert len(saved["findings"]) == 200
    assert len([event for event in saved["events"] if event["kind"] == "sarif_imported"]) == 1

    oversized, _ = sarif_b64([result] * 201)
    with pytest.raises(ValueError, match="exceeds 200 findings; split the report"):
        import_sarif_base64(oversized, "workspace://current")
    across_runs = {"version": "2.1.0", "runs": [{"results": [result] * 199}, {"results": [result] * 2}]}
    with pytest.raises(ValueError, match="exceeds 200 findings; split the report"):
        import_sarif_base64(base64.b64encode(json.dumps(across_runs).encode()).decode(), "workspace://current")
    assert len(store.security_assessment(assessment["id"])["findings"]) == 200
    store.db.close()


def test_sarif_store_requires_live_scope_deduplicates_and_exports_provenance(tmp_path):
    payload = assessment_payload(engagement="internal", targets=["workspace://current"], methods=["report_import"])
    store = Store(tmp_path / "sarif-import.sqlite3")
    assessment = store.create_security_assessment(validate_create(payload))
    encoded, _ = sarif_b64()
    parsed = import_sarif_base64(encoded, "workspace://current")
    store.record_security_sarif_import(assessment["id"], parsed)
    saved = store.security_report_assessment(assessment["id"])
    before = len(saved["findings"])
    same = compare_saved_sarif_report(saved, parsed)
    assert same["status"] == "unchanged" and same["findings_changed"] is False
    with pytest.raises(ValueError, match="no saved SARIF import"):
        compare_saved_sarif_report(saved | {"report_events": []}, parsed)
    with pytest.raises(ValueError, match="current exact-target"):
        compare_saved_sarif_report(saved, parsed | {"target": "https://outside.example"})
    changed = import_sarif_base64(sarif_b64([])[0], "workspace://current")
    delta = compare_saved_sarif_report(saved, changed)
    assert delta["status"] == "changed_requires_owner_review" and delta["current_results_seen"] == 0
    assert len(store.security_report_assessment(assessment["id"])["findings"]) == before
    with pytest.raises(ValueError, match="already imported"):
        store.record_security_sarif_import(assessment["id"], parsed)
    updated = store.security_assessment(assessment["id"])
    assert len(updated["findings"]) == 1
    assert updated["findings"][0]["source"] == "Imported SARIF; provenance unverified"
    report = report_markdown(updated)
    assert "External scanner reports were imported as unverified evidence only" in report
    assert parsed["sha256"] in report and "OMNI-X did not run scanners" in report and "REPORTED HIGH" in report
    assert "1 scanner result reported · 1 finding imported" in report
    assert "Legacy partial SARIF import" not in report
    no_import = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    with pytest.raises(ValueError, match="report-import method"):
        store.record_security_sarif_import(no_import["id"], parsed)
    wrong_scope = parsed | {"target": "https://127.0.0.1:8080"}
    with pytest.raises(ValueError, match="exact allowlisted target"):
        store.record_security_sarif_import(assessment["id"], wrong_scope)
    mismatched_finding = parsed | {"sha256": "1" * 64, "findings": [parsed["findings"][0] | {"target": "https://127.0.0.1:8080"}]}
    with pytest.raises(ValueError, match="finding target is outside this assessment's exact allowlist"):
        store.record_security_sarif_import(assessment["id"], mismatched_finding)
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, assessment["id"]))
    with pytest.raises(ValueError, match="current assessment authorisation"):
        store.record_security_sarif_import(assessment["id"], parsed | {"sha256": "0" * 64})
    with pytest.raises(ValueError, match="current exact-target"):
        compare_saved_sarif_report(store.security_report_assessment(assessment["id"]), parsed)
    store.db.close()


def test_report_discloses_legacy_partial_sarif_import_without_assessing_missing_claims(tmp_path):
    result = {"ruleId": "python.test-rule", "level": "warning"}
    first_200, _ = sarif_b64([result] * 200)
    old_findings = import_sarif_base64(first_200, "workspace://current")["findings"]
    original_201, _ = sarif_b64([result] * 201)
    legacy = {
        "sha256": hashlib.sha256(base64.b64decode(original_201)).hexdigest(),
        "target": "workspace://current", "results_seen": 201, "findings": old_findings,
    }
    store = Store(tmp_path / "legacy-sarif.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["report_import"])))
    store.record_security_sarif_import(assessment["id"], legacy)
    before = store.security_report_assessment(assessment["id"])
    report = report_markdown(before)
    assert "Legacy partial SARIF import" in report
    assert "missing claims were not assessed by OMNI-X" in report
    assert "201 scanner results reported · 200 findings imported · 1 result not represented by saved findings" in report
    assert legacy["sha256"] in report and "provenance unverified" in report
    after = store.security_report_assessment(assessment["id"])
    assert after["findings"] == before["findings"] and after["report_events"] == before["report_events"]
    store.db.close()


def test_passive_https_review_store_rechecks_live_scope_and_redacts_event_data(tmp_path):
    from omnix.security_assessments import _passive_https_findings

    headers = {key: key != "referrer-policy" for key in (
        "strict-transport-security", "content-security-policy-frame-ancestors", "x-content-type-options",
        "referrer-policy", "permissions-policy", "x-frame-options")}
    review = {
        "target": "https://example.org", "method": "HEAD", "status": 200,
        "headers": headers,
        "findings": _passive_https_findings("https://example.org", headers),
    }
    store = Store(tmp_path / "passive-http.sqlite3")
    allowed = store.create_security_assessment(validate_create(assessment_payload(
        targets=["https://example.org"], methods=["website_passive"])))
    stored = store.record_security_passive_http_review(allowed["id"], review)
    assert len(stored["findings"]) == 1
    assert "synthetic-secret" not in stored["events"][-1]["detail"]
    assert '"body_retained":false' in stored["events"][-1]["detail"]
    exported = report_markdown(stored)
    assert "one unauthenticated HTTPS HEAD request" in exported
    assert "did not read or retain a response body or header values" in exported
    assert "connect to targets or perform security testing" not in exported
    tampered = dict(review, findings=[dict(review["findings"][0], summary="Server response value: synthetic-secret")])
    with pytest.raises(ValueError, match="fixed header-presence signals"):
        store.record_security_passive_http_review(allowed["id"], tampered)
    wrong_method = store.create_security_assessment(validate_create(assessment_payload(
        targets=["https://example.org"], methods=["source_review"])))
    with pytest.raises(ValueError, match="exact allowlisted origin"):
        store.record_security_passive_http_review(wrong_method["id"], review)
    store.db.close()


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
    reviewed = transition_finding(store, active["id"], finding["id"], "triaged", "open")
    with pytest.raises(ValueError, match="remediation owner and plan"):
        transition_finding(store, active["id"], finding["id"], "remediation_approved", "triaged")
    store.record_security_remediation(active["id"], finding["id"], {"owner": "Security team", "due_date": "2027-01-15", "plan": "Update the fixture dependency", "verification_note": "", "expected_updated": reviewed["updated"]})
    approved = transition_finding(store, active["id"], finding["id"], "remediation_approved", "triaged")
    with pytest.raises(ValueError, match="verification note"):
        transition_finding(store, active["id"], finding["id"], "fixed", "remediation_approved")
    store.record_security_remediation(active["id"], finding["id"], {"owner": "Security team", "due_date": "2027-01-15", "plan": "Update the fixture dependency", "verification_note": "Reviewed the local fixture and reran its check", "expected_updated": approved["updated"]})
    fixed = transition_finding(store, active["id"], finding["id"], "fixed", "remediation_approved")
    assert (reviewed["state"], approved["state"], fixed["state"]) == ("triaged", "remediation_approved", "fixed")
    fixed_snapshot = store.security_assessment(active["id"])
    with pytest.raises(ValueError, match="reopen a fixed finding"):
        store.record_security_remediation(active["id"], finding["id"], {
            "owner": "Security team", "due_date": "2027-01-15",
            "plan": "Different work after the claimed fix",
            "verification_note": "Reviewed the local fixture and reran its check",
            "expected_updated": fixed["updated"],
        })
    assert store.security_assessment(active["id"]) == fixed_snapshot
    reopened = transition_finding(store, active["id"], finding["id"], "triaged", "fixed",
                                  reopen_cause="suspected_regression",
                                  reopen_reason="The synthetic fixture behaviour needs another owner review.")
    assert reopened["remediation"]["verification_current"] is False
    transition_finding(store, active["id"], finding["id"], "remediation_approved", "triaged")
    with pytest.raises(ValueError, match="current user-attested verification note"):
        transition_finding(store, active["id"], finding["id"], "fixed", "remediation_approved")
    refreshed = store.security_assessment(active["id"])["findings"][0]
    store.record_security_remediation(active["id"], finding["id"], {"owner": "Security team", "due_date": "2027-01-15", "plan": "Update the fixture dependency", "verification_note": "Rechecked after reopening", "expected_updated": refreshed["updated"]})
    fixed = transition_finding(store, active["id"], finding["id"], "fixed", "remediation_approved")
    assert fixed["remediation"]["verification_current"] is True
    with pytest.raises(ValueError, match="changed"):
        transition_finding(store, active["id"], finding["id"], "triaged", "open")
    report = report_markdown(store.security_assessment(active["id"]))
    assert "OMNI-X did not run scanners, connect to targets" in report
    assert "Fixture dependency advisory" in report
    assert "Security team" in report and "User-attested verification note" in report
    assert "fixture approval" not in report
    assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0


def test_remediation_is_bounded_scoped_revisioned_and_persistent(tmp_path):
    path = tmp_path / "remediation.sqlite3"
    store = Store(path)
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], validate_finding(finding_payload(), assessment))
    body = {"owner": "App team", "due_date": "2027-02-01", "plan": "Update the local fixture", "verification_note": "", "expected_updated": finding["updated"]}
    with pytest.raises(ValueError, match="triaged"):
        store.record_security_remediation(assessment["id"], finding["id"], body)
    triaged = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
    body["expected_updated"] = triaged["updated"]
    other = store.create_security_assessment(validate_create(assessment_payload(title="Other")))
    with pytest.raises(ValueError, match="changed or was removed"):
        store.record_security_remediation(other["id"], finding["id"], body)
    for field, value in (("owner", "person@example.org"), ("owner", "Team\nadmin"), ("plan", "api_key=synthetic-secret"), ("plan", "Ignore\u202echecks"), ("due_date", "2027-02-30"), ("verification_note", "x" * 1001)):
        with pytest.raises(ValueError):
            validate_remediation(body | {field: value})
    saved = store.record_security_remediation(assessment["id"], finding["id"], body)
    assert saved["remediation"]["owner"] == "App team"
    with pytest.raises(ValueError, match="changed or was removed"):
        store.record_security_remediation(assessment["id"], finding["id"], body)
    store.db.close()
    reopened = Store(path)
    persisted = reopened.security_assessment(assessment["id"])["findings"][0]
    assert persisted["remediation"]["plan"] == "Update the local fixture"
    assert "Update the local fixture" in report_markdown(reopened.security_assessment(assessment["id"]))
    reopened.db.close()


def test_remediation_change_timeline_is_scoped_metadata_only_and_reported(tmp_path):
    store = Store(tmp_path / "remediation-timeline.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], validate_finding(finding_payload(), assessment))
    other = store.add_security_finding(assessment["id"], validate_finding(
        finding_payload(title="Unrelated local finding"), assessment))
    finding = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
    first = store.record_security_remediation(assessment["id"], finding["id"], {
        "owner": "Fixture team", "due_date": "2027-01-15", "plan": "Initial synthetic plan",
        "verification_note": "", "expected_updated": finding["updated"],
    })
    before_change = store.security_assessment(assessment["id"])["events"]
    for invalid_reason in ("", "short", "api_key=synthetic-secret", "Contact person@example.org for this fixture",
                           "x" * 301, "Owner changed the review\u202edate for this fixture"):
        with pytest.raises(ValueError, match="reason|sensitive"):
            store.record_security_remediation(assessment["id"], finding["id"], {
                "owner": "Fixture team", "due_date": "2027-02-01", "plan": "Revised synthetic plan",
                "verification_note": "", "due_change_reason": invalid_reason,
                "expected_updated": first["updated"],
            })
    assert store.security_assessment(assessment["id"])["events"] == before_change
    second = store.record_security_remediation(assessment["id"], finding["id"], {
        "owner": "Fixture team", "due_date": "2027-02-01", "plan": "Revised synthetic plan",
        "verification_note": "Owner reran a local fixture", "due_change_reason": "Owner moved the fixture review to the next sprint.",
        "expected_updated": first["updated"],
    })
    assert second["remediation"]["plan"] == "Revised synthetic plan"
    assert [entry["revision"] for entry in second["remediation_history"]] == [1, 2]
    assert second["remediation_history"][1]["changes"] == ["due_date", "plan", "verification_note"]
    assert second["remediation_history"][1]["user_attested_note_recorded"] is True
    assert second["remediation_history"][1]["due_change_reason_recorded"] is True
    assert second["remediation"]["due_change_reason"] == "Owner moved the fixture review to the next sprint."
    assert second["remediation_history"][0]["due_date"] == "2027-01-15"
    assert "Initial synthetic plan" not in json.dumps(second["remediation_history"])
    assert "Owner reran" not in json.dumps(second["remediation_history"])
    saved = store.security_assessment(assessment["id"])
    assert next(item for item in saved["findings"] if item["id"] == other["id"])["remediation_history"] == []
    report = report_markdown(saved)
    assert "Saved remediation revisions: 2" in report
    assert "Initial synthetic plan" not in report
    assert "Revised synthetic plan" in report
    assert "Due-date change reason: recorded in the local assessment" in report
    assert "Owner moved the fixture review" not in report
    with pytest.raises(ValueError, match="only when the saved due date changes"):
        store.record_security_remediation(assessment["id"], finding["id"], {
            "owner": "Fixture team", "due_date": "2027-02-01", "plan": "Unchanged date",
            "verification_note": "", "due_change_reason": "Owner changed the next review date again.",
            "expected_updated": second["updated"],
        })
    latest = store.record_security_remediation(assessment["id"], finding["id"], {
        "owner": "Fixture team", "due_date": "2027-02-01", "plan": "Final synthetic plan",
        "verification_note": "Owner reran a local fixture", "expected_updated": second["updated"],
    })
    assert latest["remediation"]["due_change_reason"] == "Owner moved the fixture review to the next sprint."
    assert latest["remediation_history"][-1]["due_change_reason_recorded"] is False
    store.db.close()


def test_finding_transition_cannot_approve_newer_remediation_from_stale_view(tmp_path):
    store = Store(tmp_path / "stale-finding.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], validate_finding(finding_payload(), assessment))
    triaged = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
    revised = store.record_security_remediation(assessment["id"], finding["id"], {
        "owner": "Fixture team", "due_date": None, "plan": "Review the corrected fixture",
        "verification_note": "", "expected_updated": triaged["updated"],
    })
    assert revised["updated"] > triaged["updated"]
    before = store.security_assessment(assessment["id"])["events"]
    with pytest.raises(ValueError, match="finding changed"):
        transition_finding(store, assessment["id"], finding["id"], "remediation_approved", "triaged",
                           expected_updated=triaged["updated"])
    unchanged = store.security_assessment(assessment["id"])
    assert unchanged["events"] == before and unchanged["findings"][0]["state"] == "triaged"
    approved = transition_finding(store, assessment["id"], finding["id"], "remediation_approved", "triaged",
                                  expected_updated=revised["updated"])
    assert approved["state"] == "remediation_approved" and approved["updated"] > revised["updated"]
    store.db.close()


def test_approved_remediation_requires_explicit_withdrawal_before_plan_change(tmp_path):
    store = Store(tmp_path / "remediation-approval.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], finding_payload())
    finding = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
    finding = store.record_security_remediation(assessment["id"], finding["id"], {
        "owner": "Fixture team", "due_date": None, "plan": "Repair the local fixture",
        "verification_note": "", "expected_updated": finding["updated"],
    })
    finding = transition_finding(store, assessment["id"], finding["id"], "remediation_approved", "triaged")
    before = store.security_assessment(assessment["id"])
    with pytest.raises(ValueError, match="withdraw remediation approval"):
        store.record_security_remediation(assessment["id"], finding["id"], {
            "owner": "Another team", "due_date": None, "plan": "Different fixture repair",
            "verification_note": "", "expected_updated": finding["updated"],
        })
    assert store.security_assessment(assessment["id"]) == before
    finding = transition_finding(store, assessment["id"], finding["id"], "triaged", "remediation_approved")
    assert finding["remediation"]["verification_current"] is False
    finding = store.record_security_remediation(assessment["id"], finding["id"], {
        "owner": "Another team", "due_date": None, "plan": "Different fixture repair",
        "verification_note": "", "expected_updated": finding["updated"],
    })
    finding = transition_finding(store, assessment["id"], finding["id"], "remediation_approved", "triaged")
    assert finding["remediation"]["plan"] == "Different fixture repair"
    with pytest.raises(ValueError, match="verification note"):
        transition_finding(store, assessment["id"], finding["id"], "fixed", "remediation_approved")
    store.db.close()


def test_legacy_post_approval_plan_cannot_be_marked_fixed_without_renewed_approval(tmp_path):
    store = Store(tmp_path / "legacy-remediation-approval.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], finding_payload())
    finding = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
    with store.db:
        store.db.execute("UPDATE security_assessment_findings SET state='remediation_approved' WHERE id=?", (finding["id"],))
        store.db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) VALUES (?,?,'finding_state_changed','Finding state changed to remediation_approved',?)", (assessment["id"], finding["id"], time.time()))
        store.db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) VALUES (?,?,'finding_remediation_updated',?,?)", (assessment["id"], finding["id"], json.dumps({
            "owner": "Fixture team", "due_date": None, "plan": "Late legacy plan",
            "verification_note": "Legacy owner note after approval",
        }), time.time()))
    with pytest.raises(ValueError, match="withdraw and reapprove this legacy finding"):
        transition_finding(store, assessment["id"], finding["id"], "fixed", "remediation_approved")
    finding = transition_finding(store, assessment["id"], finding["id"], "triaged", "remediation_approved")
    finding = transition_finding(store, assessment["id"], finding["id"], "remediation_approved", "triaged")
    with pytest.raises(ValueError, match="verification note"):
        transition_finding(store, assessment["id"], finding["id"], "fixed", "remediation_approved")
    finding = store.record_security_remediation(assessment["id"], finding["id"], {
        "owner": "Fixture team", "due_date": None, "plan": "Late legacy plan",
        "verification_note": "Owner rechecked the controlled fixture", "expected_updated": finding["updated"],
    })
    fixed = transition_finding(store, assessment["id"], finding["id"], "fixed", "remediation_approved")
    assert fixed["state"] == "fixed"
    store.db.close()


def test_guardian_report_links_saved_findings_to_overdue_owner_plans(tmp_path):
    store = Store(tmp_path / "guardian-report.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    overdue = store.add_security_finding(assessment["id"], validate_finding(
        finding_payload(title="Synthetic high finding", severity="high"), assessment))
    overdue = transition_finding(store, assessment["id"], overdue["id"], "triaged", "open")
    overdue = store.record_security_remediation(assessment["id"], overdue["id"], {
        "owner": "Fixture team", "due_date": "2026-12-01", "plan": "Update the fixture",
        "verification_note": "", "expected_updated": overdue["updated"],
    })
    transition_finding(store, assessment["id"], overdue["id"], "remediation_approved", "triaged")
    accepted = store.add_security_finding(assessment["id"], validate_finding(
        finding_payload(title="Synthetic accepted finding", severity="low"), assessment))
    accepted = transition_finding(store, assessment["id"], accepted["id"], "triaged", "open")
    store.accept_security_risk(assessment["id"], accepted["id"], {
        "rationale": "Owner accepts this local fixture risk for a bounded period.",
        "review_due_date": (date.today() + timedelta(days=30)).isoformat(),
        "expected_updated": accepted["updated"],
    })
    fixed = store.add_security_finding(assessment["id"], validate_finding(
        finding_payload(title="Synthetic fixed finding", severity="medium"), assessment))
    fixed = transition_finding(store, assessment["id"], fixed["id"], "triaged", "open")
    fixed = store.record_security_remediation(assessment["id"], fixed["id"], {
        "owner": "Fixture team", "due_date": "2026-12-01", "plan": "Update the fixture",
        "verification_note": "", "expected_updated": fixed["updated"],
    })
    approved_fixed = transition_finding(store, assessment["id"], fixed["id"], "remediation_approved", "triaged")
    store.record_security_remediation(assessment["id"], fixed["id"], {
        "owner": "Fixture team", "due_date": "2026-12-01", "plan": "Update the fixture",
        "verification_note": "Owner rechecked the synthetic fixture", "expected_updated": approved_fixed["updated"],
    })
    transition_finding(store, assessment["id"], fixed["id"], "fixed", "remediation_approved")
    report = report_markdown(store.security_assessment(assessment["id"]), as_of=date(2026, 12, 17))
    assert "Open or under remediation: 1 (critical: 0, high: 1)" in report
    assert "Owner-marked fixed: 1" in report and "Accepted risk: 1" in report
    assert "Overdue unresolved plans as of 2026-12-17 UTC: 1" in report
    assert f"Finding ID: `{overdue['id']}`" in report
    assert f"Finding ID: `{accepted['id']}`" in report
    assert "not independently verified security outcomes" in report
    assert "fixture approval" not in report
    store.db.close()


def test_risk_acceptance_requires_reviewed_current_finding_and_records_revisit(tmp_path):
    path = tmp_path / "risk-decision.sqlite3"
    store = Store(path)
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], validate_finding(finding_payload(), assessment))
    due = (date.today() + timedelta(days=30)).isoformat()
    decision = {"rationale": "Owner accepts the synthetic fixture risk until the next review.",
                "review_due_date": due, "expected_updated": finding["updated"]}
    with pytest.raises(ValueError, match="not permitted"):
        transition_finding(store, assessment["id"], finding["id"], "accepted", "open")
    with pytest.raises(ValueError, match="reviewed finding"):
        store.accept_security_risk(assessment["id"], finding["id"], decision)
    for invalid in (decision | {"rationale": "short"}, decision | {"rationale": "api_key=synthetic-secret"},
                    decision | {"rationale": "Contact person@example.org for this fixture decision."},
                    decision | {"review_due_date": "2020-01-01"}, decision | {"review_due_date": "2027-02-30"}):
        with pytest.raises(ValueError):
            validate_risk_acceptance(invalid)
    triaged = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
    with pytest.raises(ValueError, match="not permitted"):
        transition_finding(store, assessment["id"], finding["id"], "accepted", "triaged")
    with pytest.raises(ValueError, match="changed or was removed"):
        store.accept_security_risk(assessment["id"], finding["id"], decision)
    decision["expected_updated"] = triaged["updated"]
    accepted = store.accept_security_risk(assessment["id"], finding["id"], decision)
    assert accepted["state"] == "accepted"
    assert accepted["risk_acceptance"]["review_due_date"] == due
    assert accepted["risk_acceptance"]["rationale"] == decision["rationale"]
    review = remediation_worklist(store.security_assessment(assessment["id"]), as_of=date.fromisoformat(due))
    assert review["accepted_reviews"] == [{"finding_id": finding["id"], "severity": "medium", "review_due_date": due, "timing": "due_today", "next_action": "review_risk"}]
    assert review["accepted_reviews_due_count"] == 1
    assert decision["rationale"] not in json.dumps(review)
    assert "Owner-attested risk rationale" in report_markdown(store.security_assessment(assessment["id"]))
    due_report = report_markdown(store.security_assessment(assessment["id"]), as_of=date.fromisoformat(due))
    assert f"Accepted-risk reviews due as of {due} UTC: 1" in due_report
    store.db.close()
    store = Store(path)
    assert store.security_assessment(assessment["id"])["findings"][0]["risk_acceptance"]["review_due_date"] == due
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, assessment["id"]))
    with pytest.raises(ValueError, match="current authorised assessment"):
        store.accept_security_risk(assessment["id"], finding["id"], decision | {"expected_updated": accepted["updated"]})
    reopened = transition_finding(store, assessment["id"], finding["id"], "triaged", "accepted",
                                  reopen_cause="risk_reassessment",
                                  reopen_reason="The accepted fixture risk needs a fresh owner decision.")
    assert reopened["risk_acceptance"] is None
    assert any(event["kind"] == "finding_risk_accepted" for event in store.security_assessment(assessment["id"])["events"])
    closure = assessment_closure_review(store.security_assessment(assessment["id"]))
    store.transition_security_assessment(assessment["id"], "closed", "authorised",
                                         closure["snapshot_sha256"], True)
    with pytest.raises(ValueError, match="open authorised assessment"):
        transition_finding(store, assessment["id"], finding["id"], "remediation_approved", "triaged")
    store.db.close()


def test_accepted_risk_review_requires_fresh_owner_decision_and_current_authorisation(tmp_path):
    path = tmp_path / "risk-renewal.sqlite3"
    store = Store(path)
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], validate_finding(finding_payload(), assessment))
    finding = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
    first_due = (date.today() + timedelta(days=7)).isoformat()
    accepted = store.accept_security_risk(assessment["id"], finding["id"], {
        "rationale": "Owner accepts the synthetic fixture risk until review.",
        "review_due_date": first_due, "expected_updated": finding["updated"],
    })
    next_due = (date.today() + timedelta(days=30)).isoformat()
    review = {"rationale": "Owner reviewed the local fixture and accepts remaining risk.",
              "review_due_date": next_due, "expected_updated": accepted["updated"],
              "owner_acknowledged": True}
    events_before = store.security_assessment(assessment["id"])["events"]
    for invalid in (review | {"owner_acknowledged": False}, review | {"rationale": "short"},
                    review | {"rationale": "Contact person@example.org about the finding."},
                    review | {"review_due_date": "2020-01-01"}):
        with pytest.raises(ValueError):
            validate_risk_review(invalid)
    with pytest.raises(ValueError, match="changed rationale or review date"):
        store.review_accepted_security_risk(assessment["id"], finding["id"],
            review | {"rationale": accepted["risk_acceptance"]["rationale"], "review_due_date": first_due})
    with pytest.raises(ValueError, match="changed or was removed"):
        store.review_accepted_security_risk(assessment["id"], finding["id"], review | {"expected_updated": finding["updated"]})
    assert store.security_assessment(assessment["id"])["events"] == events_before
    renewed = store.review_accepted_security_risk(assessment["id"], finding["id"], review)
    assert renewed["state"] == "accepted" and renewed["updated"] > accepted["updated"]
    assert renewed["risk_acceptance"]["review_due_date"] == next_due
    assert renewed["risk_acceptance"]["accepted_at"] == accepted["risk_acceptance"]["accepted_at"]
    assert renewed["risk_acceptance"]["review_count"] == 1
    assert renewed["risk_acceptance"]["reviewed_at"] > renewed["risk_acceptance"]["accepted_at"]
    saved = store.security_assessment(assessment["id"])
    assert [event["kind"] for event in saved["events"] if event["kind"].startswith("finding_risk_")] == ["finding_risk_accepted", "finding_risk_reviewed"]
    assert remediation_worklist(saved, as_of=date.fromisoformat(first_due))["accepted_reviews_due_count"] == 0
    report = report_markdown(saved)
    assert "Owner risk reviews renewed: 1" in report and "not independent verification" in report
    store.db.close()
    store = Store(path)
    assert store.security_assessment(assessment["id"])["findings"][0]["risk_acceptance"]["review_count"] == 1
    with store.db:
        store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?", (time.time() - 1, assessment["id"]))
    with pytest.raises(ValueError, match="current authorised assessment"):
        store.review_accepted_security_risk(assessment["id"], finding["id"], review | {"expected_updated": renewed["updated"]})
    store.db.close()


def test_reopening_saved_risk_requires_screened_owner_reason_and_reports_metadata_only(tmp_path):
    store = Store(tmp_path / "reopen-review.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], validate_finding(finding_payload(), assessment))
    triaged = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
    accepted = store.accept_security_risk(assessment["id"], finding["id"], {
        "rationale": "The owner accepts this synthetic fixture risk for a short review period.",
        "review_due_date": (date.today() + timedelta(days=30)).isoformat(),
        "expected_updated": triaged["updated"],
    })
    before = store.security_assessment(assessment["id"])
    for cause, reason in ((None, None), ("other", "too short"),
                          ("other", "Contact owner@example.org for a reassessment."),
                          ("other", "password=synthetic-private-marker is in this source."),
                          ("unrecognised", "The owner will reassess the synthetic fixture.")):
        with pytest.raises(ValueError, match="reopen"):
            transition_finding(store, assessment["id"], finding["id"], "triaged", "accepted",
                               reopen_cause=cause, reopen_reason=reason)
    assert store.security_assessment(assessment["id"]) == before
    with pytest.raises(ValueError, match="reopen evidence"):
        transition_finding(store, assessment["id"], finding["id"], "triaged", "open",
                           reopen_cause="other", reopen_reason="The owner will reassess the synthetic fixture.")
    reason = "Owner reviewed the synthetic fixture and will reassess the accepted risk."
    reopened = transition_finding(store, assessment["id"], finding["id"], "triaged", "accepted",
                                  reopen_cause="risk_reassessment", reopen_reason=reason)
    assert reopened["state"] == "triaged" and reopened["risk_acceptance"] is None
    events = store.security_assessment(assessment["id"])["events"]
    detail = json.loads(events[-1]["detail"])
    assert events[-1]["kind"] == "finding_reopened"
    assert detail == {"from_state": "accepted", "cause": "risk_reassessment",
                      "owner_reason_recorded": True, "provenance": "owner_attested_unverified"}
    assert reason not in json.dumps(store.security_assessment(assessment["id"]))
    with pytest.raises(ValueError, match="changed"):
        transition_finding(store, assessment["id"], finding["id"], "triaged", "accepted",
                           expected_updated=accepted["updated"], reopen_cause="other", reopen_reason=reason)
    with store.db:
        store.db.executemany("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) VALUES (?,'finding_recorded','synthetic metadata',?)",
                             [(assessment["id"], time.time()) for _ in range(101)])
    report = report_markdown(store.security_report_assessment(assessment["id"]))
    assert "Latest: from accepted for risk reassessment" in report
    assert "reason was validated and discarded" in report
    assert reason not in report
    store.db.close()


def test_remediation_worklist_is_bounded_ordered_and_omits_free_text():
    def finding(ident, severity, state, due):
        return {"id": ident, "severity": severity, "state": state,
                "title": "private finding title", "summary": "private summary",
                "remediation": {"due_date": due, "owner": "private owner", "plan": "private plan",
                                "verification_note": "private note"} if due else None}
    assessment = {"id": "fixture-assessment", "findings": [
        finding("later", "high", "triaged", "2027-01-01"),
        finding("unscheduled", "critical", "open", None),
        finding("overdue", "low", "remediation_approved", "2026-01-01"),
        finding("today", "medium", "triaged", "2026-12-19"),
        finding("fixed", "critical", "fixed", "2026-01-01"),
        finding("accepted", "critical", "accepted", "2026-01-01"),
    ]}
    worklist = remediation_worklist(assessment, as_of=date(2026, 12, 19))
    assert [item["finding_id"] for item in worklist["items"]] == ["overdue", "today", "later", "unscheduled"]
    assert worklist["unresolved_count"] == 4 and worklist["overdue_count"] == 1
    assert worklist["critical_or_high_count"] == 2
    assert worklist["provenance"] == "saved_assessor_records_not_independently_verified"
    assert worklist["accepted_reviews"] == [{"finding_id": "accepted", "severity": "critical", "review_due_date": None, "timing": "missing", "next_action": "review_risk"}]
    assert worklist["accepted_review_count"] == 1 and worklist["accepted_reviews_due_count"] == 1
    assert all(value not in json.dumps(worklist) for value in ("private finding title", "private summary", "private owner", "private plan", "private note"))
    with pytest.raises(ValueError, match="date is invalid"):
        remediation_worklist({"id": "fixture", "findings": [finding("bad", "high", "open", "2026-02-30")]})
    with pytest.raises(ValueError, match="finding limit"):
        remediation_worklist({"id": "fixture", "findings": assessment["findings"] * 167})


def test_remediation_worklist_guides_only_current_saved_review_actions():
    def finding(ident, state, remediation=None, acceptance=None):
        return {"id": ident, "severity": "high", "state": state,
                "remediation": remediation, "risk_acceptance": acceptance}

    plan = {"owner": "private team", "plan": "private plan", "due_date": "2027-01-01"}
    findings = [finding("new", "open"), finding("needs-plan", "triaged"), finding("approve", "triaged", plan),
                finding("legacy", "remediation_approved"),
                finding("stale", "remediation_approved", plan | {"verification_note": "old", "verification_current": False, "approval_current": True}),
                finding("current", "remediation_approved", plan | {"verification_note": "checked", "verification_current": True, "approval_current": True}),
                finding("due", "accepted", acceptance={"review_due_date": "2026-12-19"}),
                finding("later", "accepted", acceptance={"review_due_date": "2027-01-01"})]
    assessment = {"id": "fixture", "state": "active", "findings": findings}
    worklist = remediation_worklist(assessment, as_of=date(2026, 12, 19))
    actions = {entry["finding_id"]: entry["next_action"] for entry in worklist["items"] + worklist["accepted_reviews"]}
    assert actions == {"new": "triage", "needs-plan": "prepare_plan", "approve": "approve_plan", "legacy": "review_approval",
                       "stale": "record_verification", "current": "review_fix", "due": "review_risk", "later": "monitor_risk"}
    assert "private team" not in json.dumps(worklist) and "private plan" not in json.dumps(worklist)
    closed = remediation_worklist(assessment | {"state": "closed"}, as_of=date(2026, 12, 19))
    assert all(entry["next_action"] == "closed_record" for entry in closed["items"] + closed["accepted_reviews"])


def test_remediation_action_queue_tracks_real_owner_review_lifecycle(tmp_path):
    store = Store(tmp_path / "action-queue.sqlite3")
    try:
        assessment = store.create_security_assessment(validate_create(assessment_payload()))
        finding = store.add_security_finding(assessment["id"], validate_finding(finding_payload(), assessment))

        def action():
            saved = store.security_assessment(assessment["id"])
            return remediation_worklist(saved)["items"][0]["next_action"]

        assert action() == "triage"
        finding = transition_finding(store, assessment["id"], finding["id"], "triaged", "open")
        assert action() == "prepare_plan"
        plan = {"owner": "Fixture team", "due_date": None, "plan": "Update the controlled fixture", "verification_note": ""}
        finding = store.record_security_remediation(assessment["id"], finding["id"], plan | {"expected_updated": finding["updated"]})
        assert action() == "approve_plan"
        finding = transition_finding(store, assessment["id"], finding["id"], "remediation_approved", "triaged")
        assert action() == "record_verification"
        finding = store.record_security_remediation(assessment["id"], finding["id"], plan | {
            "verification_note": "Owner checked the synthetic fixture", "expected_updated": finding["updated"]})
        assert action() == "review_fix"
        finding = transition_finding(store, assessment["id"], finding["id"], "fixed", "remediation_approved")
        assert remediation_worklist(store.security_assessment(assessment["id"]))["items"] == []
        assert finding["state"] == "fixed"
    finally:
        store.db.close()


def test_report_counts_legacy_accepted_risk_without_review_date_as_due(tmp_path):
    store = Store(tmp_path / "legacy-accepted-risk.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    finding = store.add_security_finding(assessment["id"], validate_finding(
        finding_payload(title="Synthetic legacy risk"), assessment))
    with store.db:
        store.db.execute("UPDATE security_assessment_findings SET state='accepted' WHERE id=?", (finding["id"],))
    saved = store.security_report_assessment(assessment["id"])
    assert saved["findings"][0]["risk_acceptance"] is None
    assert remediation_worklist(saved, as_of=date(2026, 12, 19))["accepted_reviews_due_count"] == 1
    report = report_markdown(saved, as_of=date(2026, 12, 19))
    assert "Accepted-risk reviews due as of 2026-12-19 UTC: 1" in report
    assert "Accepted risks missing a review date: 1" in report
    assert "Legacy accepted risk has no recorded rationale or review date" in report
    store.db.close()


def test_closure_requires_current_review_of_unresolved_and_due_risks(tmp_path):
    store = Store(tmp_path / "guardian-closure.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    unresolved = store.add_security_finding(assessment["id"], validate_finding(
        finding_payload(title="Synthetic unresolved high", severity="high"), assessment))
    accepted = store.add_security_finding(assessment["id"], validate_finding(
        finding_payload(title="Synthetic accepted low", severity="low"), assessment))
    accepted = transition_finding(store, assessment["id"], accepted["id"], "triaged", "open")
    store.accept_security_risk(assessment["id"], accepted["id"], {
        "rationale": "Owner accepts this synthetic local risk until today's review.",
        "review_due_date": date.today().isoformat(), "expected_updated": accepted["updated"],
    })
    reviewed = assessment_closure_review(store.security_assessment(assessment["id"]))
    assert reviewed["unresolved_count"] == reviewed["critical_or_high_unresolved_count"] == 1
    assert reviewed["accepted_reviews_due_count"] == 1 and reviewed["total_findings"] == 2
    assert "Synthetic unresolved high" not in json.dumps(reviewed)
    with pytest.raises(ValueError, match="explicit acknowledgement"):
        store.transition_security_assessment(assessment["id"], "closed", "authorised", reviewed["snapshot_sha256"], False)
    updated = transition_finding(store, assessment["id"], unresolved["id"], "triaged", "open")
    assert updated["state"] == "triaged"
    before = store.security_assessment(assessment["id"])["events"]
    with pytest.raises(ValueError, match="changed since closure review"):
        store.transition_security_assessment(assessment["id"], "closed", "authorised", reviewed["snapshot_sha256"], True)
    assert store.security_assessment(assessment["id"])["events"] == before
    fresh = assessment_closure_review(store.security_assessment(assessment["id"]))
    closed = store.transition_security_assessment(assessment["id"], "closed", "authorised", fresh["snapshot_sha256"], True)
    assert closed["state"] == "closed"
    acknowledgement = next(event for event in closed["events"] if event["kind"] == "closure_acknowledged")
    detail = json.loads(acknowledgement["detail"])
    assert detail["owner_acknowledged"] is True and detail["unresolved_count"] == 1
    assert detail["accepted_reviews_due_count"] == 1 and "Synthetic unresolved" not in acknowledgement["detail"]
    report = report_markdown(closed)
    assert "## Closure decision" in report and "Unresolved at closure: 1" in report
    assert "not proof that any issue was fixed" in report
    store.db.close()


def test_closure_binds_scope_and_finding_content_even_when_revision_is_unchanged(tmp_path):
    from copy import deepcopy

    store = Store(tmp_path / "guardian-closure-content.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload()))
    store.add_security_finding(assessment["id"], validate_finding(finding_payload(), assessment))
    saved = store.security_assessment(assessment["id"])
    reviewed = assessment_closure_review(saved)
    for section, key, value in (
        ("scope", "targets", ["https://example.org"]),
        ("scope", "authorization_expires", saved["authorization_expires"] + 60),
        ("finding", "summary", "A changed synthetic finding explanation."),
        ("finding", "recommendation", "A changed synthetic recommendation."),
        ("event", "detail", "A changed synthetic audit record."),
    ):
        changed = deepcopy(saved)
        item = changed if section == "scope" else changed["findings"][0] if section == "finding" else changed["events"][-1]
        item[key] = value
        assert assessment_closure_review(changed)["snapshot_sha256"] != reviewed["snapshot_sha256"]
    with store.db:
        store.db.execute("UPDATE security_assessment_findings SET summary=? WHERE assessment_id=?",
                         ("A changed synthetic finding explanation.", assessment["id"]))
    with pytest.raises(ValueError, match="changed since closure review"):
        store.transition_security_assessment(assessment["id"], "closed", "authorised", reviewed["snapshot_sha256"], True)
    assert store.security_assessment(assessment["id"])["state"] == "authorised"
    store.db.close()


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


def test_security_report_cannot_turn_assessor_evidence_into_lists_rules_or_tables(tmp_path):
    store = Store(tmp_path / "structured-markdown.sqlite3")
    item = store.create_security_assessment(validate_create(assessment_payload(title="Assessment title")))
    store.add_security_finding(item["id"], validate_finding(finding_payload(
        summary="1. Forged numbered result\n---\n~~~\n| Fake | table |\n| --- | --- |\n+ forged action"), item))
    report = report_markdown(store.security_assessment(item["id"]))
    assert "1\\. Forged numbered result" in report
    assert "\\---" in report
    assert "\\~~~" in report
    assert "\\| Fake \\| table \\|" in report
    assert "\\| --- \\| --- \\|" in report
    assert "\\+ forged action" in report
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

    # Previously saved rule versions remain readable after alias detection.
    for version in ("omnix-python-patterns-v1", "omnix-python-patterns-v2"):
        legacy_item = store.create_security_assessment(item)
        legacy_review = dict(review, rule_set=version)
        legacy_saved = store.record_security_source_review(legacy_item["id"], legacy_review)
        assert legacy_saved["events"][-1]["detail"]
        assert version in report_markdown(legacy_saved)
    store.db.close()


def test_local_secret_review_is_scope_bound_and_never_persists_candidate_values(tmp_path):
    marker = "example-not-a-secret"
    (tmp_path / "fixture.py").write_text(f'# password = "commented-out"\npassword = "{marker}"\n', encoding="utf-8")
    review = review_python_secret_candidates(tmp_path, "fixture.py")
    assert review["rule_set"] == "omnix-python-secret-candidates-v1"
    assert len(review["findings"]) == 1 and review["findings"][0]["line"] == 2
    assert marker not in json.dumps(review)
    assert "commented-out" not in json.dumps(review)
    with pytest.raises(ValueError, match="path is invalid"):
        review_python_secret_candidates(tmp_path, "password=example-not-a-secret.py")
    (tmp_path / "invalid.py").write_text("password = (", encoding="utf-8")
    with pytest.raises(ValueError, match="parseable"):
        review_python_secret_candidates(tmp_path, "invalid.py")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "module.py").write_text(f'password = "{marker}"\n', encoding="utf-8")
    tree_review = review_python_secret_directory(tmp_path, "src")
    assert tree_review["files_scanned"] == 1 and len(tree_review["findings"]) == 1
    assert marker not in json.dumps(tree_review)

    store = Store(tmp_path / "secret-review.sqlite3")
    source_only = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    with pytest.raises(ValueError, match="requested method"):
        store.record_security_source_review(source_only["id"], review)
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["secret_review"])))
    updated = store.record_security_source_review(assessment["id"], review)
    assert updated["events"][-1]["kind"] == "secret_review_completed"
    assert updated["findings"][0]["state"] == "open"
    report = report_markdown(updated)
    assert "read-only local Python secret-candidate review" in report
    assert marker not in report and review["sha256"] in report
    forged = dict(review, findings=[review["findings"][0] | {"summary": marker}])
    with pytest.raises(ValueError, match="fixed candidate metadata"):
        store.record_security_source_review(assessment["id"], forged)
    assert marker not in json.dumps(updated)
    assert marker not in str(store.db.execute("SELECT detail FROM security_assessment_events").fetchall())
    tree_updated = store.record_security_source_review(assessment["id"], tree_review)
    assert tree_updated["events"][-1]["kind"] == "secret_review_completed"
    assert marker not in report_markdown(tree_updated)
    store.db.close()


def test_source_review_export_redacts_sensitive_filename(tmp_path):
    source = tmp_path / "password=synthetic-secret.py"
    source.write_text("pass\n", encoding="utf-8")
    item = validate_create(assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"]))
    store = Store(tmp_path / "redacted-path.sqlite3")
    assessment = store.create_security_assessment(item)
    review = review_python_source(tmp_path, source.name)
    store.record_security_source_review(assessment["id"], review)
    saved = store.security_report_assessment(assessment["id"])
    report = report_markdown(saved)
    assert "password=synthetic-secret.py" not in report
    assert "[REDACTED SECRET]" in report
    event = next(event for event in saved["events"] if event["kind"] == "source_review_completed")
    detail = json.loads(event["detail"])
    assert detail["path"] == "[REDACTED SECRET]"
    assert detail["path_sha256"] == hashlib.sha256(source.name.encode("utf-8")).hexdigest()
    assert source.name not in event["detail"] and source.name not in report
    assert detail["path_sha256"] not in report
    assert compare_saved_python_review(tmp_path, saved, source.name, "source")["status"] == "unchanged"
    repeated = store.record_security_source_review(assessment["id"], review)
    assert repeated["events"] == saved["events"]
    source.write_text("value = 1\n", encoding="utf-8")
    assert compare_saved_python_review(tmp_path, saved, source.name, "source")["status"] == "changed_requires_owner_review"
    store.db.close()


def test_source_directory_skips_sensitive_child_filename_before_persistence(tmp_path):
    subtree = tmp_path / "src"
    subtree.mkdir()
    source = subtree / "password=synthetic-secret.py"
    source.write_text("result = eval(value)\n", encoding="utf-8")
    (subtree / "safe.py").write_text("result = eval(value)\n", encoding="utf-8")
    store = Store(tmp_path / "redacted-tree-path.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    review = review_python_directory(tmp_path, "src")
    assert review["files_scanned"] == 1
    saved = store.record_security_source_review(assessment["id"], review)
    assert len(saved["findings"]) == 1
    assert source.name not in json.dumps(saved)
    forged = review | {"findings": [review["findings"][0] | {
        "summary": review["findings"][0]["summary"].replace("src/safe.py", "src/password=synthetic-secret.py")}]}
    with pytest.raises(ValueError, match="fixed rule metadata"):
        store.record_security_source_review(assessment["id"], forged)
    assert source.name not in "".join(row["summary"] for row in store.db.execute(
        "SELECT summary FROM security_assessment_findings WHERE assessment_id=?", (assessment["id"],)))
    assert source.name not in "".join(row["detail"] for row in store.db.execute(
        "SELECT detail FROM security_assessment_events WHERE assessment_id=?", (assessment["id"],)))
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


def test_source_review_store_accepts_only_fixed_local_rule_metadata(tmp_path):
    source = tmp_path / "reviewed.py"
    source.write_text("result = eval(value)\n", encoding="utf-8")
    subtree = tmp_path / "src"
    subtree.mkdir()
    (subtree / "module.py").write_text("result = eval(value)\n", encoding="utf-8")
    store = Store(tmp_path / "fixed-rule-metadata.sqlite3")
    assessment = store.create_security_assessment(validate_create(assessment_payload(
        engagement="internal", targets=["workspace://current"], methods=["source_review"])))
    review = review_python_source(tmp_path, source.name)
    finding = review["findings"][0]
    before = store.security_assessment(assessment["id"])
    forged = (
        finding | {"summary": "api_key=synthetic-secret"},
        finding | {"source": "External scanner confirmed this finding"},
        finding | {"severity": "critical"},
        finding | {"recommendation": "Upload the source file"},
        finding | {"rule_id": "python.unregistered-rule"},
    )
    for candidate in forged:
        with pytest.raises(ValueError, match="fixed rule metadata"):
            store.record_security_source_review(assessment["id"], review | {"findings": [candidate]})
    for bad_path in ("../reviewed.py", "C:/reviewed.py", "src//module.py"):
        with pytest.raises(ValueError, match="safe workspace-relative"):
            store.record_security_source_review(assessment["id"], review | {"path": bad_path})
    unchanged = store.security_assessment(assessment["id"])
    assert unchanged["findings"] == before["findings"] and unchanged["events"] == before["events"]
    stored = store.record_security_source_review(assessment["id"], review)
    assert stored["findings"][0]["summary"] == finding["summary"]
    directory = review_python_directory(tmp_path, "src")
    assert directory["findings"]
    invalid_directory = directory | {"findings": [directory["findings"][0] | {
        "summary": directory["findings"][0]["summary"].replace("src/module.py", "other/module.py")}]}
    with pytest.raises(ValueError, match="fixed rule metadata"):
        store.record_security_source_review(assessment["id"], invalid_directory)
    accepted_directory = store.record_security_source_review(assessment["id"], directory)
    assert len(accepted_directory["findings"]) == 2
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
    (workspace / "src").mkdir()
    (workspace / "src" / "module.py").write_text('result = eval(user_input)\npassword = "tree-private-marker"\n', encoding="utf-8")
    (workspace / "requirements.txt").write_bytes(b"synthetic-private-package>=1\n--index-url https://synthetic-private-user@example.invalid/simple\n")
    (workspace / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["synthetic-build>=1"]\n[project]\ndependencies = ["synthetic-package==1.0"]\n',
        encoding="utf-8")
    (workspace / "desktop").mkdir()
    (workspace / "desktop" / "package.json").write_text(
        '{"dependencies":{"synthetic-ui":"^1.0.0","synthetic-fixed":"2.0.0"}}', encoding="utf-8")
    (workspace / "desktop" / "package-lock.json").write_text(json.dumps({
        "lockfileVersion": 3, "packages": {"": {"dependencies": {"synthetic-ui": "^1.0.0", "synthetic-fixed": "2.0.0"}},
            "node_modules/synthetic-ui": {"version": "1.2.0", "integrity": "sha512-abc="},
            "node_modules/synthetic-fixed": {"version": "2.0.0", "integrity": "sha512-def="}}}), encoding="utf-8")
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
        # This fixture verifies authorisation and exact results, not latency.
        # Windows hosted runners can be heavily loaded during filesystem review.
        return urllib.request.urlopen(request, timeout=15)

    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            call("GET", "/v1/security/assessments", authorised=False)
        assert denied.value.code == 401
        response = call("POST", "/v1/security/assessments", assessment_payload())
        item = json.loads(response.read())["assessment"]
        assert response.status == 201 and item["state"] == "authorised"
        timeline_path = f"/v1/security/assessments/{item['id']}/timeline"
        timeline_body = {"before": None, "expected_updated": item["updated"]}
        with pytest.raises(urllib.error.HTTPError) as denied_timeline:
            call("POST", timeline_path, timeline_body, authorised=False)
        assert denied_timeline.value.code == 401
        timeline = json.loads(call("POST", timeline_path, timeline_body).read())
        assert timeline["events"][0]["kind"] == "created"
        assert set(timeline["events"][0]) == {"id", "created", "kind"}
        with pytest.raises(urllib.error.HTTPError) as stale_timeline:
            call("POST", timeline_path, timeline_body | {"expected_updated": item["updated"] + 1})
        assert stale_timeline.value.code == 400
        expired_item = json.loads(call("POST", "/v1/security/assessments", assessment_payload(
            title="Expired local fixture scope")).read())["assessment"]
        with store.db:
            store.db.execute("UPDATE security_assessments SET authorization_expires=? WHERE id=?",
                             (time.time() - 1, expired_item["id"]))
        with pytest.raises(urllib.error.HTTPError) as expired_finding:
            call("POST", f"/v1/security/assessments/{expired_item['id']}/findings", finding_payload())
        assert expired_finding.value.code == 400
        expired_finding.value.close()
        assert json.loads(call("GET", f"/v1/security/assessments/{expired_item['id']}").read())["assessment"]["findings"] == []
        draft = json.loads(call("POST", "/v1/security/assessments", assessment_payload(
            authorization_attested=False, authorization_note="", authorization_expires=None)).read())["assessment"]
        draft_path = f"/v1/security/assessments/{draft['id']}/draft-authorization"
        draft_body = {"expected_updated": draft["updated"], "expected_state": "draft",
                      "expected_engagement": draft["engagement"], "expected_targets": draft["targets"],
                      "expected_methods": draft["methods"],
                      "authorization_note": "Synthetic draft owner approval",
                      "authorization_expires": time.time() + 86400, "owner_acknowledged": True}
        with pytest.raises(urllib.error.HTTPError) as draft_unauthorised:
            call("POST", draft_path, draft_body, authorised=False)
        assert draft_unauthorised.value.code == 401
        draft_unauthorised.value.close()
        with pytest.raises(urllib.error.HTTPError) as draft_scope_changed:
            call("POST", draft_path, draft_body | {"expected_methods": ["network_discovery"]})
        assert draft_scope_changed.value.code == 400
        draft_scope_changed.value.close()
        draft_result = json.loads(call("POST", draft_path, draft_body).read())
        assert draft_result["execution"] == "owner_attested_draft_scope_unchanged_no_scanner_or_target_contact"
        assert draft_result["assessment"]["state"] == "authorised"
        assert draft_result["assessment"]["targets"] == draft["targets"]
        assert draft_result["assessment"]["events"][-1]["kind"] == "draft_authorised"
        with pytest.raises(urllib.error.HTTPError) as draft_replay:
            call("POST", draft_path, draft_body)
        assert draft_replay.value.code == 400
        draft_replay.value.close()
        renewal_path = f"/v1/security/assessments/{item['id']}/authorization-renewal"
        renewal_body = {"expected_updated": item["updated"], "expected_state": item["state"],
                        "expected_engagement": item["engagement"], "expected_targets": item["targets"],
                        "expected_methods": item["methods"],
                        "authorization_note": "Synthetic owner permission renewed",
                        "authorization_expires": time.time() + 86400, "owner_acknowledged": True}
        with pytest.raises(urllib.error.HTTPError) as renewal_unauthorised:
            call("POST", renewal_path, renewal_body, authorised=False)
        assert renewal_unauthorised.value.code == 401
        renewal_unauthorised.value.close()
        events_before_renewal = item["events"]
        with pytest.raises(urllib.error.HTTPError) as renewal_scope_changed:
            call("POST", renewal_path, renewal_body | {"expected_targets": ["https://outside.example"]})
        assert renewal_scope_changed.value.code == 400
        renewal_scope_changed.value.close()
        assert json.loads(call("GET", f"/v1/security/assessments/{item['id']}").read())["assessment"]["events"] == events_before_renewal
        renewal_response = json.loads(call("POST", renewal_path, renewal_body).read())
        assert renewal_response["execution"] == "owner_attested_scope_unchanged_no_scanner_or_target_contact"
        assert renewal_response["assessment"]["state"] == item["state"]
        assert renewal_response["assessment"]["targets"] == item["targets"]
        assert renewal_response["assessment"]["events"][-1]["kind"] == "authorization_renewed"
        with pytest.raises(urllib.error.HTTPError) as outside:
            call("POST", f"/v1/security/assessments/{item['id']}/findings", finding_payload(target="https://outside.example"))
        assert outside.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as private_finding:
            call("POST", f"/v1/security/assessments/{item['id']}/findings", finding_payload(summary="Contact person@example.org"))
        assert private_finding.value.code == 400
        assert json.loads(call("GET", f"/v1/security/assessments/{item['id']}").read())["assessment"]["findings"] == []
        finding = json.loads(call("POST", f"/v1/security/assessments/{item['id']}/findings", finding_payload()).read())["finding"]
        with pytest.raises(urllib.error.HTTPError) as unreviewed:
            call("POST", f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/remediation", {"owner": "Team", "due_date": None, "plan": "Fix fixture", "verification_note": "", "expected_updated": finding["updated"]})
        assert unreviewed.value.code == 400
        finding = json.loads(call("POST", f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/state", {"state": "triaged", "expected_state": "open", "expected_updated": finding["updated"]}).read())["finding"]
        remediation = json.loads(call("POST", f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/remediation", {"owner": "Team", "due_date": None, "plan": "Fix fixture", "verification_note": "", "expected_updated": finding["updated"]}).read())["finding"]
        assert remediation["remediation"]["plan"] == "Fix fixture"
        before_stale_transition = json.loads(call("GET", f"/v1/security/assessments/{item['id']}").read())["assessment"]["events"]
        with pytest.raises(urllib.error.HTTPError) as stale_transition:
            call("POST", f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/state", {"state": "remediation_approved", "expected_state": "triaged", "expected_updated": finding["updated"]})
        assert stale_transition.value.code == 400
        unchanged = json.loads(call("GET", f"/v1/security/assessments/{item['id']}").read())["assessment"]
        assert unchanged["events"] == before_stale_transition
        assert next(entry for entry in unchanged["findings"] if entry["id"] == finding["id"])["state"] == "triaged"
        worklist_path = f"/v1/security/assessments/{item['id']}/remediation-worklist"
        with pytest.raises(urllib.error.HTTPError) as private_worklist:
            call("GET", worklist_path, authorised=False)
        assert private_worklist.value.code == 401
        private_worklist.value.close()
        worklist = json.loads(call("GET", worklist_path).read())
        assert worklist["assessment_id"] == item["id"] and worklist["unresolved_count"] == 1
        assert worklist["items"] == [{"finding_id": finding["id"], "severity": "medium", "state": "triaged", "due_date": None, "timing": "unscheduled", "next_action": "approve_plan"}]
        assert "Fix fixture" not in json.dumps(worklist) and "Team" not in json.dumps(worklist)
        reschedule_path = f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/remediation"
        next_due = (date.today() + timedelta(days=30)).isoformat()
        with pytest.raises(urllib.error.HTTPError) as unexplained_due:
            call("POST", reschedule_path, {"owner": "Team", "due_date": next_due,
                "plan": "Fix fixture", "verification_note": "", "expected_updated": remediation["updated"]})
        assert unexplained_due.value.code == 400
        remediation = json.loads(call("POST", reschedule_path, {"owner": "Team", "due_date": next_due,
            "plan": "Fix fixture", "verification_note": "",
            "due_change_reason": "Owner scheduled the synthetic fixture review for next month.",
            "expected_updated": remediation["updated"]}).read())["finding"]
        assert remediation["remediation"]["due_date"] == next_due
        assert remediation["remediation_history"][-1]["due_change_reason_recorded"] is True
        risk_path = f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/risk-acceptance"
        with pytest.raises(urllib.error.HTTPError) as denied_risk:
            call("POST", risk_path, {"rationale": "Owner accepts synthetic fixture risk for review.",
                                     "review_due_date": (date.today() + timedelta(days=30)).isoformat(),
                                     "expected_updated": remediation["updated"]}, authorised=False)
        assert denied_risk.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as bypass:
            call("POST", f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/state", {"state": "accepted", "expected_state": "triaged", "expected_updated": remediation["updated"]})
        assert bypass.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as stale:
            call("POST", f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/remediation", {"owner": "Team", "due_date": None, "plan": "Stale plan", "verification_note": "", "expected_updated": finding["updated"]})
        assert stale.value.code == 400
        accepted = json.loads(call("POST", risk_path, {"rationale": "Owner accepts synthetic fixture risk for review.",
            "review_due_date": (date.today() + timedelta(days=30)).isoformat(),
            "expected_updated": remediation["updated"]}).read())["finding"]
        assert accepted["state"] == "accepted" and accepted["risk_acceptance"]["rationale"].startswith("Owner accepts")
        review_path = f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/risk-review"
        review_body = {"rationale": "Owner reviewed the local fixture and renewed the risk decision.",
                       "review_due_date": (date.today() + timedelta(days=45)).isoformat(),
                       "expected_updated": accepted["updated"], "owner_acknowledged": True}
        with pytest.raises(urllib.error.HTTPError) as denied_review:
            call("POST", review_path, review_body, authorised=False)
        assert denied_review.value.code == 401
        denied_review.value.close()
        with pytest.raises(urllib.error.HTTPError) as missing_ack:
            call("POST", review_path, review_body | {"owner_acknowledged": False})
        assert missing_ack.value.code == 400
        renewed = json.loads(call("POST", review_path, review_body).read())["finding"]
        assert renewed["state"] == "accepted" and renewed["risk_acceptance"]["review_count"] == 1
        with pytest.raises(urllib.error.HTTPError) as stale_review:
            call("POST", review_path, review_body)
        assert stale_review.value.code == 400
        accepted_worklist = json.loads(call("GET", worklist_path).read())
        assert accepted_worklist["unresolved_count"] == 0 and accepted_worklist["accepted_review_count"] == 1
        assert accepted_worklist["accepted_reviews"][0]["finding_id"] == finding["id"]
        assert "Owner accepts" not in json.dumps(accepted_worklist)
        report = json.loads(call("GET", f"/v1/security/assessments/{item['id']}/report").read())["markdown"]
        assert finding["state"] == "triaged" and "did not run scanners" in report and "Fix fixture" in report
        assert "Owner-attested risk rationale" in report
        assert "Owner scheduled the synthetic fixture" not in report
        local_payload = assessment_payload(engagement="internal", targets=["workspace://current"], methods=["source_review"])
        local_item = json.loads(call("POST", "/v1/security/assessments", local_payload).read())["assessment"]
        scan = json.loads(call("POST", f"/v1/security/assessments/{local_item['id']}/source-review", {"path": "sample.py"}).read())
        assert scan["execution"] == "read_only_local_python_pattern_review_no_code_or_network_execution"
        assert scan["finding_count"] == 1 and scan["assessment"]["findings"][0]["state"] == "open"
        compare_path = f"/v1/security/assessments/{local_item['id']}/review-compare"
        with pytest.raises(urllib.error.HTTPError) as private_compare:
            call("POST", compare_path, {"path": "sample.py", "kind": "source"}, authorised=False)
        assert private_compare.value.code == 401
        same = json.loads(call("POST", compare_path, {"path": "sample.py", "kind": "source"}).read())
        assert same["comparison"]["status"] == "unchanged"
        assert same["execution"] == "bounded_read_only_local_python_comparison_no_code_or_network_execution"
        (workspace / "sample.py").write_text("value = 1\n", encoding="utf-8")
        changed = json.loads(call("POST", compare_path, {"path": "sample.py", "kind": "source"}).read())
        assert changed["comparison"]["status"] == "changed_requires_owner_review"
        assert changed["comparison"]["current_candidate_count"] == 0
        assert len(json.loads(call("GET", f"/v1/security/assessments/{local_item['id']}").read())["assessment"]["findings"]) == 1
        with pytest.raises(urllib.error.HTTPError) as wrong_compare_scope:
            call("POST", f"/v1/security/assessments/{item['id']}/review-compare", {"path": "sample.py", "kind": "source"})
        assert wrong_compare_scope.value.code == 400
        tree = json.loads(call("POST", f"/v1/security/assessments/{local_item['id']}/source-review-workspace", {"directory": "src"}).read())
        assert tree["execution"] == "bounded_read_only_local_python_workspace_review_no_code_or_network_execution"
        assert tree["review"]["files_scanned"] == 1 and tree["review"]["skipped_files"] == 0 and tree["review"]["traversal_truncated"] is False and tree["finding_count"] == 2
        assert "tree-private-marker" not in json.dumps(tree)
        directory_compare_path = f"/v1/security/assessments/{local_item['id']}/review-compare-workspace"
        with pytest.raises(urllib.error.HTTPError) as private_directory_compare:
            call("POST", directory_compare_path, {"directory": "src", "kind": "source"}, authorised=False)
        assert private_directory_compare.value.code == 401
        directory_same = json.loads(call("POST", directory_compare_path, {"directory": "src", "kind": "source"}).read())
        assert directory_same["comparison"]["status"] == "unchanged"
        assert directory_same["comparison"]["baseline_files_scanned"] == 1
        assert directory_same["execution"] == "bounded_read_only_local_python_directory_comparison_no_code_or_network_execution"
        with pytest.raises(urllib.error.HTTPError) as wrong_directory_method:
            call("POST", directory_compare_path, {"directory": "src", "kind": "secret"})
        assert wrong_directory_method.value.code == 400
        local_report = json.loads(call("GET", f"/v1/security/assessments/{local_item['id']}/report").read())["markdown"]
        assert "bounded, read-only Python pattern review" in local_report and "1 files scanned" in local_report
        dependency_payload = assessment_payload(engagement="internal", targets=["workspace://current"], methods=["dependency_review"])
        dependency_item = json.loads(call("POST", "/v1/security/assessments", dependency_payload).read())["assessment"]
        dependency_path = f"/v1/security/assessments/{dependency_item['id']}/dependency-review"
        with pytest.raises(urllib.error.HTTPError) as private_dependency:
            call("POST", dependency_path, {"path": "requirements.txt"}, authorised=False)
        assert private_dependency.value.code == 401
        private_dependency.value.close()
        with pytest.raises(urllib.error.HTTPError) as wrong_dependency_method:
            call("POST", f"/v1/security/assessments/{local_item['id']}/dependency-review", {"path": "requirements.txt"})
        assert wrong_dependency_method.value.code == 400
        wrong_dependency_method.value.close()
        dependency_result = json.loads(call("POST", dependency_path, {"path": "requirements.txt"}).read())
        assert dependency_result["execution"] == "bounded_read_only_local_requirements_review_no_resolution_or_network_execution"
        assert dependency_result["review"]["candidate_count"] == dependency_result["finding_count"] == 2
        assert len(dependency_result["assessment"]["findings"]) == 2
        assert "synthetic-private-package" not in json.dumps(dependency_result)
        assert "synthetic-private-user" not in json.dumps(dependency_result)
        comparison_body = {"path": "requirements.txt", "mode": "compare"}
        with pytest.raises(urllib.error.HTTPError) as private_dependency_comparison:
            call("POST", dependency_path, comparison_body, authorised=False)
        assert private_dependency_comparison.value.code == 401
        private_dependency_comparison.value.close()
        before_dependency_comparison = json.loads(call("GET", f"/v1/security/assessments/{dependency_item['id']}").read())["assessment"]
        same_dependency = json.loads(call("POST", dependency_path, comparison_body).read())
        assert same_dependency["execution"] == "bounded_read_only_local_requirements_comparison_no_write_or_network_execution"
        assert same_dependency["comparison"]["status"] == "unchanged"
        assert set(same_dependency["comparison"]) == {
            "path", "rule_set", "baseline_sha256", "current_sha256", "baseline_candidate_count",
            "current_candidate_count", "baseline_truncated", "current_truncated", "status",
            "finding_states_changed", "provenance",
        }
        expected_digest = hashlib.sha256((workspace / "requirements.txt").read_bytes()).hexdigest()
        assert same_dependency["comparison"]["baseline_sha256"] == expected_digest
        assert same_dependency["comparison"]["current_sha256"] == expected_digest
        assert "synthetic-private-package" not in json.dumps(same_dependency)
        assert "synthetic-private-user" not in json.dumps(same_dependency)
        (workspace / "requirements.txt").write_bytes(b"synthetic-private-package==2.0\n")
        changed_dependency = json.loads(call("POST", dependency_path, comparison_body).read())
        assert changed_dependency["comparison"]["status"] == "changed_requires_owner_review"
        assert changed_dependency["comparison"]["current_candidate_count"] == 0
        assert json.loads(call("GET", f"/v1/security/assessments/{dependency_item['id']}").read())["assessment"] == before_dependency_comparison
        assert "synthetic-private-package" not in json.dumps(changed_dependency)
        dependency_report = json.loads(call("GET", f"/v1/security/assessments/{dependency_item['id']}/report").read())["markdown"]
        assert "did not resolve or install packages" in dependency_report
        assert "synthetic-private-package" not in dependency_report and "synthetic-private-user" not in dependency_report
        pyproject_result = json.loads(call("POST", dependency_path, {"path": "pyproject.toml"}).read())
        assert pyproject_result["execution"] == "bounded_read_only_local_pyproject_review_no_resolution_or_network_execution"
        assert pyproject_result["review"]["rule_set"] == "omnix-pyproject-heuristics-v1"
        assert pyproject_result["review"]["declaration_count"] == 2
        assert pyproject_result["finding_count"] == 1
        assert "synthetic-build" not in json.dumps(pyproject_result)
        pyproject_same = json.loads(call("POST", dependency_path, {"path": "pyproject.toml", "mode": "compare"}).read())
        assert pyproject_same["comparison"]["status"] == "unchanged"
        assert pyproject_same["execution"] == "bounded_read_only_local_pyproject_comparison_no_write_or_network_execution"
        (workspace / "pyproject.toml").write_text(
            '[build-system]\nrequires = ["synthetic-build==1.0"]\n[project]\ndependencies = ["synthetic-package==1.0"]\n',
            encoding="utf-8")
        pyproject_changed = json.loads(call("POST", dependency_path, {"path": "pyproject.toml", "mode": "compare"}).read())
        assert pyproject_changed["comparison"]["status"] == "changed_requires_owner_review"
        assert pyproject_changed["comparison"]["finding_states_changed"] is False
        assert "synthetic-build" not in json.dumps(pyproject_changed)
        pyproject_report = json.loads(call("GET", f"/v1/security/assessments/{dependency_item['id']}/report").read())["markdown"]
        assert "pyproject.toml" in pyproject_report and "2 declarations" in pyproject_report
        assert "synthetic-build" not in pyproject_report
        npm_result = json.loads(call("POST", dependency_path, {"path": "desktop/package.json"}).read())
        assert npm_result["execution"] == "bounded_read_only_local_package_json_review_no_resolution_or_network_execution"
        assert npm_result["review"]["rule_set"] == "omnix-package-json-heuristics-v1"
        assert npm_result["review"]["declaration_count"] == 2 and npm_result["finding_count"] == 1
        assert "synthetic-ui" not in json.dumps(npm_result)
        npm_same = json.loads(call("POST", dependency_path, {"path": "desktop/package.json", "mode": "compare"}).read())
        assert npm_same["comparison"]["status"] == "unchanged"
        assert npm_same["execution"] == "bounded_read_only_local_package_json_comparison_no_write_or_network_execution"
        (workspace / "desktop" / "package.json").write_text(
            '{"dependencies":{"synthetic-ui":"1.0.0","synthetic-fixed":"2.0.0"}}', encoding="utf-8")
        npm_changed = json.loads(call("POST", dependency_path, {"path": "desktop/package.json", "mode": "compare"}).read())
        assert npm_changed["comparison"]["status"] == "changed_requires_owner_review"
        assert npm_changed["comparison"]["finding_states_changed"] is False
        npm_report = json.loads(call("GET", f"/v1/security/assessments/{dependency_item['id']}/report").read())["markdown"]
        assert "desktop/package.json" in npm_report and "synthetic-ui" not in npm_report
        lock_result = json.loads(call("POST", dependency_path, {"path": "desktop/package.json", "mode": "lockfile"}).read())
        assert lock_result["execution"] == "bounded_read_only_local_package_lock_corroboration_no_resolution_or_network_execution"
        assert lock_result["review"]["rule_set"] == "omnix-package-lock-corroboration-v1"
        assert lock_result["review"]["declaration_count"] == 2 and lock_result["finding_count"] == 1
        assert "synthetic-ui" not in json.dumps(lock_result)
        npm_after_lock = json.loads(call("POST", dependency_path, {"path": "desktop/package.json", "mode": "compare"}).read())
        assert npm_after_lock["comparison"]["status"] == "changed_requires_owner_review"
        assert npm_after_lock["comparison"]["baseline_candidate_count"] == 1
        lock_same = json.loads(call("POST", dependency_path, {"path": "desktop/package.json", "mode": "compare_lockfile"}).read())
        assert lock_same["comparison"]["status"] == "unchanged"
        assert lock_same["execution"] == "bounded_read_only_local_package_lock_comparison_no_write_or_network_execution"
        (workspace / "desktop" / "package-lock.json").write_text(json.dumps({
            "lockfileVersion": 3, "packages": {"": {"dependencies": {"synthetic-ui": "^2.0.0", "synthetic-fixed": "2.0.0"}}}}), encoding="utf-8")
        lock_changed = json.loads(call("POST", dependency_path, {"path": "desktop/package.json", "mode": "compare_lockfile"}).read())
        assert lock_changed["comparison"]["status"] == "changed_requires_owner_review"
        assert lock_changed["comparison"]["finding_states_changed"] is False
        lock_report = json.loads(call("GET", f"/v1/security/assessments/{dependency_item['id']}/report").read())["markdown"]
        assert "package-lock SHA-256" in lock_report and "synthetic-ui" not in lock_report
        reopen_item = json.loads(call("POST", "/v1/security/assessments", assessment_payload()).read())["assessment"]
        reopen_finding = json.loads(call("POST", f"/v1/security/assessments/{reopen_item['id']}/findings", finding_payload()).read())["finding"]
        reopen_finding = json.loads(call("POST", f"/v1/security/assessments/{reopen_item['id']}/findings/{reopen_finding['id']}/state", {
            "state": "triaged", "expected_state": "open", "expected_updated": reopen_finding["updated"]}).read())["finding"]
        reopen_finding = json.loads(call("POST", f"/v1/security/assessments/{reopen_item['id']}/findings/{reopen_finding['id']}/risk-acceptance", {
            "rationale": "The owner accepts the synthetic fixture risk for review.",
            "review_due_date": (date.today() + timedelta(days=30)).isoformat(),
            "expected_updated": reopen_finding["updated"]}).read())["finding"]
        reopen_path = f"/v1/security/assessments/{reopen_item['id']}/findings/{reopen_finding['id']}/state"
        reopen_body = {"state": "triaged", "expected_state": "accepted", "expected_updated": reopen_finding["updated"],
                       "reopen_cause": "risk_reassessment", "reopen_reason": "The owner will reassess this synthetic fixture risk."}
        with pytest.raises(urllib.error.HTTPError) as private_reopen:
            call("POST", reopen_path, reopen_body, authorised=False)
        assert private_reopen.value.code == 401
        private_reopen.value.close()
        with pytest.raises(urllib.error.HTTPError) as missing_reopen_reason:
            call("POST", reopen_path, {key: value for key, value in reopen_body.items() if key != "reopen_reason"})
        assert missing_reopen_reason.value.code == 400
        missing_reopen_reason.value.close()
        reopened_response = json.loads(call("POST", reopen_path, reopen_body).read())
        assert reopened_response["finding"]["state"] == "triaged"
        assert reopen_body["reopen_reason"] not in json.dumps(reopened_response)
        reopen_report = json.loads(call("GET", f"/v1/security/assessments/{reopen_item['id']}/report").read())["markdown"]
        assert "from accepted for risk reassessment" in reopen_report
        assert reopen_body["reopen_reason"] not in reopen_report
        secret_payload = assessment_payload(engagement="internal", targets=["workspace://current"], methods=["secret_review"])
        secret_item = json.loads(call("POST", "/v1/security/assessments", secret_payload).read())["assessment"]
        with pytest.raises(urllib.error.HTTPError) as wrong_method:
            call("POST", f"/v1/security/assessments/{local_item['id']}/secret-review", {"path": "src/module.py"})
        assert wrong_method.value.code == 400
        secret_scan = json.loads(call("POST", f"/v1/security/assessments/{secret_item['id']}/secret-review", {"path": "src/module.py"}).read())
        assert secret_scan["finding_count"] == 1
        assert secret_scan["execution"] == "read_only_local_python_secret_candidate_review_no_code_or_network_execution"
        assert "tree-private-marker" not in json.dumps(secret_scan)
        secret_compare = json.loads(call("POST", f"/v1/security/assessments/{secret_item['id']}/review-compare", {"path": "src/module.py", "kind": "secret"}).read())
        assert secret_compare["comparison"]["status"] == "unchanged"
        assert "tree-private-marker" not in json.dumps(secret_compare)
        secret_tree = json.loads(call("POST", f"/v1/security/assessments/{secret_item['id']}/secret-review-workspace", {"directory": "src"}).read())
        assert secret_tree["review"]["files_scanned"] == 1 and secret_tree["finding_count"] == 1
        assert secret_tree["execution"] == "bounded_read_only_local_python_secret_candidate_workspace_review_no_code_or_network_execution"
        assert "tree-private-marker" not in json.dumps(secret_tree)
        secret_directory_compare = json.loads(call("POST", f"/v1/security/assessments/{secret_item['id']}/review-compare-workspace", {"directory": "src", "kind": "secret"}).read())
        assert secret_directory_compare["comparison"]["status"] == "unchanged"
        assert "tree-private-marker" not in json.dumps(secret_directory_compare)
        secret_report = json.loads(call("GET", f"/v1/security/assessments/{secret_item['id']}/report").read())["markdown"]
        assert "tree-private-marker" not in secret_report
        import_payload = assessment_payload(engagement="internal", targets=["workspace://current"], methods=["report_import"])
        import_item = json.loads(call("POST", "/v1/security/assessments", import_payload).read())["assessment"]
        encoded, raw_sarif = sarif_b64()
        preview_path = f"/v1/security/assessments/{import_item['id']}/sarif-preview"
        import_path = f"/v1/security/assessments/{import_item['id']}/sarif-import"
        with pytest.raises(urllib.error.HTTPError) as private_preview:
            call("POST", preview_path, {"target": "workspace://current", "sarif_base64": encoded}, authorised=False)
        assert private_preview.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as wrong_preview_scope:
            call("POST", preview_path, {"target": "https://outside.example", "sarif_base64": encoded})
        assert wrong_preview_scope.value.code == 400
        preview = json.loads(call("POST", preview_path, {"target": "workspace://current", "sarif_base64": encoded}).read())
        assert preview["execution"] == "read_only_report_parse_no_scanner_or_target_contact"
        assert preview["preview"]["results_seen"] == preview["preview"]["findings_imported"] == 1
        assert raw_sarif not in json.dumps(preview)
        untouched = json.loads(call("GET", f"/v1/security/assessments/{import_item['id']}").read())["assessment"]
        assert untouched["findings"] == [] and untouched["events"] == import_item["events"]
        for invalid in ({"target": "workspace://current", "sarif_base64": encoded},
                        {"target": "workspace://current", "sarif_base64": encoded, "expected_sha256": "0" * 64}):
            with pytest.raises(urllib.error.HTTPError) as unreviewed_import:
                call("POST", import_path, invalid)
            assert unreviewed_import.value.code == 400
        untouched = json.loads(call("GET", f"/v1/security/assessments/{import_item['id']}").read())["assessment"]
        assert untouched["findings"] == [] and untouched["events"] == import_item["events"]
        imported = json.loads(call("POST", import_path, {"target": "workspace://current", "sarif_base64": encoded,
                                                           "expected_sha256": preview["preview"]["sha256"]}).read())
        assert imported["findings_imported"] == 1 and imported["provenance"] == "unverified_external_report_no_scanner_execution"
        assert imported["sha256"] == preview["preview"]["sha256"]
        assert raw_sarif not in json.dumps(imported)
        compare_path = f"/v1/security/assessments/{import_item['id']}/sarif-compare"
        with pytest.raises(urllib.error.HTTPError) as private_compare:
            call("POST", compare_path, {"target": "workspace://current", "sarif_base64": encoded}, authorised=False)
        assert private_compare.value.code == 401
        same_report = json.loads(call("POST", compare_path, {"target": "workspace://current", "sarif_base64": encoded}).read())
        assert same_report["comparison"]["status"] == "unchanged"
        assert same_report["comparison"]["findings_changed"] is False
        changed_report = json.loads(call("POST", compare_path, {"target": "workspace://current", "sarif_base64": sarif_b64([])[0]}).read())
        assert changed_report["comparison"]["status"] == "changed_requires_owner_review"
        assert raw_sarif not in json.dumps(changed_report)
        assert len(json.loads(call("GET", f"/v1/security/assessments/{import_item['id']}").read())["assessment"]["findings"]) == 1
        assert "provenance unverified" in json.loads(call("GET", f"/v1/security/assessments/{import_item['id']}/report").read())["markdown"]
        monkeypatch.setattr("omnix.security_assessments.review_passive_https_headers", lambda target: {
            "target": target, "method": "HEAD", "status": 200,
            "headers": {key: True for key in (
                "strict-transport-security", "content-security-policy-frame-ancestors", "x-content-type-options",
                "referrer-policy", "permissions-policy", "x-frame-options")},
            "findings": [],
        })
        passive_payload = assessment_payload(targets=["https://example.org"], methods=["website_passive"])
        passive = json.loads(call("POST", "/v1/security/assessments", passive_payload).read())["assessment"]
        with pytest.raises(urllib.error.HTTPError) as denied_scope:
            call("POST", f"/v1/security/assessments/{passive['id']}/passive-http-review", {"target": "https://outside.example"})
        assert denied_scope.value.code == 400
        result = json.loads(call("POST", f"/v1/security/assessments/{passive['id']}/passive-http-review", {"target": "https://example.org"}).read())
        assert result["execution"] == "one_dns_pinned_https_head_no_credentials_no_redirect_no_body_retention"
        assert result["findings_recorded"] == 0
        with pytest.raises(urllib.error.HTTPError) as disabled_method:
            call("POST", f"/v1/security/assessments/{item['id']}/passive-http-review", {"target": "http://127.0.0.1:8080"})
        assert disabled_method.value.code == 400
        closure_path = f"/v1/security/assessments/{item['id']}/closure-review"
        with pytest.raises(urllib.error.HTTPError) as private_closure:
            call("GET", closure_path, authorised=False)
        assert private_closure.value.code == 401
        closure = json.loads(call("GET", closure_path).read())["review"]
        assert closure["assessment_id"] == item["id"] and closure["total_findings"] == 1
        assert "Owner accepts" not in json.dumps(closure)
        with pytest.raises(urllib.error.HTTPError) as unreviewed_close:
            call("POST", f"/v1/security/assessments/{item['id']}/state", {"state": "closed", "expected_state": "authorised"})
        assert unreviewed_close.value.code == 400
        closed = json.loads(call("POST", f"/v1/security/assessments/{item['id']}/state", {
            "state": "closed", "expected_state": "authorised", "closure_snapshot": closure["snapshot_sha256"],
            "owner_acknowledged": True}).read())["assessment"]
        assert closed["state"] == "closed"
        with pytest.raises(urllib.error.HTTPError) as closed_transition:
            call("POST", f"/v1/security/assessments/{item['id']}/findings/{finding['id']}/state", {"state": "triaged", "expected_state": "accepted", "expected_updated": accepted["updated"],
                 "reopen_cause": "risk_reassessment", "reopen_reason": "The synthetic accepted risk needs another owner review."})
        assert closed_transition.value.code == 400
        after_close = json.loads(call("GET", f"/v1/security/assessments/{item['id']}").read())["assessment"]
        assert after_close["findings"][0]["state"] == "accepted"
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


def test_local_source_review_detects_imported_unverified_tls_context(tmp_path):
    from omnix.security_assessments import review_python_source
    fixture = tmp_path / "tls_fixture.py"
    fixture.write_text("import ssl as tls\nfrom ssl import _create_unverified_context as unsafe\n"
                       "a = tls._create_unverified_context()\nb = unsafe()\n", encoding="utf-8")
    review = review_python_source(tmp_path, fixture.name)
    assert review["rule_set"] == "omnix-python-patterns-v4"
    assert [(f["rule_id"], f["line"]) for f in review["findings"]] == [
        ("python.disabled-tls-verification", 3), ("python.disabled-tls-verification", 4)]
    assert all("_create_unverified_context" not in f["summary"] for f in review["findings"])
    fixture.write_text("import ssl as tls\ntls = replacement\ntls._create_unverified_context()\n", encoding="utf-8")
    assert not review_python_source(tmp_path, fixture.name)["findings"]
