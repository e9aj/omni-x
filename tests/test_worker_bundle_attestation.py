import hashlib
import json
import os

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omnix import __version__
from omnix import worker_bundle_attestation as att


def signed_fixture(tmp_path):
    bundle = tmp_path / "isolated-worker"
    metadata = tmp_path / "isolated-worker-attestation"
    (bundle / "_internal").mkdir(parents=True)
    metadata.mkdir()
    contents = {"omnix-isolated-worker.exe": b"synthetic executable",
                "_internal/python313.dll": b"synthetic runtime",
                "_internal/base_library.zip": b"synthetic archive"}
    for name, data in contents.items():
        (bundle / name).write_bytes(data)
    private = Ed25519PrivateKey.generate()  # Synthetic, never written to disk.
    public = private.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    files = [{"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
             for name, data in sorted(contents.items())]
    document = {"schema": 1, "product": "OMNI-X", "purpose": "windows-lpac-worker", "version": __version__, "files": files}

    def sign(value):
        raw = json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        signature = private.sign(att._DOMAIN + raw)
        (metadata / "manifest.json").write_bytes(raw)
        (metadata / "signature.ed25519").write_bytes(signature)
        (metadata / "public-key.der").write_bytes(public)
        return raw, signature

    raw, signature = sign(document)
    return bundle, metadata, hashlib.sha256(public).hexdigest(), document, sign, raw, signature, public


def test_exact_bundle_and_copy_identity(tmp_path):
    bundle, metadata, pin, document, _, _, _, _ = signed_fixture(tmp_path)
    inventory = att.verify_worker_bundle(bundle, metadata, pin)
    assert len(inventory) == 3
    with pytest.raises(TypeError):
        inventory["extra"] = (1, "a" * 64)
    for name, (size, digest) in inventory.items():
        att.verify_staged_identity(inventory, name, size, bytes.fromhex(digest))
        with pytest.raises(att.WorkerAttestationError):
            att.verify_staged_identity(inventory, name, size, bytes(32))
    with pytest.raises(att.WorkerAttestationError):
        att.verify_staged_identity(inventory, "_internal/extra.dll", 1, bytes(32))


def test_prepared_manifest_is_canonical_and_verifies_with_independent_signature(tmp_path):
    bundle, metadata, pin, _, _, raw, *_ = signed_fixture(tmp_path)
    assert att.prepare_worker_manifest(bundle) == raw
    assert att.verify_worker_bundle(bundle, metadata, pin)
    (bundle / "_internal" / "empty").mkdir()
    with pytest.raises(att.WorkerAttestationError):
        att.prepare_worker_manifest(bundle)


def test_preparation_never_overwrites_or_writes_into_bundle(tmp_path):
    from scripts.prepare_worker_attestation import write_new_manifest

    bundle, _, _, _, _, raw, *_ = signed_fixture(tmp_path)
    output = tmp_path / "unsigned.json"
    write_new_manifest(bundle, output)
    assert output.read_bytes() == raw
    with pytest.raises(FileExistsError):
        write_new_manifest(bundle, output)
    with pytest.raises(att.WorkerAttestationError):
        write_new_manifest(bundle, bundle / "unsigned.json")
    assert output.read_bytes() == raw
    assert not (bundle / "unsigned.json").exists()


def test_offline_verifier_requires_independent_pin(monkeypatch, capsys, tmp_path):
    import sys
    from scripts.prepare_worker_attestation import main

    bundle, metadata, pin, *_ = signed_fixture(tmp_path)
    monkeypatch.setattr(sys, "argv", ["worker-attestation", "verify", str(bundle), str(metadata),
                                     "--trusted-key-sha256", pin])
    assert main() == 0
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["worker-attestation", "verify", str(bundle), str(metadata),
                                     "--trusted-key-sha256", "0" * 64])
    assert main() == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "Worker attestation operation failed.\n"


