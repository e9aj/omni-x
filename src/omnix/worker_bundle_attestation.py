"""Offline admission of an exact, owner-signed Windows worker bundle.

The caller supplies an independently trusted SPKI fingerprint. No trust root is
bundled yet. A valid signature establishes byte identity, not LPAC isolation.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
from types import MappingProxyType
from typing import Mapping

from . import __version__

_DOMAIN = b"OMNI-X-WINDOWS-WORKER-BUNDLE-V1\0"
_EXE = "omnix-isolated-worker.exe"
_REQUIRED = frozenset({_EXE, "_internal/python313.dll", "_internal/base_library.zip"})
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_PART = re.compile(r"[A-Za-z0-9_+.@ -]{1,120}\Z")
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?\Z", re.I)
_MAX_FILES, _MAX_FILE, _MAX_TOTAL = 2001, 400_000_000, 750_000_000
_MAX_MANIFEST = 2_000_000

# A release owner must independently establish and review a real key pin before
# any product worker can be admitted. Never obtain this pin from the bundle.
PRODUCT_WORKER_SIGNING_KEY_SHA256: str | None = None


class WorkerAttestationError(ValueError):
    """The worker identity could not be established."""


def _valid_path(value: object) -> bool:
    if not isinstance(value, str) or not 1 <= len(value) <= 512:
        return False
    parts = value.split("/")
    if value != _EXE and (len(parts) < 2 or parts[0] != "_internal"):
        return False
    return (len(parts) <= 13 and all(_PART.fullmatch(part) and part not in {".", ".."}
            and not part.endswith((" ", ".")) and not _DEVICE.fullmatch(part.split(".", 1)[0].rstrip(" "))
            for part in parts))


def _open_regular(path: Path):
    """Pin the file while reading and reject redirects and hard links."""
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400 or path.resolve(strict=True) != path):
        raise WorkerAttestationError("Worker bundle contains an unsupported entry")
    if os.name == "nt":
        from .brain import _windows_open_pinned_regular_file
        from .native_browser import _windows_final_path
        stream = os.fdopen(_windows_open_pinned_regular_file(path, deny_write_sharing=True), "rb")
        try:
            if _windows_final_path(stream) != path:
                raise WorkerAttestationError("Worker bundle entry was redirected")
        except BaseException:
            stream.close()
            raise
    else:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        stream = os.fdopen(fd, "rb")
    opened = os.fstat(stream.fileno())
    if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or opened.st_size != info.st_size:
        stream.close()
        raise WorkerAttestationError("Worker bundle entry changed")
    if os.name != "nt" and (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
        stream.close()
        raise WorkerAttestationError("Worker bundle entry changed")
    return stream


def _read_bounded(path: Path, limit: int) -> bytes:
    with _open_regular(path) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise WorkerAttestationError("Worker attestation exceeds its size limit")
    return data


def verify_staged_identity(inventory: Mapping[str, tuple[int, str]], name: str, size: int, digest: bytes) -> None:
    """Bind the bytes copied into the private runtime to the signed inventory."""
    expected = inventory.get(name)
    if (expected is None or type(size) is not int or size != expected[0] or len(digest) != 32
            or not hmac.compare_digest(digest.hex(), expected[1])):
        raise WorkerAttestationError("Staged worker file differs from its attestation")


def verify_signed_inventory(manifest: bytes, signature: bytes, public_key: bytes,
                            trusted_key_sha256: str) -> Mapping[str, tuple[int, str]]:
    """Verify canonical signed bytes against a separately supplied SPKI pin."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if (not isinstance(manifest, bytes) or not 0 < len(manifest) <= _MAX_MANIFEST
            or not isinstance(signature, bytes) or len(signature) != 64
            or not isinstance(public_key, bytes) or not 0 < len(public_key) <= 1024
            or not isinstance(trusted_key_sha256, str) or not _SHA.fullmatch(trusted_key_sha256)
            or not hmac.compare_digest(hashlib.sha256(public_key).hexdigest(), trusted_key_sha256)):
        raise WorkerAttestationError("Worker signing identity is unavailable")
    try:
        key = serialization.load_der_public_key(public_key)
        if (not isinstance(key, Ed25519PublicKey) or key.public_bytes(serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo) != public_key):
            raise ValueError
        key.verify(signature, _DOMAIN + manifest)
        value = json.loads(manifest)
        if (not isinstance(value, dict) or list(value) != ["schema", "product", "purpose", "version", "files"]
                or type(value["schema"]) is not int or value["schema"] != 1 or value["product"] != "OMNI-X"
                or value["purpose"] != "windows-lpac-worker" or value["version"] != __version__
                or json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii") != manifest
                or not isinstance(value["files"], list) or not 1 <= len(value["files"]) <= _MAX_FILES):
            raise ValueError
        files: dict[str, tuple[int, str]] = {}
        folded: set[str] = set()
        total = 0
        for item in value["files"]:
            if not isinstance(item, dict) or list(item) != ["path", "size", "sha256"]:
                raise ValueError
            path, size, digest = item["path"], item["size"], item["sha256"]
            if (not _valid_path(path) or path.casefold() in folded or type(size) is not int
                    or not 0 <= size <= _MAX_FILE or not isinstance(digest, str) or not _SHA.fullmatch(digest)):
                raise ValueError
            total += size
            if total > _MAX_TOTAL:
                raise ValueError
            files[path] = (size, digest)
            folded.add(path.casefold())
        if list(files) != sorted(files) or not _REQUIRED.issubset(files):
            raise ValueError
    except (ValueError, TypeError, UnicodeError, RecursionError, InvalidSignature):
        raise WorkerAttestationError("Worker attestation is invalid") from None
    return MappingProxyType(files)


