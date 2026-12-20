"""The opt-in manifest comparison must not alter original product images."""
from pathlib import Path

import pytest

from scripts import check_lpac_manifest_id3 as experiment
from scripts import prepare_lpac_cpython_source as prepare
from scripts import run_lpac_socket_dependencies as workers
from tests.test_lpac_cpython_experiment import RESOURCE


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_id3_changes_only_the_exact_resource_id(newline):
    original = RESOURCE.replace(b"\n", newline)
    updated = prepare.use_dll_manifest_resource_id_3(original)
    assert updated == original.replace(b'2 RT_MANIFEST "python.manifest"', b'3 RT_MANIFEST "python.manifest"')


@pytest.mark.parametrize("original", [
    RESOURCE.replace(b"2 RT_MANIFEST", b"1 RT_MANIFEST"),
    RESOURCE.replace(b"python.manifest", b"other.manifest"),
    RESOURCE + b'2 RT_MANIFEST "python.manifest"\n',
    RESOURCE.replace(b"VS_VERSION_INFO VERSIONINFO", b"missing version"),
])
def test_id3_rejects_unexpected_source(original):
    with pytest.raises(ValueError):
        prepare.use_dll_manifest_resource_id_3(original)


def test_id3_requires_exact_manifest_and_abi(monkeypatch, tmp_path):
    valid = {"machine": 0x8664, "pe32_plus": True, "dll": True,
             "exports": ["PyInit__socket"], "external_manifest_present": False,
             "manifest_resources": [(3, "expected")]}
    monkeypatch.setattr(experiment, "inspect_python_pe", lambda *_a, **_kw: valid)
    experiment.validate_image(tmp_path / "image", "expected", {"PyInit__socket"})
    for change in ({"machine": 0x14c}, {"dll": False}, {"pe32_plus": False},
                   {"exports": []}, {"external_manifest_present": True},
                   {"manifest_resources": []}, {"manifest_resources": [(2, "expected")]},
                   {"manifest_resources": [(3, "altered")]},
                   {"manifest_resources": [(3, "expected"), (2, "expected")]}):
        monkeypatch.setattr(experiment, "inspect_python_pe", lambda *_a, **_kw: valid | change)
        with pytest.raises(ValueError):
            experiment.validate_image(tmp_path / "image", "expected", {"PyInit__socket"})


def test_extension_copy_preserves_original_and_rejects_alias(tmp_path: Path):
    original = tmp_path / "product" / "_socket.pyd"
    target = tmp_path / "copy" / "_internal" / "_socket.pyd"
    built = tmp_path / "built.pyd"
    original.parent.mkdir()
    target.parent.mkdir(parents=True)
    original.write_bytes(b"original")
    target.write_bytes(b"original")
    built.write_bytes(b"source build")
    with pytest.raises(ValueError):
        experiment.install_extension(target.parent.parent, target, built)
    experiment.install_extension(target.parent.parent, original, built)
    assert original.read_bytes() == b"original"
    assert target.read_bytes() == b"source build"


def test_failed_protected_check_still_collects_matrix_without_passing(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    import hashlib
    source = 'password = "synthetic-placeholder"\n'
    replies = [
        SimpleNamespace(returncode=1, stdout=json.dumps({"type": "error", "error": "Provider worker parent is unavailable"}).encode(), stderr=b""),
        SimpleNamespace(returncode=0, stdout=json.dumps({"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                                                         "line_count": 1, "lines": [1]}).encode(), stderr=b""),
    ]
    monkeypatch.setattr(workers.subprocess, "run", lambda *_a, **_kw: replies.pop(0))
    monkeypatch.setattr(workers, "check_protected_workers", lambda *_: "failed")
    calls = []
    monkeypatch.setattr(workers, "check_worker_matrix", lambda *_: calls.append(True) or True)
    # The default still stops on protected failure.
    assert not workers.check_host_and_protected_workers(tmp_path, {"SystemRoot": "C:/Windows"}, "manifest-id3")
    assert not calls
    replies.extend([
        SimpleNamespace(returncode=1, stdout=b'{"type":"error","error":"Provider worker parent is unavailable"}', stderr=b""),
        SimpleNamespace(returncode=0, stdout=json.dumps({"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                                                         "line_count": 1, "lines": [1]}).encode(), stderr=b""),
    ])
    assert not workers.check_host_and_protected_workers(tmp_path, {"SystemRoot": "C:/Windows"}, "manifest-id3",
                                                        collect_matrix_on_failure=True)
    assert calls == [True]