@pytest.mark.parametrize("change", ["tamper", "extra", "missing", "directory", "hardlink"])
def test_rejects_changed_bundle(tmp_path, change):
    bundle, metadata, pin, *_ = signed_fixture(tmp_path)
    target = bundle / "_internal" / "python313.dll"
    if change == "tamper":
        target.write_bytes(b"x" * target.stat().st_size)
    elif change == "extra":
        (bundle / "_internal" / "extra.dll").write_bytes(b"extra")
    elif change == "missing":
        target.unlink()
    elif change == "directory":
        (bundle / "_internal" / "extra").mkdir()
    else:
        try:
            os.link(target, tmp_path / "linked")
        except OSError:
            pytest.skip("Hard links unavailable on this filesystem")
    with pytest.raises(att.WorkerAttestationError):
        att.verify_worker_bundle(bundle, metadata, pin)


def test_rejects_untrusted_key_and_modified_signature(tmp_path):
    bundle, metadata, pin, _, _, raw, signature, public = signed_fixture(tmp_path)
    with pytest.raises(att.WorkerAttestationError):
        att.verify_signed_inventory(raw, signature, public, "0" * 64)
    with pytest.raises(att.WorkerAttestationError):
        att.verify_signed_inventory(raw, bytes(64), public, pin)
    (metadata / "manifest.json").write_bytes(raw + b"\n")
    with pytest.raises(att.WorkerAttestationError):
        att.verify_worker_bundle(bundle, metadata, pin)


@pytest.mark.parametrize("path", ["../outside", "_internal/../outside", "_internal/C:stream", "_internal/NUL.dll",
                                  "_internal/CON", "_internal/CON .txt", "_internal/file.", "_internal/file ", "_internal//file",
                                  "_internal\\file", "_internal/\u00e9.dll"])
def test_rejects_signed_unsafe_paths(tmp_path, path):
    _, metadata, pin, document, sign, _, _, public = signed_fixture(tmp_path)
    document["files"][0]["path"] = path
    raw, signature = sign(document)
    with pytest.raises(att.WorkerAttestationError):
        att.verify_signed_inventory(raw, signature, public, pin)


def test_rejects_signed_noncanonical_duplicate_or_wrong_version(tmp_path):
    _, _, pin, document, sign, raw, _, public = signed_fixture(tmp_path)
    private = Ed25519PrivateKey.generate()
    other_public = private.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    other_pin = hashlib.sha256(other_public).hexdigest()
    for invalid in (raw + b"\n", raw.replace(b'"schema":1', b'"schema":1,"schema":1')):
        with pytest.raises(att.WorkerAttestationError):
            att.verify_signed_inventory(invalid, private.sign(att._DOMAIN + invalid), other_public, other_pin)
    document["version"] = "999.0.0"
    _, signature = sign(document)
    invalid = (tmp_path / "isolated-worker-attestation" / "manifest.json").read_bytes()
    with pytest.raises(att.WorkerAttestationError):
        att.verify_signed_inventory(invalid, signature, public, pin)


def test_staging_rejects_changed_bytes_even_after_bundle_verification(monkeypatch, tmp_path):
    import omnix.windows_lpac_worker as worker

    bundle, metadata, pin, *_ = signed_fixture(tmp_path)
    inventory = att.verify_worker_bundle(bundle, metadata, pin)
    stage = tmp_path / "stage"
    stage.mkdir()
    instance = worker.LpacWorker.__new__(worker.LpacWorker)
    instance._stage_root = stage
    instance._staged_files = []
    instance._verified_inventory = inventory
    # Keep this a file-copy test, without invoking Windows APIs or launching a worker.
    monkeypatch.setattr(worker, "_windows_open_pinned_regular_file", lambda path, **_: os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0)))
    monkeypatch.setattr(worker, "_windows_final_path", lambda _: bundle / "omnix-isolated-worker.exe")
    source = bundle / "omnix-isolated-worker.exe"
    source.write_bytes(b"x" * source.stat().st_size)
    with pytest.raises(worker.LpacUnavailable):
        instance._stage_file(source, stage / source.name)


