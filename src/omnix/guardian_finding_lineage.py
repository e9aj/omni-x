"""Read-only inspection of recorded Guardian carry-forward links.

Links identify current saved records, not historical revisions or verified fixes.
"""
from __future__ import annotations

import math
import re
import unicodedata

from .security_assessments import EMAIL, SECRET, FINDING_STATES, SEVERITIES

_ID = r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"
_LINK = re.compile(rf"Owner reviewed carry-forward from assessment ({_ID}), finding ({_ID})")
MAX_HOPS = 10


def inspect_finding_lineage(store, assessment_id: str, finding_id: str, body: object) -> dict:
    """Return bounded current metadata only, following corroborated creation links."""
    if (not isinstance(assessment_id, str) or not re.fullmatch(_ID, assessment_id)
            or not isinstance(finding_id, str) or not re.fullmatch(_ID, finding_id)
            or not isinstance(body, dict) or set(body) != {"expected_updated"}
            or type(body["expected_updated"]) not in (int, float)
            or not math.isfinite(body["expected_updated"]) or body["expected_updated"] <= 0):
        raise ValueError("Invalid finding lineage request.")
    with store._lock:
        db = store.db
        db.execute("BEGIN")
        try:
            current = (assessment_id, finding_id)
            seen = set()
            ancestors = []
            target = None
            truncated = False
            while True:
                if current in seen:
                    raise ValueError("The saved finding lineage contains a cycle.")
                seen.add(current)
                row = db.execute("SELECT f.id,f.assessment_id,f.title,f.severity,f.target,f.source,f.state,f.updated, "
                                 "a.title AS assessment_title FROM security_assessment_findings f "
                                 "JOIN security_assessments a ON a.id=f.assessment_id WHERE f.assessment_id=? AND f.id=?", current).fetchone()
                if (not row or type(row["updated"]) not in (int, float) or not math.isfinite(row["updated"])
                        or row["updated"] <= 0 or row["severity"] not in SEVERITIES or row["state"] not in FINDING_STATES
                        or (target is not None and row["target"] != target)):
                    raise ValueError("The saved finding lineage cannot be confirmed.")
                if target is None:
                    target = row["target"]
                    if row["updated"] != body["expected_updated"]:
                        raise ValueError("The finding changed. Refresh before inspecting its lineage.")
                else:
                    titles = (row["title"], row["assessment_title"])
                    if any(not isinstance(title, str) or not title.strip() or len(title) > 160 or SECRET.search(title)
                           or EMAIL.search(title) or any(unicodedata.category(c) in {"Cc", "Cf"} for c in title) for title in titles):
                        raise ValueError("The saved finding lineage cannot be safely displayed.")
                    ancestors.append({"assessment_id": current[0], "finding_id": current[1], "title": row["title"],
                                      "assessment_title": row["assessment_title"],
                                      "severity": row["severity"], "state": row["state"], "updated": row["updated"]})
                source = row["source"]
                if not isinstance(source, str) or not source.casefold().startswith("carry-forward "):
                    break
                if len(ancestors) >= MAX_HOPS:
                    truncated = True
                    break
                events = db.execute("SELECT detail FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
                                    "AND kind='finding_recorded' ORDER BY id LIMIT 2", current).fetchall()
                match = _LINK.fullmatch(events[0]["detail"]) if len(events) == 1 and isinstance(events[0]["detail"], str) else None
                if not match or source != f"Carry-forward {match[2]}":
                    raise ValueError("The saved finding lineage cannot be confirmed.")
                current = (match[1], match[2])
            result = {"assessment_id": assessment_id, "finding_id": finding_id, "updated": body["expected_updated"],
                      "ancestors": ancestors, "truncated": truncated,
                      "provenance": "saved_links_current_metadata_not_historical_verification"}
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
