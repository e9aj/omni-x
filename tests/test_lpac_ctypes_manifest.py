from types import SimpleNamespace

import pytest

from scripts import check_lpac_ctypes_manifest as diagnostic
from scripts.cleanup_lpac_cpython_experiment import create_experiment


def owned_bundle(tmp_path):
    identity = "a" * 32
    root = tmp_path / ("omnix-cpython-experiment-" + identity)
    create_experiment(root, tmp_path, identity)
    bundle = root / "manifest-bundle"
    for directory in (root / "bundle" / "_internal", bundle / "_internal"):
        directory.mkdir(parents=True)
        (directory / "_ctypes.pyd").write_bytes(b"synthetic")
    environment = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
                   "OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC": "1", "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1",
                   "RUNNER_TEMP": str(tmp_path)}
    return bundle, environment


def test_controls_require_exact_hosted_owned_copy(tmp_path, monkeypatch):
    bundle, environment = owned_bundle(tmp_path)
    monkeypatch.setattr(diagnostic, "without_manifest_resource", lambda data: data + b"-removed")
    for key in ("GITHUB_ACTIONS", "RUNNER_ENVIRONMENT", "OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC",
                "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", "RUNNER_TEMP"):
        with pytest.raises(ValueError):
            diagnostic.prepare_ctypes_controls(bundle, {**environment, key: ""})
    internal = bundle / "_internal"
    (internal / "_ctypes.pyd").write_bytes(b"changed")
    with pytest.raises(ValueError):
        diagnostic.prepare_ctypes_controls(bundle, environment)
    (internal / "_ctypes.pyd").write_bytes(b"synthetic")
    assert diagnostic.prepare_ctypes_controls(bundle, environment)
    assert (internal / "_ctypes.pyd").read_bytes() == b"synthetic"
    assert (internal / "omnix-lpac-ctypes-control.pyd").read_bytes() == b"synthetic"
    assert (internal / "omnix-lpac-ctypes-no-manifest.pyd").read_bytes() == b"synthetic-removed"
    assert (bundle.parent / "bundle" / "_internal" / "_ctypes.pyd").read_bytes() == b"synthetic"


def test_fixed_host_and_lpac_controls_cleanup_and_redaction(tmp_path, monkeypatch, capsys):
    bundle, environment = owned_bundle(tmp_path)
    monkeypatch.setattr(diagnostic, "without_manifest_resource", lambda data: data + b"-removed")
    calls = []

    def run(arguments, **kwargs):
        calls.append(arguments)
        if arguments[0] == "rustc":
            from pathlib import Path
            Path(arguments[-1]).write_bytes(b"fixture")
        else:
            assert arguments[1:] in (["runtime-load-ctypes-manifest-control", "control"],
                                     ["runtime-load-ctypes-manifest-control", "removed"])
            assert "SystemRoot" in kwargs["env"]
        return SimpleNamespace(returncode=0, stdout=b"private", stderr=b"private")

    class Worker:
        def __init__(self, _fixture, args, **kwargs):
            assert kwargs == {"stage_bundle": True, "immutable_runtime": True}
            self.variant = args[1]
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def wait(self, timeout):
            assert timeout == 15_000
            return 80 if self.variant == "control" else 0

    monkeypatch.setattr(diagnostic.subprocess, "run", run)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    assert diagnostic.check_ctypes_manifest(bundle, environment, "rustc", "C:/Windows")
    output = capsys.readouterr().out
    assert "variant=control host=loaded lpac=access_denied" in output
    assert "variant=removed host=loaded lpac=loaded" in output
    assert "private" not in output and str(tmp_path) not in output
    assert len(calls) == 3 and not list(bundle.glob("omnix-lpac-ctypes-*.exe"))
