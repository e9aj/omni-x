"""Local recovery review and explicitly confirmed private staging."""
import sqlite3
from pathlib import Path

from .portable_backup import (plan_offline_recovery, recovery_rollback_manifest,
                              stage_encrypted_export, verify_staged_export,
                              create_encrypted_export, verify_encrypted_export)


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
            plan["rollback_receipt"] = recovery_rollback_manifest(
                Path(body["archive"]), Path(body["stage"]), password, Path(path), secret,
                current_database=database, current_vault=vault)
        return plan
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Recovery review failed. Check the archive, private stage, passphrases and current data availability.") from None


def stage_backup(body: dict, database: Path, vault: Path) -> dict:
    """Restore only to a new private directory, then verify against the archive.

    Failed or unverified stages are retained for the owner to inspect. Live
    database and vault paths are never accepted as staging destinations.
    """
    if not isinstance(body, dict) or set(body) != {"archive", "destination", "passphrase", "confirmed"} or body["confirmed"] is not True:
        raise ValueError("explicit staging confirmation is required")
    if not all(_local_absolute_path(body[name]) for name in ("archive", "destination")):
        raise ValueError("invalid recovery path")
    password = body["passphrase"]
    if not isinstance(password, str) or not 12 <= len(password) <= 1024:
        raise ValueError("invalid recovery passphrase")
    try:
        archive, destination = Path(body["archive"]), Path(body["destination"])
        for path in (archive, destination):
            if any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
                   for part in (path, *path.parents)):
                raise ValueError("redirected recovery path")
        target = destination.resolve(strict=False)
        protected = (database.resolve(strict=False).parent, vault.resolve(strict=False))
        if any(target == root or root in target.parents or target in root.parents for root in protected):
            raise ValueError("destination overlaps live data")
        if target == archive.resolve(strict=True) or target in archive.resolve(strict=True).parents:
            raise ValueError("destination overlaps archive")
        stage_encrypted_export(archive, destination, password)
        verify_staged_export(archive, destination, password)
        return {"stage_verified": True, "live_cutover_supported": False,
                "writes_confined_to_new_stage": True}
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Staging failed or could not be verified. If the new directory exists, inspect it before retrying. Live data was not replaced.") from None


def verify_backup_stage(body: dict) -> dict:
    """Recheck an existing stage against its authenticated archive without writes."""
    if not isinstance(body, dict) or set(body) != {"archive", "stage", "passphrase"}:
        raise ValueError("invalid stage verification request")
    if not all(_local_absolute_path(body[name]) for name in ("archive", "stage")):
        raise ValueError("invalid recovery path")
    password = body["passphrase"]
    if not isinstance(password, str) or not 12 <= len(password) <= 1024:
        raise ValueError("invalid recovery passphrase")
    try:
        archive, stage = Path(body["archive"]), Path(body["stage"])
        for path in (archive, stage):
            if any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
                   for part in (path, *path.parents)):
                raise ValueError("redirected recovery path")
        metadata = verify_staged_export(archive, stage, password)
        return {"stage_verified": True, "writes_performed": False, "live_cutover_supported": False, **metadata}
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Stage could not be verified against the authenticated archive. No recovery was performed.") from None


def export_backup(body: dict, database: Path, vault: Path) -> dict:
    """Create and authenticate a new encrypted export, without replacing files."""
    if not isinstance(body, dict) or set(body) != {"destination", "passphrase", "confirmed"} or body["confirmed"] is not True:
        raise ValueError("explicit export confirmation is required")
    if not _local_absolute_path(body["destination"]):
        raise ValueError("invalid export path")
    password = body["passphrase"]
    if not isinstance(password, str) or not 12 <= len(password) <= 1024:
        raise ValueError("invalid export passphrase")
    try:
        destination = Path(body["destination"])
        if any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
               for part in (destination, *destination.parents)):
            raise ValueError("redirected export path")
        target = destination.resolve(strict=False)
        protected = (database.resolve(strict=False).parent, vault.resolve(strict=False))
        if any(target == root or root in target.parents for root in protected):
            raise ValueError("export overlaps live data")
        created = create_encrypted_export(database, vault, destination, password)
        verified = verify_encrypted_export(destination, password)
        if created != verified:
            raise ValueError("export verification failed")
        return {"export_verified": True, **verified}
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Export failed or could not be verified. Inspect the selected new file if it exists. Live data was not replaced.") from None
