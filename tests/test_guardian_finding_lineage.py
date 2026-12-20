"""Synthetic, isolated Guardian lineage inspection tests."""
import time

import pytest

from omnix.guardian_finding_lineage import inspect_finding_lineage
from omnix.security_assessments import validate_create
from omnix.store import Store


def assessment(store, title="Synthetic assessment"):
    return store.create_security_assessment(validate_create({
        "title": title, "engagement": "internal", "targets": ["workspace://current"],
        "methods": ["source_review"], "authorization_note": "Synthetic authorisation",
        "authorization_expires": time.time() + 3600, "authorization_attested": True,
    }))


def chain(store, count):
    record = assessment(store)
    finding = store.add_security_finding(record["id"], {
        "title": "Synthetic original", "severity": "low", "target": "workspace://current",
        "source": "Manual review", "summary": "Private synthetic summary", "recommendation": "Review locally",
    })
    records = [(store.security_assessment(record["id"]), finding)]
    for index in range(count):
        source, original = records[-1]
        destination = assessment(store, f"Synthetic assessment {index}")
        created = store.carry_forward_security_finding(destination["id"], {
            "source_assessment_id": source["id"], "source_finding_id": original["id"],
            "expected_source_updated": source["updated"], "expected_finding_updated": original["updated"],
            "expected_destination_updated": destination["updated"], "title": f"Synthetic copy {index}",
            "severity": "low", "summary": "Private synthetic summary", "recommendation": "Review locally",
            "owner_acknowledged": True,
        })
        record = store.security_assessment(destination["id"])
        records.append((record, next(item for item in record["findings"] if item["id"] == created["id"])))
    return records


def inspect(store, pair):
    assessment_record, finding = pair
    return inspect_finding_lineage(store, assessment_record["id"], finding["id"], {"expected_updated": finding["updated"]})


def test_lineage_follows_owned_links_without_notes_or_decisions(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        records = chain(store, 2)
        result = inspect(store, records[-1])
        assert [row["finding_id"] for row in result["ancestors"]] == [records[1][1]["id"], records[0][1]["id"]]
        assert result["truncated"] is False
        assert all(set(row) == {"assessment_id", "finding_id", "assessment_title", "title", "severity", "state", "updated"}
                   for row in result["ancestors"])
        assert "Private synthetic summary" not in str(result)
        assert inspect(store, records[0])["ancestors"] == []
        with pytest.raises(ValueError, match="changed"):
            inspect_finding_lineage(store, records[-1][0]["id"], records[-1][1]["id"], {"expected_updated": 1})
        with pytest.raises(ValueError):
            inspect_finding_lineage(store, records[0][0]["id"], records[-1][1]["id"], {"expected_updated": records[-1][1]["updated"]})
    finally:
        store.db.close()


def test_lineage_rejects_unconfirmed_links_and_sensitive_titles(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        records = chain(store, 1)
        child = records[-1][1]
        store.db.execute("UPDATE security_assessment_events SET detail=? WHERE finding_id=? AND kind='finding_recorded'",
                         ("unconfirmed source", child["id"]))
        store.db.commit()
        with pytest.raises(ValueError, match="cannot be confirmed"):
            inspect(store, records[-1])
        store.db.execute("UPDATE security_assessment_events SET detail=? WHERE finding_id=? AND kind='finding_recorded'",
                         (f'Owner reviewed carry-forward from assessment {records[0][0]["id"]}, finding {records[0][1]["id"]}', child["id"]))
        store.db.execute("UPDATE security_assessment_findings SET title=? WHERE id=?", ("password=example", records[0][1]["id"]))
        store.db.commit()
        with pytest.raises(ValueError, match="safely displayed"):
            inspect(store, records[-1])
    finally:
        store.db.close()


def test_lineage_caps_history_and_rejects_cycles(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        records = chain(store, 11)
        result = inspect(store, records[-1])
        assert len(result["ancestors"]) == 10 and result["truncated"] is True
        root, child = records[0], records[1]
        store.db.execute("UPDATE security_assessment_findings SET source=? WHERE id=?", (f'Carry-forward {child[1]["id"]}', root[1]["id"]))
        store.db.execute("UPDATE security_assessment_events SET detail=? WHERE finding_id=? AND kind='finding_recorded'",
                         (f'Owner reviewed carry-forward from assessment {child[0]["id"]}, finding {child[1]["id"]}', root[1]["id"]))
        store.db.commit()
        with pytest.raises(ValueError, match="cycle"):
            inspect(store, child)
    finally:
        store.db.close()