def _scan_bundle(bundle: Path, inventory: Mapping[str, tuple[int, str]] | None, *,
                 verify_contents: bool = True) -> dict[str, tuple[int, str]]:
    if not verify_contents and inventory is None:
        raise ValueError("A signed inventory is required for staging preflight")
    if not bundle.is_absolute() or bundle.resolve(strict=True) != bundle or not bundle.is_dir():
        raise WorkerAttestationError("Worker bundle is unavailable")
    expected_dirs = ({str(parent) for name in inventory for parent in PurePosixPath(name).parents if str(parent) != "."}
                     if inventory is not None else None)
    files: dict[str, tuple[int, str]] = {}
    folded: set[str] = set()
    found_dirs: set[str] = set()
    pending = [(bundle, "")]
    directories = total = 0
    while pending:
        current, prefix = pending.pop()
        directories += 1
        if directories > 501:
            raise WorkerAttestationError("Worker bundle exceeds its directory limit")
        info = current.lstat()
        if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400 or current.resolve(strict=True) != current):
            raise WorkerAttestationError("Worker bundle contains an unsupported entry")
        with os.scandir(current) as entries:
            for entry in entries:
                name = f"{prefix}/{entry.name}" if prefix else entry.name
                if name.casefold() in folded:
                    raise WorkerAttestationError("Worker bundle contains a duplicate entry")
                folded.add(name.casefold())
                if entry.is_dir(follow_symlinks=False):
                    if (not _valid_path(name + "/x") or expected_dirs is not None and name not in expected_dirs
                            or directories + len(pending) >= 501):
                        raise WorkerAttestationError("Worker bundle contains an unexpected directory")
                    found_dirs.add(name)
                    pending.append((Path(entry.path), name))
                    continue
                if (not _valid_path(name) or len(files) >= _MAX_FILES
                        or inventory is not None and name not in inventory):
                    raise WorkerAttestationError("Worker bundle contains an unexpected file")
                with _open_regular(Path(entry.path)) as stream:
                    size = os.fstat(stream.fileno()).st_size
                    total += size
                    if not 0 <= size <= _MAX_FILE or total > _MAX_TOTAL:
                        raise WorkerAttestationError("Worker bundle exceeds its size limit")
                    if inventory is not None and size != inventory[name][0]:
                        raise WorkerAttestationError("Worker bundle file size differs")
                    if verify_contents:
                        checksum = hashlib.sha256()
                        count = 0
                        while chunk := stream.read(min(1024 * 1024, size - count + 1)):
                            count += len(chunk)
                            if count > size:
                                raise WorkerAttestationError("Worker bundle file changed")
                            checksum.update(chunk)
                        if count != size:
                            raise WorkerAttestationError("Worker bundle file changed")
                        digest = checksum.hexdigest()
                    else:
                        # This is only a structural preflight. The caller MUST
                        # verify the actual copied bytes before launching.
                        digest = inventory[name][1]
                if verify_contents and inventory is not None and not hmac.compare_digest(digest, inventory[name][1]):
                    raise WorkerAttestationError("Worker bundle file hash differs")
                files[name] = (size, digest)
    file_dirs = {str(parent) for name in files for parent in PurePosixPath(name).parents if str(parent) != "."}
    if (not _REQUIRED.issubset(files) or found_dirs != file_dirs
            or inventory is not None and set(files) != set(inventory)):
        raise WorkerAttestationError("Worker bundle is incomplete")
    return dict(sorted(files.items()))


