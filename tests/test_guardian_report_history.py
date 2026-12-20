"""Saved receipt review uses only disposable local assessment records."""
import base64
import json
import time

import pytest

from omnix.bandit_report import import_bandit_base64
from omnix.guardian_report_history import read_report_history
from omnix.security_assessments import validate_create
from omnix.store import Store


def assessment(store, target="workspace://current"):
    return store.create_security_assessment(validate_create({
        "title": "Synthetic receipt review", "engagement": "internal", "targets": [target],
        "methods": ["report_import"], "authorization_note": "Fixture authorisation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))


def bandit(count, marker):
    result = {"test_id": "B301", "issue_severity": "HIGH", "issue_confidence": "MEDIUM",
              "line_number": 12, "code": "private source", "issue_text": "private message"}
    raw = json.dumps({"errors": [], "results": [result] * count, "marker": marker}).encode()
    return import_bandit_base64(base64.b64encode(raw).decode(), "workspace://current")


def request(item, **overrides):
    return {"expected_updated": item["updated"], "target": "workspace://current",
            "baseline_id": None, "current_id": None} | overrides


def test_saved_receipts_compare_without_finding_changes_or_raw_report(tmp_path):
    store = Store(tmp_path / "receipts.sqlite3")
    try:
        item = assessment(store)
        other = assessment(store)
        store.record_security_bandit_import(item["id"], bandit(2, "first"))
        item = store.record_security_bandit_import(item["id"], bandit(1, "second"))
        store.record_security_bandit_import(other["id"], bandit(1, "other"))
        before = store.security_assessment(item["id"])
        changes = store.db.total_changes
        history = read_report_history(store, item["id"], request(item))
        assert len(history["receipts"]) == 2 and history["comparison"] is None
        recent, older = history["receipts"]
        assert recent["format"] == older["format"] == "bandit"
        compared = read_report_history(store, item["id"], request(item, baseline_id=older["event_id"], current_id=recent["event_id"]))
        assert compared["comparison"] == {"baseline_id": older["event_id"], "current_id": recent["event_id"],
                                          "results_count_difference": -1, "imported_count_difference": -1,
                                          "same_digest": False, "receipts": [older, recent]}
        assert "private" not in json.dumps(compared)
        assert store.db.total_changes == changes and store.security_assessment(item["id"]) == before
        other_id = read_report_history(store, other["id"], request(store.security_assessment(other["id"])))["receipts"][0]["event_id"]
        for invalid in (request(item, baseline_id=older["event_id"], current_id=other_id),
                        request(item, baseline_id=True, current_id=recent["event_id"]),
                        request(item, baseline_id=recent["event_id"], current_id=recent["event_id"]),
                        request(item, target="https://outside.example"), request(item, expected_updated=item["updated"] + 1),
                        request(item, extra="private")):
            with pytest.raises(ValueError):
                read_report_history(store, item["id"], invalid)
    finally:
        store.db.close()


def test_receipt_pages_allow_cross_page_comparison_without_writes(tmp_path):
    store = Store(tmp_path / "pages.sqlite3")
    try:
        item = assessment(store)
        with store.db:
            for index in range(43):
                detail = {"sha256": f"{index:064x}", "target": "workspace://current", "results_seen": index,
                          "findings_imported": index, "provenance": "unverified"}
                store.db.execute("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) "
                                 "VALUES (?,'bandit_imported',?,?)", (item["id"], json.dumps(detail), time.time()))
        changes = store.db.total_changes
        first = read_report_history(store, item["id"], request(item))
        second = read_report_history(store, item["id"], request(item, before_id=first["next_before_id"]))
        third = read_report_history(store, item["id"], request(item, before_id=second["next_before_id"]))
        assert [len(page["receipts"]) for page in (first, second, third)] == [20, 20, 3]
        assert third["next_before_id"] is None
        recent, old = first["receipts"][0], third["receipts"][-1]
        compared = read_report_history(store, item["id"], request(
            item, before_id=second["next_before_id"], baseline_id=old["event_id"], current_id=recent["event_id"]))
        assert compared["comparison"]["receipts"] == [old, recent]
        assert compared["comparison"]["results_count_difference"] == 42
        assert store.db.total_changes == changes
        for cursor in (True, 0, -1, "20", 2**53):
            with pytest.raises(ValueError):
                read_report_history(store, item["id"], request(item, before_id=cursor))
    finally:
        store.db.close()


def test_invalid_or_cross_format_receipts_fail_closed(tmp_path):
    store = Store(tmp_path / "invalid.sqlite3")
    try:
        item = assessment(store)
        item = store.record_security_bandit_import(item["id"], bandit(1, "one"))
        receipt = read_report_history(store, item["id"], request(item))["receipts"][0]
        with store.db:
            detail = {"sha256": "a" * 64, "target": "workspace://current", "results_seen": 0,
                      "findings_imported": 0, "provenance": "unverified"}
            cursor = store.db.execute("INSERT INTO security_assessment_events(assessment_id,kind,detail,created) "
                                      "VALUES (?,'sarif_imported',?,?)", (item["id"], json.dumps(detail), time.time()))
        with pytest.raises(ValueError, match="same format"):
            read_report_history(store, item["id"], request(item, baseline_id=receipt["event_id"], current_id=cursor.lastrowid))
        for invalid in (detail | {"provenance": "verified"}, detail | {"raw": "private"},
                        detail | {"results_seen": True}, detail | {"target": "https://outside.example"}):
            with store.db:
                store.db.execute("UPDATE security_assessment_events SET detail=? WHERE id=?", (json.dumps(invalid), cursor.lastrowid))
            with pytest.raises(ValueError):
                read_report_history(store, item["id"], request(item))
    finally:
        store.db.close()
