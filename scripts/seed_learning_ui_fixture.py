"""Seed one completed synthetic task in a fresh packaged-UI test database."""
from __future__ import annotations

import os
from pathlib import Path

from omnix.store import Store


def main() -> int:
    root = os.environ.get("OMNIX_DATA_DIR")
    if not root:
        raise SystemExit("OMNIX_DATA_DIR must point at the isolated synthetic desktop data directory")
    store = Store(Path(root) / "omnix.sqlite3")
    task_id = store.create_job("Packaged task learning synthetic fixture")
    if not store.finish_job(task_id, "completed", result="Synthetic result; no provider was called"):
        raise SystemExit("Could not complete the synthetic learning fixture")
    store.db.close()
    print(task_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
