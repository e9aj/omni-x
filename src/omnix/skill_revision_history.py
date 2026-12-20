"""Metadata-only history for separately created local skill revisions."""
from __future__ import annotations

import json
import math
import re

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
DIGEST = re.compile(r"[0-9a-f]{64}")


def valid_skill_name(name: object) -> bool:
    return isinstance(name, str) and len(name) <= 64 and bool(NAME.fullmatch(name))


def revision_detail(source: str, source_digest: str, revision_digest: str) -> str:
    if (not valid_skill_name(source) or not isinstance(source_digest, str) or not DIGEST.fullmatch(source_digest)
            or not isinstance(revision_digest, str) or not DIGEST.fullmatch(revision_digest)):
        raise ValueError("skill revision metadata is invalid")
    # The fixed prefix permits a bounded query for direct children without SQLite JSON extensions.
    return json.dumps({"source_name": source, "source_sha256": source_digest, "revision_sha256": revision_digest},
                      separators=(",", ":"))


def skill_revision_history(store, name: str, before: int | None = None) -> dict:
    if not valid_skill_name(name):
        raise ValueError("skill name is invalid")
    rows = store.skill_revision_events(name, 21, before)
    entries = []
    for row in rows[:20]:
        try:
            detail = json.loads(row["detail"])
            if (type(row["id"]) is not int or not 1 <= row["id"] <= 9007199254740991
                    or set(detail) != {"source_name", "source_sha256", "revision_sha256"}
                    or not valid_skill_name(row["skill"]) or type(row["created"]) not in (int, float)
                    or not math.isfinite(row["created"])
                    or row["created"] <= 0 or row["created"] > 253402300799
                    or revision_detail(detail["source_name"], detail["source_sha256"], detail["revision_sha256"]) != row["detail"]
                    or name not in (row["skill"], detail["source_name"])):
                raise ValueError
        except (TypeError, KeyError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("skill revision history is invalid") from exc
        entries.append({"id": row["id"], "name": row["skill"], "created": row["created"], **detail})
    return {"name": name, "before": before, "entries": entries, "more": len(rows) > 20,
            "next_before": entries[-1]["id"] if len(rows) > 20 else None}
