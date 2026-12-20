from pathlib import Path

import pytest

from scripts import check_lpac_no_dll_manifest as experiment
from scripts.run_lpac_socket_dependencies import copy_bundle


@pytest.mark.parametrize("change", [
    {"machine": 0x14C}, {"pe32_plus": False}, {"dll": False}, {"exports": []},
    {"embedded_manifest_present": True}, {"external_manifest_present": True},
])
def test_rejects_unverified_images(tmp_path, monkeypatch, change):
    image = tmp_path / "_socket.pyd"
    image.write_bytes(b"synthetic")
    valid = {"machine": 0x8664, "pe32_plus": True, "dll": True, "exports": ["PyInit__socket"],
             "embedded_manifest_present": False, "external_manifest_present": False}
    monkeypatch.setattr(experiment, "inspect_python_pe", lambda *_a, **_kw: valid | change)
    with pytest.raises(ValueError):
        experiment.validate_image(image, "_socket.pyd")


def test_replacement_preserves_original_and_rejects_alias(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment, "validate_image", lambda *_: None)
    original = tmp_path / "original.pyd"
    original.write_bytes(b"original")
    built = tmp_path / "built.pyd"
    built.write_bytes(b"built")
    bundle = tmp_path / "copy"
    (bundle / "_internal").mkdir(parents=True)
    target = bundle / "_internal" / "_socket.pyd"
    target.write_bytes(b"original")
    with pytest.raises(ValueError):
        experiment.replace_copy(bundle, target, built, "_socket.pyd")
    experiment.replace_copy(bundle, original, built, "_socket.pyd")
    assert target.read_bytes() == b"built"
    assert original.read_bytes() == b"original"


def test_copy_accepts_only_fixed_executable_names(tmp_path):
    source = tmp_path / "source"
    (source / "_internal").mkdir(parents=True)
    (source / "omnix-isolated-worker.exe").write_bytes(b"unchanged executable")
    with pytest.raises(ValueError):
        copy_bundle(source, tmp_path / "bad", executable_name="other.exe")
    copy_bundle(source, tmp_path / "copy", executable_name="omnix-isolated-worker.exe")
    assert (tmp_path / "copy" / "omnix-isolated-worker.exe").read_bytes() == b"unchanged executable"
