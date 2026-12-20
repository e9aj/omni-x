from types import SimpleNamespace

import pytest

from scripts import check_lpac_socket_manifest as diagnostic
from scripts.cleanup_lpac_cpython_experiment import create_experiment


def owned_bundle(tmp_path):
    identity = "a" * 32
    root = tmp_path / ("omnix-cpython-experiment-" + identity)
    create_experiment(root, tmp_path, identity)
    bundle = root / "manifest-bundle"
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    (internal / "python313.dll").write_bytes(b"core")
    (internal / "_socket.pyd").write_bytes(b"socket")
    environment = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
                   "OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC": "1", "RUNNER_TEMP": str(tmp_path)}
    return bundle, internal, environment


def test_preparation_requires_owned_hosted_copy(tmp_path, monkeypatch):
    bundle, internal, environment = owned_bundle(tmp_path)
    monkeypatch.setattr(diagnostic, "inspect_python_pe", lambda _path: {"embedded_manifest_present": True})
    monkeypatch.setattr(diagnostic, "without_manifest_resource", lambda data: data + b"-stripped")
    with pytest.raises(ValueError):
        diagnostic.prepare_disposable_images(bundle, {})
    with pytest.raises(ValueError):
        diagnostic.prepare_disposable_images(bundle.parent / "bundle", environment)
    marker = bundle.parent / ".omnix-owned-experiment"
    marker.write_bytes(b"invalid")
    with pytest.raises(ValueError):
        diagnostic.prepare_disposable_images(bundle, environment)
    assert (internal / "python313.dll").read_bytes() == b"core"
    marker.write_bytes(b"a" * 32)
    assert diagnostic.prepare_disposable_images(bundle, environment)
    assert (internal / "python313.dll").read_bytes() == b"core-stripped"
    assert (internal / "_socket.pyd").read_bytes() == b"socket"
    assert (internal / "omnix-lpac-socket-control.pyd").read_bytes() == b"socket"
    assert (internal / "omnix-lpac-socket-no-manifest.pyd").read_bytes() == b"socket-stripped"


def test_host_and_lpac_controls_are_bounded_and_gate_restored(tmp_path, monkeypatch, capsys):
    bundle, _, environment = owned_bundle(tmp_path)
    environment["SYSTEMROOT"] = "C:/Windows"
    monkeypatch.setattr(diagnostic, "prepare_disposable_images", lambda *_: True)
    monkeypatch.setattr(diagnostic.shutil, "which", lambda _: "rustc")
    calls = []
    def run(arguments, **_kwargs):
        calls.append(arguments)
        return SimpleNamespace(returncode=0)
    class Worker:
        def __init__(self, _fixture, args, **kwargs):
            assert args[0] == "runtime-load-socket-manifest-control"
            assert kwargs == {"stage_bundle": True, "immutable_runtime": True}
            assert diagnostic.os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] == "1"
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def wait(self, timeout):
            assert timeout == 15_000
            return 80
    monkeypatch.setattr(diagnostic.subprocess, "run", run)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    monkeypatch.delenv("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", raising=False)
    assert diagnostic.check_socket_manifest(bundle, environment)
    output = capsys.readouterr().out
    assert "variant=control host=loaded lpac=access_denied" in output
    assert "variant=removed host=loaded lpac=access_denied" in output
    assert str(tmp_path) not in output and len(calls) == 3
    assert "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC" not in diagnostic.os.environ
