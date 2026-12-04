"""Seed a no-provider conversation and FIFO messages for packaged UI review."""
from __future__ import annotations

import json
import os
from pathlib import Path

from omnix.store import Store


def main() -> int:
    root = os.environ.get("OMNIX_DATA_DIR")
    if not root:
        raise SystemExit("OMNIX_DATA_DIR must point at the isolated synthetic desktop data directory")
    store = Store(Path(root) / "omnix.sqlite3")
    title = "Queued follow-up UI fixture"
    session_id = store.new_session(title)
    first = "Synthetic first queued follow-up"
    second = "Synthetic second queued follow-up"
    store.add_queued_message(session_id, first)
    store.add_queued_message(session_id, second)
    store.db.close()
    print(json.dumps({"session_id": session_id, "title": title, "first": first, "second": second}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
