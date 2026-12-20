"""Prepare or verify an offline Windows worker inventory. Never handles private keys.

Prepare writes a new canonical manifest outside the bundle. An independent release
signer must sign b"OMNI-X-WINDOWS-WORKER-BUNDLE-V1\\0" + manifest bytes with Ed25519.
The detached signature is 64 raw bytes and the public key is DER SubjectPublicKeyInfo.
Verification requires a SHA-256 SPKI pin obtained independently of the bundle.
This utility never installs, executes or enables a worker.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

from omnix.worker_bundle_attestation import WorkerAttestationError, prepare_worker_manifest, verify_worker_bundle


def write_new_manifest(bundle: Path, output: Path) -> None:
    """Write only a new file outside the inventoried bundle."""
    bundle = bundle.absolute()
    output = output.absolute()
    if (bundle.resolve(strict=True) != bundle or output.parent.resolve(strict=True) != output.parent
            or output == bundle or bundle in output.parents):
        raise WorkerAttestationError("Manifest destination is unavailable")
    manifest = prepare_worker_manifest(bundle)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(output, flags, 0o600), "wb") as stream:
        stream.write(manifest)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="Create a new unsigned canonical manifest")
    prepare.add_argument("bundle", type=Path)
    prepare.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify", help="Verify a signed bundle against an independently trusted public-key pin")
    verify.add_argument("bundle", type=Path)
    verify.add_argument("attestation", type=Path)
    verify.add_argument("--trusted-key-sha256", required=True)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            write_new_manifest(args.bundle, args.output)
            print("Unsigned worker manifest created. Independent release signing is required.")
        else:
            verify_worker_bundle(args.bundle.absolute(), args.attestation.absolute(), args.trusted_key_sha256)
            print("Worker bundle matches the independently pinned signature.")
    except (OSError, ValueError, RuntimeError):
        print("Worker attestation operation failed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
