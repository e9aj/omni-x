"""Local authenticated recovery review. Never writes or returns archive contents."""
import sqlite3
from pathlib import Path

from .portable_backup import plan_offline_recovery, recovery_rollback_manifest


def _local_absolute_path(value: object) -> bool:
    return (isinstance(value, str) and 1 <= len(value) <= 400
            and "\x00" not in value and not value.startswith(("\\", "//"))
            and Path(value).is_absolute())


def review_backup(body: dict, database: Path, vault: Path) -> dict:
    if not isinstance(body, dict) or set(body) - {"archive", "stage", "passphrase", "rollback", "rollback_passphrase"}:
        raise ValueError("invalid recovery review")
    for name in ("archive", "stage"):
        value = body.get(name)
        if not _local_absolute_path(value):
            raise ValueError("invalid recovery path")
    password = body.get("passphrase")
    if not isinstance(password, str) or not 12 <= len(password) <= 1024:
        raise ValueError("invalid recovery passphrase")
    try:
        for name in ("archive", "stage", "rollback"):
            if name not in body:
                continue
            if not _local_absolute_path(body[name]):
                raise ValueError("invalid recovery path")
            path = Path(body[name])
            if any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
                   for part in (path, *path.parents)):
                raise ValueError("redirected recovery path")
        plan = plan_offline_recovery(Path(body["archive"]), Path(body["stage"]), password, database, vault)
        if "rollback" in body or "rollback_passphrase" in body:
            path, secret = body.get("rollback"), body.get("rollback_passphrase")
            if not _local_absolute_path(path) or not isinstance(secret, str) or not 12 <= len(secret) <= 1024:
                raise ValueError("invalid rollback review")
            plan["rollback_receipt"] = recovery_rollback_manifest(Path(body["archive"]), Path(body["stage"]), password, Path(path), secret)
        return plan
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Recovery review failed. Check the archive, private stage, passphrases and current data availability.") from None
