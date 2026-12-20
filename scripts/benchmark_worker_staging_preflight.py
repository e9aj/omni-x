"""Compare signed bundle preflight costs on synthetic local files.

Measures the preflight only, with a warmed filesystem cache. It does not
measure Windows process launch, LPAC isolation, or desktop startup.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from omnix import worker_bundle_attestation as att


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mib", type=int, default=32)
    parser.add_argument("--pairs", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.mib <= 128 or not 2 <= args.pairs <= 10:
        parser.error("Use 1–128 MiB and 2–10 paired measurements.")
    with tempfile.TemporaryDirectory(prefix="omnix-preflight-benchmark-") as temporary:
        root = Path(temporary).resolve()
        bundle, metadata = root / "isolated-worker", root / "isolated-worker-attestation"
        (bundle / "_internal").mkdir(parents=True)
        metadata.mkdir()
        (bundle / "omnix-isolated-worker.exe").write_bytes(b"synthetic executable")
        (bundle / "_internal/python313.dll").write_bytes(b"synthetic runtime")
        (bundle / "_internal/base_library.zip").write_bytes(b"synthetic archive")
        block = bytes(range(256)) * 4096
        for index in range(args.mib):
            (bundle / f"_internal/synthetic-{index:03}.bin").write_bytes(block)
        private = Ed25519PrivateKey.generate()
        public = private.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        manifest = att.prepare_worker_manifest(bundle)
        (metadata / "manifest.json").write_bytes(manifest)
        (metadata / "signature.ed25519").write_bytes(private.sign(att._DOMAIN + manifest))
        (metadata / "public-key.der").write_bytes(public)
        pin = hashlib.sha256(public).hexdigest()
        methods = {"full_source_hash": att.verify_worker_bundle, "staging_preflight": att.prepare_worker_staging}
        samples = {name: [] for name in methods}
        for pair in range(args.pairs):
            for name in (list(methods) if pair % 2 == 0 else list(reversed(methods))):
                start = time.perf_counter_ns()
                methods[name](bundle, metadata, pin)
                samples[name].append((time.perf_counter_ns() - start) / 1_000_000)
        print(f"Synthetic local preflight, {args.mib} MiB, {args.pairs} alternating pairs; warm cache")
        for name, values in samples.items():
            print(f"{name}: median_ms={statistics.median(values):.1f} samples_ms={[round(v, 1) for v in values]}")
        print("Staging must still hash and verify every copied file before launch.")


if __name__ == "__main__":
    main()
