"""Hosted-only synthetic Credential Manager token-visibility check.

The parent owns one random, session-only generic marker and deletes only that
exact marker after verifying its contents. An isolated child impersonates the
verified suspended worker token before resumption. This measures the host
thread's impersonated CredRead view, not an in-process AppContainer vault.
"""
from __future__ import annotations

import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

MARKER = b"OMNI-X synthetic session boundary control"
NOT_FOUND = 1168
ACCESS_DENIED = 5


def hosted_bundle(bundle: Path) -> Path:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1"
            or (os.environ.get("OMNIX_LPAC_NO_DLL_MANIFEST") == "1") == (
                os.environ.get("OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT") == "1")):
        raise RuntimeError("hosted credential diagnostic required")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if (bundle.resolve(strict=True) != bundle or not bundle.is_relative_to(root)
            or bundle.name != "isolated-worker" or not (bundle / "omnix-isolated-worker.exe").is_file()):
        raise ValueError("invalid hosted candidate")
    return bundle


def marker_target(nonce: str) -> str:
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("invalid synthetic marker identity")
    return "OMNI-X-hosted-boundary-" + nonce


def marker_bytes(nonce: str) -> bytes:
    marker_target(nonce)
    return MARKER + b":" + nonce.encode("ascii")


class CredentialStore:
    """Only exact random targets are permitted. Never enumerate credentials."""

    def __init__(self):
        class Credential(c.Structure):
            _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
                        ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
                        ("CredentialBlobSize", w.DWORD), ("CredentialBlob", c.POINTER(c.c_ubyte)),
                        ("Persist", w.DWORD), ("AttributeCount", w.DWORD), ("Attributes", c.c_void_p),
                        ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR)]

        self.credential = Credential
        self.adv = c.WinDLL("advapi32", use_last_error=True, winmode=0x00000800)
        self.kernel = c.WinDLL("kernel32", use_last_error=True, winmode=0x00000800)
        for name, args, result in (
            ("CredReadW", [w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(c.POINTER(Credential))], w.BOOL),
            ("CredWriteW", [c.POINTER(Credential), w.DWORD], w.BOOL),
            ("CredDeleteW", [w.LPCWSTR, w.DWORD, w.DWORD], w.BOOL),
            ("CredFree", [c.c_void_p], None),
            ("OpenProcessToken", [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)], w.BOOL),
            ("OpenThreadToken", [w.HANDLE, w.DWORD, w.BOOL, c.POINTER(w.HANDLE)], w.BOOL),
            ("DuplicateToken", [w.HANDLE, c.c_int, c.POINTER(w.HANDLE)], w.BOOL),
            ("ImpersonateLoggedOnUser", [w.HANDLE], w.BOOL),
            ("RevertToSelf", [], w.BOOL),
        ):
            function = getattr(self.adv, name)
            function.argtypes, function.restype = args, result
        for name in ("GetCurrentThread", "CloseHandle"):
            function = getattr(self.kernel, name)
            function.argtypes = [] if name == "GetCurrentThread" else [w.HANDLE]
            function.restype = w.HANDLE if name == "GetCurrentThread" else w.BOOL

    def read(self, nonce: str, *, verify_marker: bool = False) -> str:
        ptr = c.POINTER(self.credential)()
        if not self.adv.CredReadW(marker_target(nonce), 1, 0, c.byref(ptr)):
            code = c.get_last_error()
            return "not_found" if code == NOT_FOUND else "denied" if code == ACCESS_DENIED else "unavailable"
        try:
            if not verify_marker:
                return "visible"
            value = ptr.contents
            expected = marker_bytes(nonce)
            return ("owned" if value.Type == 1 and value.TargetName == marker_target(nonce) and value.Persist == 1
                    and value.CredentialBlobSize == len(expected) and bool(value.CredentialBlob)
                    and c.string_at(value.CredentialBlob, len(expected)) == expected else "different")
        finally:
            self.adv.CredFree(ptr)

    def create(self, nonce: str) -> None:
        # CredWrite can replace an existing entry. Refuse any collision before
        # writing, and use a fresh random target for each hosted invocation.
        if self.read(nonce) != "not_found":
            raise RuntimeError("synthetic marker target unavailable")
        marker = marker_bytes(nonce)
        blob = (c.c_ubyte * len(marker)).from_buffer_copy(marker)
        value = self.credential(Type=1, TargetName=marker_target(nonce), Persist=1,
                                CredentialBlobSize=len(marker), CredentialBlob=blob)
        if not self.adv.CredWriteW(c.byref(value), 0):
            raise RuntimeError("synthetic marker creation unavailable")

    def remove(self, nonce: str) -> None:
        # Never delete a missing or changed entry.
        if self.read(nonce, verify_marker=True) != "owned":
            raise RuntimeError("synthetic marker ownership unavailable")
        if not self.adv.CredDeleteW(marker_target(nonce), 1, 0) or self.read(nonce) != "not_found":
            raise RuntimeError("synthetic marker cleanup failed")

    def worker_visibility(self, process_handle: int, nonce: str) -> str:
        existing, token, duplicate = w.HANDLE(), w.HANDLE(), w.HANDLE()
        if self.adv.OpenThreadToken(self.kernel.GetCurrentThread(), 8, True, c.byref(existing)):
            self.kernel.CloseHandle(existing)
            raise RuntimeError("host thread identity unavailable")
        if c.get_last_error() != 1008:  # ERROR_NO_TOKEN
            raise RuntimeError("host thread identity unavailable")
        try:
            if (not self.adv.OpenProcessToken(process_handle, 0x000A, c.byref(token))
                    or not self.adv.DuplicateToken(token, 2, c.byref(duplicate))
                    or not self.adv.ImpersonateLoggedOnUser(duplicate)):
                raise RuntimeError("worker impersonation unavailable")
            try:
                return self.read(nonce)
            finally:
                # Only the disposable child performs impersonation. Its parent
                # retains the marker and cleans it up even if this child exits.
                if not self.adv.RevertToSelf():
                    os._exit(1)
        finally:
            for handle in (duplicate, token):
                if handle:
                    self.kernel.CloseHandle(handle)


