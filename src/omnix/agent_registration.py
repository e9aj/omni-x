"""Atomic, local-only registration of reviewed discovery metadata."""
from __future__ import annotations

import json
import time
import uuid

from .connection_catalog import agent_registration_endpoint, validate_reviewed_agent_registration


def register_reviewed_agent(store, value: object) -> str:
    """Check the complete active catalogue and insert in one SQLite transaction.

    This stores metadata only. It never contacts the endpoint or binds a secret.
    """
    name, metadata = validate_reviewed_agent_registration(value)
    endpoint = metadata["endpoint"]
    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        rows = store.db.execute(
            "SELECT name,metadata_json,revoked FROM custom_connections ORDER BY created DESC LIMIT 100"
        ).fetchall()
        if len(rows) >= 99:
            raise ValueError("local connection catalogue is too full to verify registration")
        for row in rows:
            if row["revoked"]:
                continue
            if row["name"].strip().casefold() == name.casefold():
                raise ValueError("an active connection already uses this name or endpoint")
            try:
                previous = json.loads(row["metadata_json"])["endpoint"]
                if not isinstance(previous, str):
                    raise ValueError
                # Existing HTTP entries cannot match a reviewed HTTPS endpoint.
                canonical = agent_registration_endpoint(previous) if previous.lower().startswith("https:") else None
            except (KeyError, TypeError, ValueError):
                raise ValueError("local connection catalogue could not be verified") from None
            if canonical == endpoint:
                raise ValueError("an active connection already uses this name or endpoint")
        ident = str(uuid.uuid4())
        store.db.execute(
            "INSERT INTO custom_connections(id,name,metadata_json,created) VALUES (?,?,?,?)",
            (ident, name, json.dumps(metadata, sort_keys=True), time.time()),
        )
    return ident