def prepare_worker_manifest(bundle: Path) -> bytes:
    """Produce unsigned canonical bytes for independent, offline release signing."""
    try:
        files = _scan_bundle(bundle, None)
        manifest = json.dumps({"schema": 1, "product": "OMNI-X", "purpose": "windows-lpac-worker",
            "version": __version__, "files": [{"path": name, "size": size, "sha256": digest}
                                              for name, (size, digest) in files.items()]},
            ensure_ascii=True, separators=(",", ":")).encode("ascii")
        if len(manifest) > _MAX_MANIFEST:
            raise WorkerAttestationError("Worker attestation exceeds its size limit")
        return manifest
    except (OSError, ValueError) as exc:
        if isinstance(exc, WorkerAttestationError):
            raise
        raise WorkerAttestationError("Worker bundle could not be inventoried") from None


def verify_worker_bundle(bundle: Path, attestation: Path, trusted_key_sha256: str) -> Mapping[str, tuple[int, str]]:
    """Verify every file against the signed inventory before any worker launch."""
    try:
        inventory = verify_signed_inventory(_read_bounded(attestation / "manifest.json", _MAX_MANIFEST),
            _read_bounded(attestation / "signature.ed25519", 64), _read_bounded(attestation / "public-key.der", 1024),
            trusted_key_sha256)
        _scan_bundle(bundle, inventory)
        return inventory
    except (OSError, ValueError) as exc:
        if isinstance(exc, WorkerAttestationError):
            raise
        raise WorkerAttestationError("Worker bundle could not be verified") from None


def prepare_worker_staging(bundle: Path, attestation: Path, trusted_key_sha256: str) -> Mapping[str, tuple[int, str]]:
    """Authenticate the inventory and preflight its tree before verified copying.

    This does not verify source contents. Every staged file must be checked
    against the returned inventory and the complete staged set checked before
    process creation. This avoids hashing the entire source twice per launch.
    """
    try:
        inventory = verify_signed_inventory(_read_bounded(attestation / "manifest.json", _MAX_MANIFEST),
            _read_bounded(attestation / "signature.ed25519", 64), _read_bounded(attestation / "public-key.der", 1024),
            trusted_key_sha256)
        _scan_bundle(bundle, inventory, verify_contents=False)
        return inventory
    except (OSError, ValueError) as exc:
        if isinstance(exc, WorkerAttestationError):
            raise
        raise WorkerAttestationError("Worker bundle could not be prepared") from None
