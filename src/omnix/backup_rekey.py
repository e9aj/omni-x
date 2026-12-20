"""Local passphrase rotation for an authenticated portable archive.

The source and live data are never modified. A new encrypted file is published
only after authenticating the original and checking the new ciphertext.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import uuid
from contextlib import nullcontext
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .brain import _posix_directory, _reject_windows_devices, _windows_pin_directories
from .portable_backup import MAGIC, _key, _read_archive, _verified_blob


def _decrypt(blob: bytes, password: str) -> bytes:
    header = blob[:len(MAGIC) + 28]
    salt, nonce = header[len(MAGIC):len(MAGIC) + 16], header[len(MAGIC) + 16:]
    return AESGCM(_key(password, salt)).decrypt(nonce, blob[len(header):], header)


def preview_archive_rekey(source: Path, old_passphrase: str) -> dict:
    blob = _read_archive(source)
    metadata, _, _ = _verified_blob(blob, old_passphrase)
    return {**metadata, "archive_sha256": hashlib.sha256(blob).hexdigest(),
            "writes_performed": False, "original_preserved": True}


def _publish_new(destination: Path, data: bytes) -> None:
    """Publish a complete encrypted file without replacing an existing name."""
    target = destination.expanduser().absolute()
    if ".." in destination.parts or not target.name or not target.parent.is_dir():
        raise ValueError("invalid new archive destination")
    if os.name == "nt":
        _reject_windows_devices(target)
    if any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
           for part in (target, *target.parents)):
        raise ValueError("redirected archive destination")
    if target.parent.resolve(strict=True) != target.parent:
        raise ValueError("redirected archive destination")
    temporary = ".omnix-rekey-" + uuid.uuid4().hex + ".tmp"
    if os.name == "nt":
        with _windows_pin_directories(target.parent, target.parent):
            temp = target.parent / temporary
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_BINARY, 0o600)
            published = False
            try:
                with os.fdopen(fd, "wb") as output:
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
                # Windows rename is atomic and refuses an existing destination.
                os.rename(temp, target)
                published = True
            finally:
                if not published:
                    try:
                        temp.unlink()
                    except FileNotFoundError:
                        pass
    else:
        with _posix_directory(Path(target.anchor), target.parent) as directory:
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
            try:
                with os.fdopen(fd, "wb") as output:
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
                # Link is atomic and cannot replace an existing destination.
                os.link(temporary, target.name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
            finally:
                os.unlink(temporary, dir_fd=directory)
            os.fsync(directory)


def rekey_encrypted_export(source: Path, destination: Path, old_passphrase: str,
                           new_passphrase: str, expected_archive_sha256: str) -> dict:
    if not isinstance(expected_archive_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_archive_sha256):
        raise ValueError("archive review fingerprint is invalid")
    if not isinstance(old_passphrase, str) or not isinstance(new_passphrase, str) or hmac.compare_digest(
            old_passphrase.encode("utf-8"), new_passphrase.encode("utf-8")):
        raise ValueError("choose a different new passphrase")
    # Check the new passphrase before any destination work.
    salt, nonce = os.urandom(16), os.urandom(12)
    key = _key(new_passphrase, salt)
    blob = _read_archive(source)
    if hashlib.sha256(blob).hexdigest() != expected_archive_sha256:
        raise ValueError("archive changed since review")
    metadata, _, _ = _verified_blob(blob, old_passphrase)
    plaintext = _decrypt(blob, old_passphrase)
    header = MAGIC + salt + nonce
    rotated = header + AESGCM(key).encrypt(nonce, plaintext, header)
    # Verify the exact bytes before publishing, including all manifest entries.
    checked, _, _ = _verified_blob(rotated, new_passphrase)
    if checked != metadata or _decrypt(rotated, new_passphrase) != plaintext:
        raise ValueError("new archive verification failed")
    _publish_new(destination, rotated)
    # A failure after publication leaves the encrypted file for inspection.
    published = _read_archive(destination)
    if not hmac.compare_digest(published, rotated):
        raise ValueError("published archive could not be verified")
    return {**metadata, "new_archive_sha256": hashlib.sha256(published).hexdigest(),
            "export_verified": True, "original_preserved": True}