def child_check(bundle: Path, nonce: str) -> bool:
    hosted_bundle(bundle)
    marker_target(nonce)
    from omnix.process_identity import current_windows_creation_time
    if __package__:
        from .check_packaged_lpac_protocol_boundaries import _run_case
        from .run_lpac_minimal_worker_probe import _broker_request, response_category
    else:
        from check_packaged_lpac_protocol_boundaries import _run_case
        from run_lpac_minimal_worker_probe import _broker_request, response_category

    store = CredentialStore()
    if store.read(nonce, verify_marker=True) != "owned":
        return False
    source = 'password = "synthetic-placeholder"\n'
    guardian = json.dumps({"version": 1, "kind": "python_secret_candidates", "source": source}).encode() + b"\n"
    created = current_windows_creation_time()
    cases = (
        ("--guardian-secret-worker", guardian, False, 0,
         {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(), "line_count": 1, "lines": [1]}),
        ("--provider-broker-worker", lambda handle: _broker_request(handle, created, True), True, 1,
         {"type": "error", "error": "Provider broker handshake failed"}),
    )
    for argument, request, watch, expected_code, expected in cases:
        observed = []

        def inspect_suspended(_pid, handle):
            observed.append(store.worker_visibility(handle, nonce))
            if observed != ["not_found"] and observed != ["denied"]:
                raise RuntimeError("synthetic marker boundary unverified")

        code, output, error = _run_case(bundle / "omnix-isolated-worker.exe", argument, request,
                                        parent_watch=watch, immutable_runtime=True,
                                        diagnostic_attach=inspect_suspended)
        if (len(observed) != 1 or observed[0] not in ("not_found", "denied") or code != expected_code
                or len(error) > 4096 or response_category(output, expected) != "expected"
                or store.read(nonce, verify_marker=True) != "owned"):
            return False
    return True


def check_credential_manager_candidate(bundle: Path) -> bool:
    hosted_bundle(bundle)
    nonce = uuid.uuid4().hex
    store = CredentialStore()
    store.create(nonce)
    try:
        if store.read(nonce, verify_marker=True) != "owned":
            raise RuntimeError("synthetic host control unavailable")
        env = dict(os.environ, OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC="1", OMNIX_LPAC_LOADER_DIAGNOSTIC="1")
        child = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", nonce,
                                "--bundle", str(bundle)], env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120, check=False)
        return child.returncode == 0 and store.read(nonce, verify_marker=True) == "owned"
    finally:
        store.remove(nonce)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", required=True)
    parser.add_argument("--bundle", required=True, type=Path)
    args = parser.parse_args()
    try:
        raise SystemExit(0 if child_check(args.bundle, args.child) else 1)
    except Exception:
        raise SystemExit(1) from None
