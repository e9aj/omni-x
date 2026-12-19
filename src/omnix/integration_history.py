"""Bounded, metadata-only history for registered local integration records."""
from __future__ import annotations

import math
import re

from .integrations import IntegrationRegistry


_PAGE_SIZE = 25


def integration_history(registry: IntegrationRegistry, name: str, before: str | None = None) -> dict:
    """Read recorded lifecycle events without checking health or exposing details.

    The cursor is an exclusive SQLite row ID represented as text so JavaScript
    cannot round it. Only events for the requested registered name are returned.
    """
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,119}", name):
        raise ValueError("integration name is invalid")
    if registry.get(name) is None or registry.store is None:
        raise KeyError("integration not found")
    if before is not None and (not isinstance(before, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", before)
                               or int(before) > 2**63 - 1):
        raise ValueError("integration history cursor is invalid")
    # Store owns the connection and its shared lock. Never return detail, which
    # may contain arbitrary integration or provider text.
    with registry.store._lock:
        if before is None:
            rows = registry.store.db.execute(
                "SELECT id,event,created FROM integration_events WHERE name=? "
                "AND event IN ('installed','enabled','disabled','revoked','configured','configuration-cleared') "
                "ORDER BY id DESC LIMIT ?", (name, _PAGE_SIZE + 1),
            ).fetchall()
        else:
            rows = registry.store.db.execute(
                "SELECT id,event,created FROM integration_events WHERE name=? "
                "AND event IN ('installed','enabled','disabled','revoked','configured','configuration-cleared') "
                "AND id < ? ORDER BY id DESC LIMIT ?", (name, int(before), _PAGE_SIZE + 1),
            ).fetchall()
    page = rows[:_PAGE_SIZE]
    if any(not isinstance(row["created"], (int, float)) or not math.isfinite(row["created"]) for row in page):
        raise ValueError("integration history contains an invalid timestamp")
    return {"name": name,
            "events": [{"id": str(row["id"]), "event": row["event"], "created": row["created"]} for row in page],
            "next_before": str(page[-1]["id"]) if len(rows) > _PAGE_SIZE else None}
