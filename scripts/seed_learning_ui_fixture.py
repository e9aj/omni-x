"""Seed completed and failed synthetic tasks in a fresh packaged-UI database."""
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
    task_id = store.create_job("Packaged task learning synthetic fixture")
    if not store.finish_job(task_id, "completed", result="Synthetic parent result; no provider was called"):
        raise SystemExit("Could not complete the synthetic learning parent")
    child_id = store.create_job("Synthetic Workforce history fixture", parent_job_id=task_id, delegation_role="Synthetic reviewer")
    if not store.finish_job(child_id, "completed", result="Synthetic result; no provider was called"):
        raise SystemExit("Could not complete the synthetic learning fixture")
    store.db.execute("UPDATE delegations SET state='completed', result='Synthetic result; no provider was called' WHERE child_job_id=?", (child_id,))
    store.db.commit()
    failed_id = store.create_job("Packaged failed task learning synthetic fixture")
    if not store.finish_job(failed_id, "failed", error="Synthetic failure; no provider was called"):
        raise SystemExit("Could not seed the synthetic failed learning task")
    store.db.close()
    print(json.dumps({"completed": child_id, "failed": failed_id}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
