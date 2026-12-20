"""Prepare a local Tauri resource overlay for an independently signed worker.

This never signs, builds, publishes or enables execution. The release pin must
already be provisioned in the product source. Verify the installed bundle again
after packaging. Tauri merges this resource map with the existing configuration.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from omnix import worker_bundle_attestation as attestation

_FILES = ("manifest.json", "signature.ed25519", "public-key.der")


def prepare_overlay(bundle: Path, metadata: Path, output: Path) -> None:
    """Write a new overlay only for the product's independently pinned key."""
    pin = attestation.PRODUCT_WORKER_SIGNING_KEY_SHA256
    if not pin:
        raise ValueError("The product signing identity has not been provisioned")
    bundle, metadata, output = bundle.absolute(), metadata.absolute(), output.absolute()
    if (bundle.name != "isolated-worker" or metadata.name != "isolated-worker-attestation"
            or metadata.parent != bundle.parent or output.parent.resolve(strict=True) != output.parent
            or output == bundle or bundle in output.parents or output == metadata or metadata in output.parents):
        raise ValueError("Invalid worker or overlay location")
    attestation.verify_worker_bundle(bundle, metadata, pin)
    resources = {str(metadata / name): f"isolated-worker-attestation/{name}" for name in _FILES}
    encoded = (json.dumps({"bundle": {"resources": resources}}, indent=2) + "\n").encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(output, flags, 0o600), "wb") as stream:
        stream.write(encoded)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    binaries = Path(__file__).resolve().parents[1] / "desktop/src-tauri/binaries"
    try:
        prepare_overlay(binaries / "isolated-worker", binaries / "isolated-worker-attestation", args.output)
    except (OSError, ValueError, RuntimeError):
        print("Signed worker resource configuration could not be prepared.", file=sys.stderr)
        return 1
    print("Local resource overlay created. Verify the installed worker after packaging.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
