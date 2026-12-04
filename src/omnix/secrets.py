from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets as secure_random
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .config import data_dir
from .worker_lock import WorkerLock

CRYPTPROTECT_UI_FORBIDDEN = 0x1
_secret_thread_lock = threading.Lock()


def _secret_path() -> Path:
    return data_dir() / "secrets.json"


def _is_windows() -> bool:
    return os.name == "nt"


@contextmanager
def _secret_store_lock(path: Path):
    with _secret_thread_lock:
        lock = WorkerLock(path)
        try:
            deadline = time.monotonic() + 5
            while not lock.acquire():
                if time.monotonic() >= deadline:
                    raise RuntimeError("Secret store is busy")
                time.sleep(0.05)
            yield
        finally:
            lock.close()


def _write_records(path: Path, data: dict) -> None:
    """Replace a complete encrypted record set without exposing partial JSON."""
    fd, temporary = tempfile.mkstemp(prefix=".omnix-secrets-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        deadline = time.monotonic() + 2
        while True:
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if os.name != "nt" or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _dpapi_protect(value: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    import ctypes
    import ctypes.wintypes as wt

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    source = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    output = Blob()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(Blob(len(value), source)), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(output)):
        return None
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)


def _dpapi_unprotect(value: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    import ctypes
    import ctypes.wintypes as wt

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    source = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    output = Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(Blob(len(value), source)), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(output)):
        return None
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)


def _fallback_key() -> bytes:
    master = os.environ.get("OMNIX_MASTER_KEY")
    if not master:
        raise RuntimeError("OMNIX_MASTER_KEY is required for encrypted secrets outside Windows DPAPI")
    return hashlib.pbkdf2_hmac("sha256", master.encode(), b"omnix-secret-store", 200_000, 32)


def _secret_aad(name: str) -> bytes:
    return b"omnix-secret-store:aesgcm-v1:" + name.encode("utf-8")


def _protect_fallback(name: str, payload: bytes) -> dict[str, str]:
    # Keep the Windows DPAPI path free of the optional-at-startup crypto import.
    # The AES-GCM fallback remains required when this function is actually used.
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secure_random.token_bytes(12)
    encrypted = AESGCM(_fallback_key()).encrypt(nonce, payload, _secret_aad(name))
    return {"kind": "aesgcm-v1", "nonce": base64.b64encode(nonce).decode(), "value": base64.b64encode(encrypted).decode()}


def _legacy_xor_stream(data: bytes, key: bytes, nonce: bytes) -> bytes:
    """Decode the pre-AES-GCM fallback format for in-place migration only."""
    out = bytearray()
    for index in range(0, len(data), 32):
        block = hashlib.sha256(key + nonce + index.to_bytes(8, "big")).digest()
        out.extend(a ^ b for a, b in zip(data[index:index + 32], block))
    return bytes(out)


def set_secret(name: str, value: str) -> None:
    if not name or not value:
        raise ValueError("secret name and value are required")
    payload = value.encode()
    protected = _dpapi_protect(payload)
    record = {"kind": "dpapi", "value": base64.b64encode(protected).decode()} if protected else None
    if record is None:
        if _is_windows():
            raise RuntimeError("Windows DPAPI could not protect the secret")
        record = _protect_fallback(name, payload)
    path = _secret_path()
    with _secret_store_lock(path):
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        data[name] = record
        _write_records(path, data)


def get_secret(name: str) -> str | None:
    path = _secret_path()
    with _secret_store_lock(path):
        if not path.exists():
            return None
        records = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(records, dict):
            raise RuntimeError("Invalid secret store")
        record = records.get(name)
        if not record:
            return None
        if record["kind"] == "dpapi":
            raw = _dpapi_unprotect(base64.b64decode(record["value"], validate=True))
            if raw is None:
                raise RuntimeError("Windows DPAPI could not decrypt the secret")
            return raw.decode()
        if record["kind"] == "aesgcm-v1":
            nonce = base64.b64decode(record["nonce"], validate=True)
            ciphertext = base64.b64decode(record["value"], validate=True)
            try:
                from cryptography.exceptions import InvalidTag
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM

                return AESGCM(_fallback_key()).decrypt(nonce, ciphertext, _secret_aad(name)).decode()
            except (InvalidTag, ValueError, UnicodeDecodeError) as exc:
                raise RuntimeError("Secret integrity check failed") from exc
        if record["kind"] != "fallback":
            raise RuntimeError("Unsupported secret record format")

        # Legacy records used a custom stream cipher and key-prefixed SHA-256
        # tag. Validate and upgrade while the cross-process lock is held so a
        # concurrent writer cannot be overwritten by a stale read migration.
        try:
            nonce = base64.b64decode(record["nonce"], validate=True)
            ciphertext = base64.b64decode(record["value"], validate=True)
            tag = base64.b64decode(record["tag"], validate=True)
            key = _fallback_key()
            expected = hashlib.sha256(key + nonce + ciphertext).digest()
            if not hmac.compare_digest(expected, tag):
                raise RuntimeError("Secret integrity check failed")
            plaintext = _legacy_xor_stream(ciphertext, key, nonce)
            value = plaintext.decode()
            records[name] = _protect_fallback(name, plaintext)
            _write_records(path, records)
            return value
        except (KeyError, TypeError, ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError("Secret integrity check failed") from exc


def has_secret(name: str) -> bool:
    """Check for a stored record without decrypting or validating its value."""
    path = _secret_path()
    with _secret_store_lock(path):
        if not path.exists():
            return False
        records = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(records, dict):
            raise RuntimeError("Invalid secret store")
        return name in records


def delete_secret(name: str) -> bool:
    """Remove a named local credential record without decrypting other records."""
    if not name:
        raise ValueError("secret name is required")
    path = _secret_path()
    with _secret_store_lock(path):
        if not path.exists():
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        if name not in data:
            return False
        del data[name]
        _write_records(path, data)
        return True
