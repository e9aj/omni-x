from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import check_lpac_extension_load as diagnostic


def test_marker_only_contains_fixed_categories_and_codes():
    assert diagnostic.marker(0, 80) == (
        "LPAC socket extension load: host=loaded host_code=0 lpac=access_denied lpac_code=80")
    assert diagnostic.marker(-1073741819, 123456) == (
        "LPAC socket extension load: host=unavailable host_code=none lpac=unavailable lpac_code=none")
    assert diagnostic.marker(None, None).endswith("lpac=not_run lpac_code=none")


def test_bundle_requires_hosted_gates_and_nonredirected_temporary_location(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostic, "os", SimpleNamespace(name="nt"))
    bundle = tmp_path / "experiment"
    (bundle / "_internal").mkdir(parents=True)
    (bundle / "_internal" / "_socket.pyd").write_bytes(b"synthetic")
    (bundle / "_internal" / "python313.dll").write_bytes(b"synthetic")
    (bundle / "omnix-backend.exe").write_bytes(b"synthetic")
    env = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
           "OMNIX_LPAC_CPYTHON_EXPERIMENT": "1", "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1",
           "RUNNER_TEMP": str(tmp_path), "OMNIX_LPAC_ONEDIR": str(bundle)}
    assert diagnostic.disposable_bundle(env) == bundle
    for key in ("GITHUB_ACTIONS", "RUNNER_ENVIRONMENT", "OMNIX_LPAC_CPYTHON_EXPERIMENT",
                "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"):
        with pytest.raises(ValueError):
            diagnostic.disposable_bundle({**env, key: "disabled"})
    with pytest.raises(ValueError):
        diagnostic.disposable_bundle({**env, "OMNIX_LPAC_ONEDIR": str(tmp_path)})


@pytest.mark.parametrize(("host_code", "worker_code", "cleanup_error", "completed"), [
    (0, 80, False, True), (0, 0, False, True), (80, 0, False, False),
    (0, -123, False, False), (0, 0, True, False),
])
def test_probe_requires_host_control_and_uses_fixed_protected_worker(tmp_path, monkeypatch, host_code, worker_code, cleanup_error, completed):
    calls = []

    def run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        if arguments[0] == "rustc":
            Path(arguments[-1]).write_bytes(b"synthetic executable")
            return SimpleNamespace(returncode=0, stdout=b"private", stderr=b"private")
        assert arguments[1:] == ["runtime-load-socket-extension", "_socket.pyd"]
        assert kwargs["env"]["LOCALAPPDATA"] == str(tmp_path)
        return SimpleNamespace(returncode=host_code, stdout=b"private", stderr=b"private")

    class Worker:
        def __init__(self, executable, arguments, **kwargs):
            assert executable.parent == tmp_path
            assert arguments == ("runtime-load-socket-extension", "_socket.pyd")
            assert kwargs == {"stage_bundle": True, "immutable_runtime": True}
            calls.append(("worker", {}))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            if cleanup_error:
                raise RuntimeError("private cleanup failure")
            return False

        def wait(self, timeout):
            assert timeout == 15_000
            return worker_code

    monkeypatch.setattr(diagnostic.subprocess, "run", run)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    output, result = diagnostic.probe_socket_extension(tmp_path, "rustc", "C:/Windows")
    assert result is completed
    assert "private" not in output and str(tmp_path) not in output
    assert len(calls) == (3 if host_code == 0 else 2)
    assert not list(tmp_path.glob("omnix-lpac-socket-*"))


def test_preloaded_core_failures_are_distinct_from_extension_failures(tmp_path, monkeypatch):
    assert diagnostic.marker(0, 180, preload_core=True).endswith("lpac=core_access_denied lpac_code=180")
    assert diagnostic.marker(0, 81, preload_core=True).endswith("lpac=module_missing lpac_code=81")
    assert diagnostic.marker(0, 98765, preload_core=True).endswith("lpac=unavailable lpac_code=none")
    calls = []
    def run(arguments, **_kwargs):
        calls.append(arguments)
        return SimpleNamespace(returncode=0)
    class Worker:
        def __init__(self, _executable, arguments, **options):
            assert arguments == ("runtime-load-socket-after-core", "_socket.pyd")
            assert options == {"stage_bundle": True, "immutable_runtime": True}
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def wait(self, _timeout): return 180
    monkeypatch.setattr(diagnostic.subprocess, "run", run)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    output, completed = diagnostic.probe_socket_extension(tmp_path, "rustc", "C:/Windows", preload_core=True)
    assert completed and "core_access_denied" in output
    assert calls[1][1:] == ["runtime-load-socket-after-core", "_socket.pyd"]


def test_ctypes_probe_uses_only_fixed_extension_after_core(tmp_path, monkeypatch):
    calls = []
    def run(arguments, **_kwargs):
        calls.append(arguments)
        return SimpleNamespace(returncode=0)
    class Worker:
        def __init__(self, _executable, arguments, **options):
            assert arguments == ("runtime-load-ctypes-after-core", "_ctypes.pyd")
            assert options == {"stage_bundle": True, "immutable_runtime": True}
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def wait(self, _timeout): return 80
    monkeypatch.setattr(diagnostic.subprocess, "run", run)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    output, completed = diagnostic.probe_socket_extension(tmp_path, "rustc", "C:/Windows", preload_core=True, ctypes=True)
    assert completed and output == "LPAC ctypes after core load: host=loaded host_code=0 lpac=access_denied lpac_code=80"
    assert calls[1][1:] == ["runtime-load-ctypes-after-core", "_ctypes.pyd"]
    assert diagnostic.probe_socket_extension(tmp_path, "rustc", "C:/Windows", ctypes=True)[1] is False
