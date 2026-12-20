"""Synthetic checks for the hosted-only fixed-image differential."""
from pathlib import Path

import pytest

from scripts import check_lpac_socket_manifest as images
from scripts import run_lpac_socket_dependencies as runner
from scripts.cleanup_lpac_cpython_experiment import create_experiment


def fixture(tmp_path, monkeypatch):
    identity = "b" * 32
    root = tmp_path / ("omnix-cpython-experiment-" + identity)
    create_experiment(root, tmp_path, identity)
    original = root / "bundle" / "_internal"
    copy = root / "manifest-bundle" / "_internal"
    original.mkdir(parents=True)
    copy.mkdir(parents=True)
    for name in ("python313.dll", "_socket.pyd", "vcruntime140.dll", "vcruntime140_1.dll", "unrelated.dll"):
        data = name.encode()
        (original / name).write_bytes(data)
        (copy / name).write_bytes(data + b"-removed" if name in {"python313.dll", "_socket.pyd"} else data)
    monkeypatch.setattr(images, "without_manifest_resource", lambda data: data + b"-removed")
    monkeypatch.setattr(images, "inspect_python_pe", lambda path: {"embedded_manifest_present": path.name == "vcruntime140.dll"})
    env = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
           "OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC": "1", "RUNNER_TEMP": str(tmp_path)}
    return root / "manifest-bundle", original, copy, env


def test_only_fixed_owned_images_are_changed(tmp_path, monkeypatch):
    bundle, original, copy, env = fixture(tmp_path, monkeypatch)
    assert images.prepare_dependency_comparison(bundle, env) == ("vcruntime140.dll",)
    for name in ("vcruntime140.dll", "vcruntime140_1.dll", "unrelated.dll"):
        assert (original / name).read_bytes() == name.encode()
    assert (copy / "vcruntime140.dll").read_bytes() == b"vcruntime140.dll-removed"
    assert (copy / "vcruntime140_1.dll").read_bytes() == b"vcruntime140_1.dll"
    assert (copy / "unrelated.dll").read_bytes() == b"unrelated.dll"


@pytest.mark.parametrize("invalid", ["environment", "marker", "core", "dependency", "linked"])
def test_invalid_inputs_leave_dependencies_unchanged(tmp_path, monkeypatch, invalid):
    bundle, _, copy, env = fixture(tmp_path, monkeypatch)
    if invalid == "environment":
        env = {}
    elif invalid == "marker":
        (bundle.parent / ".omnix-owned-experiment").write_bytes(b"invalid")
    elif invalid == "core":
        (copy / "python313.dll").write_bytes(b"unexpected")
    elif invalid == "dependency":
        (copy / "vcruntime140_1.dll").write_bytes(b"unexpected")
    else:
        import os
        (copy / "vcruntime140_1.dll").unlink()
        os.link(copy / "unrelated.dll", copy / "vcruntime140_1.dll")
    with pytest.raises(ValueError):
        images.prepare_dependency_comparison(bundle, env)
    assert (copy / "vcruntime140.dll").read_bytes() == b"vcruntime140.dll"


def test_second_variant_requires_changes_before_worker_checks(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "prepare_dependency_comparison", lambda *_: ())
    monkeypatch.setattr(runner, "check_host_and_protected_workers", lambda *_: pytest.fail("unexpected worker"))
    assert not runner.check_core_dependency_workers(tmp_path, {})
    assert "unavailable" in capsys.readouterr().out
    monkeypatch.setattr(runner, "prepare_dependency_comparison", lambda *_: ("vcruntime140.dll",))
    monkeypatch.setattr(runner, "check_host_and_protected_workers", lambda _bundle, _env, label: label == "core-dependencies")
    assert runner.check_core_dependency_workers(tmp_path, {})
