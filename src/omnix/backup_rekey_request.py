"""Strict desktop boundary for local encrypted archive passphrase rotation."""
from pathlib import Path
import sqlite3

from .backup_rekey import preview_archive_rekey, rekey_encrypted_export
from .backup_review import _local_absolute_path


def _path(value: object) -> Path:
    if not _local_absolute_path(value):
        raise ValueError("invalid archive path")
    path = Path(value)
    if ".." in path.parts or any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
                                 for part in (path, *path.parents)):
        raise ValueError("redirected archive path")
    return path


def rekey_backup_request(body: dict, database: Path, vault: Path) -> dict:
    if not isinstance(body, dict) or body.get("action") not in ("preview", "create"):
        raise ValueError("invalid archive rotation request")
    common = {"action", "archive", "old_passphrase"}
    expected = common if body["action"] == "preview" else common | {
        "destination", "new_passphrase", "archive_sha256", "confirmed"}
    if set(body) != expected or (body["action"] == "create" and body["confirmed"] is not True):
        raise ValueError("explicit archive rotation confirmation is required")
    archive = _path(body["archive"])
    old = body["old_passphrase"]
    if not isinstance(old, str) or not 12 <= len(old) <= 1024:
        raise ValueError("invalid archive passphrase")
    try:
        if body["action"] == "preview":
            return preview_archive_rekey(archive, old)
        destination = _path(body["destination"])
        target = destination.resolve(strict=False)
        protected = (database.resolve(strict=False).parent, vault.resolve(strict=False))
        if any(target == root or root in target.parents for root in protected) or target == archive.resolve(strict=True):
            raise ValueError("archive destination overlaps protected data")
        return rekey_encrypted_export(archive, destination, old, body["new_passphrase"], body["archive_sha256"])
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise ValueError("Archive rotation could not be verified. Check the selected files and passphrases. "
                         "If the new file exists, inspect it before retrying. The original was not modified.") from None
