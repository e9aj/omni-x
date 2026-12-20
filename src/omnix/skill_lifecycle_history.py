"""Read-only, provenance-checked history of local skill switches."""
import hashlib
import json
import math

from .skill_revision_history import DIGEST, revision_detail, valid_skill_name


def skill_lifecycle_history(store, name, before=None):
    if not valid_skill_name(name) or (before is not None and (
            type(before) is not int or not 1 <= before <= 9007199254740991)):
        raise ValueError("Skill lifecycle request is invalid.")
    prefix = json.dumps({"source_name": name}, separators=(",", ":"))[:-1] + ","
    # A switch is relevant to its revision or to its recorded direct parent.
    args = (name, len(prefix), prefix)
    with store._lock:
        if before is not None and not store.db.execute(
                """SELECT e.id FROM skill_events e WHERE e.event IN ('revision-activated','revision-rolled-back')
                AND (e.skill=? OR EXISTS (SELECT 1 FROM skill_events s WHERE s.skill=e.skill
                AND s.event='revision-staged' AND substr(s.detail,1,?)=?)) AND e.id=?""", (*args, before)).fetchone():
            raise ValueError("Skill lifecycle cursor is unavailable.")
        rows = store.db.execute(
            """SELECT e.id,e.skill,e.event,e.detail,e.created FROM skill_events e
            WHERE e.event IN ('revision-activated','revision-rolled-back')
            AND (e.skill=? OR EXISTS (SELECT 1 FROM skill_events s WHERE s.skill=e.skill
            AND s.event='revision-staged' AND substr(s.detail,1,?)=?))
            AND (? IS NULL OR e.id<?) ORDER BY e.id DESC LIMIT 21""", (*args, before, before)).fetchall()
        entries = []
        for row in rows[:20]:
            try:
                review = json.loads(row["detail"])
                keys = {"revision_name", "revision_sha256", "source_name", "source_sha256", "lineage_event_id", "review_sha256"}
                if row["event"] == "revision-rolled-back":
                    keys.add("source_enabled")
                if (set(review) != keys or not valid_skill_name(row["skill"])
                        or review["revision_name"] != row["skill"] or review["source_name"] == row["skill"]
                        or name not in (row["skill"], review["source_name"])
                        or type(review["lineage_event_id"]) is not int
                        or not 1 <= review["lineage_event_id"] < row["id"] <= 9007199254740991
                        or type(row["created"]) not in (int, float) or not math.isfinite(row["created"])
                        or not 0 < row["created"] <= 253402300799
                        or not isinstance(review["review_sha256"], str) or not DIGEST.fullmatch(review["review_sha256"])
                        or ("source_enabled" in review and type(review["source_enabled"]) is not bool)):
                    raise ValueError
                detail = revision_detail(review["source_name"], review["source_sha256"], review["revision_sha256"])
                canonical = json.dumps({k: v for k, v in review.items() if k != "review_sha256"},
                                       sort_keys=True, separators=(",", ":"))
                if (hashlib.sha256(canonical.encode()).hexdigest() != review["review_sha256"]
                        or json.dumps(review, sort_keys=True, separators=(",", ":")) != row["detail"]):
                    raise ValueError
                lineage = store.db.execute("SELECT skill,event,detail FROM skill_events WHERE id=?",
                                           (review["lineage_event_id"],)).fetchone()
                if not lineage or lineage["skill"] != row["skill"] or lineage["event"] != "revision-staged" or lineage["detail"] != detail:
                    raise ValueError
            except (TypeError, KeyError, ValueError) as exc:
                raise ValueError("Skill lifecycle evidence is invalid.") from exc
            entries.append({"id": row["id"], "event": row["event"], "created": row["created"], **review})
    return {"name": name, "before": before, "entries": entries, "more": len(rows) > 20,
            "next_before": entries[-1]["id"] if len(rows) > 20 else None}
