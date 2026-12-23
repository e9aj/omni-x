"""Hosted-only synthetic attestation test for the production LPAC launcher.

The ephemeral key is never exported. Only the test process admits the candidate
for fixed broker and Guardian requests; product routing and release pins stay off.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

if __package__:
    from .check_lpac_actual_worker_credentials import _synthetic_dpapi_denial
    from .check_packaged_lpac_protocol_boundaries import _run_case
    from .run_lpac_minimal_worker_probe import _broker_request, response_category
else:
    from check_lpac_actual_worker_credentials import _synthetic_dpapi_denial
    from check_packaged_lpac_protocol_boundaries import _run_case
    from run_lpac_minimal_worker_probe import _broker_request, response_category


def _write_synthetic_attestation(bundle: Path) -> str:
    """Create a test-only inventory with a fresh in-memory signing key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from omnix import worker_bundle_attestation

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.DER,
                                                serialization.PublicFormat.SubjectPublicKeyInfo)
    manifest = worker_bundle_attestation.prepare_worker_manifest(bundle)
    signature = private.sign(b"OMNI-X-WINDOWS-WORKER-BUNDLE-V1\0" + manifest)
    pin = hashlib.sha256(public).hexdigest()
    attestation = bundle.parent / "isolated-worker-attestation"
    attestation.mkdir(exist_ok=False)
    for name, value in (("manifest.json", manifest), ("signature.ed25519", signature), ("public-key.der", public)):
        with (attestation / name).open("xb") as stream:
            stream.write(value)

    return pin


def _signed_cases(created: int):
    """Fixed protocol cases for the signed product launcher, never a provider route."""
    source = 'password = "synthetic-placeholder"\n'
    guardian = {"version": 1, "kind": "python_secret_candidates", "source": source}
    encode = lambda value: json.dumps(value, separators=(",", ":")).encode("ascii") + b"\n"
    return (
        ("broker-valid", "--provider-broker-worker", lambda h: _broker_request(h, created, False), True, 0,
         {"type": "provider_request", "request_id": "a" * 43}),
        ("broker-forged-parent", "--provider-broker-worker", lambda h: _broker_request(h, created, True), True, 1,
         {"type": "error", "error": "Provider broker handshake failed"}),
        ("guardian-valid", "--guardian-secret-worker", encode(guardian), False, 0,
         {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(), "line_count": 1, "lines": [1]}),
        ("guardian-extra-authority", "--guardian-secret-worker", encode(guardian | {"path": "synthetic"}), False, 1,
         {"error": "Guardian isolated review failed"}),
    )


def check_signed_candidate(bundle: Path) -> bool:
    """Exercise real signed staging and token checks with synthetic inputs only."""
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1"
            or (os.environ.get("OMNIX_LPAC_NO_DLL_MANIFEST") == "1") == (
                os.environ.get("OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT") == "1")):
        raise RuntimeError("hosted source experiment required")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if (bundle.resolve(strict=True) != bundle or not bundle.is_relative_to(root)
            or bundle.name != "isolated-worker"):
        raise ValueError("invalid hosted candidate")
    from omnix import windows_lpac_worker, worker_bundle_attestation
    from omnix.process_identity import current_windows_creation_time

    pin = _write_synthetic_attestation(bundle)

    created = current_windows_creation_time()
    results = []
    # No product route or persistent pin is changed. This checks the real
    # product_runtime launcher, signed staging and suspended-token policies.
    with patch.object(windows_lpac_worker, "PRODUCT_LPAC_RUNTIME_VERIFIED", True), patch.object(
            worker_bundle_attestation, "PRODUCT_WORKER_SIGNING_KEY_SHA256", pin):
        for kind, argument, payload, watch, expected_code, wanted in _signed_cases(created):
            credential_result = []

            def check_credentials(handle):
                nonlocal reason
                reason = "credential_boundary"
                result = _synthetic_dpapi_denial(handle) is True
                credential_result.append(result)
                if result:
                    reason = "launcher_unavailable"
                return result

            reason = "launcher_unavailable"
            try:
                code, output, error = _run_case(bundle / "omnix-isolated-worker.exe", argument, payload,
                                                parent_watch=watch, product_runtime=True,
                                                token_check=check_credentials)
                if credential_result != [True]:
                    reason = "credential_boundary"
                elif code != expected_code or len(error) > 4096:
                    reason = "exit_or_stream"
                else:
                    reason = "response" if response_category(output, wanted) != "expected" else "passed"
                passed = reason == "passed"
            except windows_lpac_worker.ImmutableRuntimeError as error:
                passed = False
                reason = ("preflight_" + error.category
                          if error.category in windows_lpac_worker.ImmutableRuntimeError.CATEGORIES
                          else "launcher_unavailable")
            except (TimeoutError, subprocess.TimeoutExpired):
                passed, reason = False, "timeout"
            except (OSError, ValueError, RuntimeError):
                passed = False
            results.append(passed)
            print(f"Hosted signed product launcher: kind={kind} result={'passed' if passed else 'failed'} reason={reason}; "
                  "synthetic key and DPAPI token impersonation only")
    return all(results)