def test_staging_preflight_reads_only_attestation_and_still_rejects_changed_copies(monkeypatch, tmp_path):
    import omnix.windows_lpac_worker as worker

    bundle, metadata, pin, *_ = signed_fixture(tmp_path)
    original_open = att._open_regular
    reads = []

    class TrackedStream:
        def __init__(self, path):
            self.stream = original_open(path)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def fileno(self):
            return self.stream.fileno()

        def read(self, size):
            reads.append(size)
            return self.stream.read(size)

    def tracked_open(path):
        return TrackedStream(path) if path.is_relative_to(bundle) else original_open(path)

    monkeypatch.setattr(att, "_open_regular", tracked_open)
    inventory = att.prepare_worker_staging(bundle, metadata, pin)
    assert reads == []  # Source content is hashed during staging, once.
    stage = tmp_path / "stage"
    stage.mkdir()
    instance = worker.LpacWorker.__new__(worker.LpacWorker)
    instance._stage_root, instance._staged_files, instance._verified_inventory = stage, [], inventory
    monkeypatch.setattr(worker, "_windows_open_pinned_regular_file", lambda path, **_: os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0)))
    source = bundle / "omnix-isolated-worker.exe"
    monkeypatch.setattr(worker, "_windows_final_path", lambda _: source)
    source.write_bytes(b"x" * source.stat().st_size)
    with pytest.raises(worker.LpacUnavailable):
        instance._stage_file(source, stage / source.name)


@pytest.mark.parametrize("change", ["extra", "missing", "directory", "bad-pin"])
def test_staging_preflight_rejects_invalid_structure_or_identity(tmp_path, change):
    bundle, metadata, pin, *_ = signed_fixture(tmp_path)
    if change == "extra":
        (bundle / "_internal" / "extra.dll").write_bytes(b"extra")
    elif change == "missing":
        (bundle / "_internal" / "python313.dll").unlink()
    elif change == "directory":
        (bundle / "_internal" / "extra").mkdir()
    else:
        pin = "0" * 64
    with pytest.raises(att.WorkerAttestationError):
        att.prepare_worker_staging(bundle, metadata, pin)


def test_resource_overlay_requires_product_pin_and_exact_signed_bundle(monkeypatch, tmp_path):
    from scripts.prepare_signed_worker_bundle_config import prepare_overlay
    from scripts.verify_packaged_isolated_worker import verify_installed_signed

    bundle, metadata, pin, *_ = signed_fixture(tmp_path)
    output = tmp_path / "worker-config.json"
    monkeypatch.setattr(att, "PRODUCT_WORKER_SIGNING_KEY_SHA256", None)
    with pytest.raises(ValueError):
        prepare_overlay(bundle, metadata, output)
    with pytest.raises(ValueError):
        verify_installed_signed(bundle)
    assert not output.exists()
    monkeypatch.setattr(att, "PRODUCT_WORKER_SIGNING_KEY_SHA256", pin)
    verify_installed_signed(bundle)
    with pytest.raises(ValueError):
        prepare_overlay(bundle, metadata, bundle / "config.json")
    prepare_overlay(bundle, metadata, output)
    resources = json.loads(output.read_text(encoding="utf-8"))["bundle"]["resources"]
    assert resources == {str(metadata / name): f"isolated-worker-attestation/{name}"
                         for name in ("manifest.json", "signature.ed25519", "public-key.der")}
    with pytest.raises(FileExistsError):
        prepare_overlay(bundle, metadata, output)
    (bundle / "_internal/python313.dll").write_bytes(b"changed runtime")
    with pytest.raises(att.WorkerAttestationError):
        prepare_overlay(bundle, metadata, tmp_path / "other.json")
    with pytest.raises(att.WorkerAttestationError):
        verify_installed_signed(bundle)
    assert not (tmp_path / "other.json").exists()
