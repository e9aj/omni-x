"""Local synthetic tests for the hosted-only _ctypes dependency observer."""
from types import SimpleNamespace

import pytest

from scripts import check_lpac_ctypes_dependencies as probe


def test_selection_is_fixed_bounded_and_counts_unknowns():
    names = ["private.dll", "libffi-8.dll", "python313.dll", "kernel32.dll"]
    selected, omitted = probe.select_ctypes_dependencies(names)
    assert selected == ["libffi-8.dll", "python313.dll", "kernel32.dll"]
    assert omitted == 1 and "private.dll" not in selected
    with pytest.raises(ValueError):
        probe.select_ctypes_dependencies(["KERNEL32.DLL"])
    with pytest.raises(ValueError):
        probe.select_ctypes_dependencies(["kernel32.dll"] * 129)


def test_observer_requires_all_hosted_gates(tmp_path):
    with pytest.raises(ValueError, match="hosted disposable"):
        probe.check_ctypes_dependencies(tmp_path / "manifest-bundle", {}, "rustc", "C:/Windows")


def test_observer_uses_fixed_host_controls_and_no_unknown_names(tmp_path, monkeypatch):
    identity = "a" * 32
    root = tmp_path / ("omnix-cpython-experiment-" + identity)
    bundle = root / "manifest-bundle"
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    (root / ".omnix-owned-experiment").write_text(identity, encoding="ascii")
    (internal / "_ctypes.pyd").write_bytes(b"synthetic")
    monkeypatch.setattr(probe, "LpacWorker", object)
    monkeypatch.setattr(probe, "inspect_python_pe", lambda *_a, **_k:
                        {"imports": ["libffi-8.dll", "kernel32.dll", "private.dll"]})
    calls = []
    def run(args, **_kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0 if args[0] == "rustc" else 80)
    monkeypatch.setattr(probe.subprocess, "run", run)
    env = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_TEMP": str(tmp_path),
           "OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC": "1", "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1"}
    lines = probe.check_ctypes_dependencies(bundle, env, "rustc", "C:/Windows")
    assert lines == ["LPAC ctypes dependency: name=libffi-8.dll host=access_denied lpac=not_run",
                     "LPAC ctypes dependency: name=kernel32.dll host=access_denied lpac=not_run",
                     "LPAC ctypes dependency unprobed count=1"]
    assert tuple(calls[1][-2:]) == ("runtime-load-staged-dependency", "libffi-8.dll")
    assert "private.dll" not in str(calls) + str(lines)


def test_observer_rejects_unknown_host_exit(tmp_path, monkeypatch):
    identity = "b" * 32
    root = tmp_path / ("omnix-cpython-experiment-" + identity)
    bundle = root / "manifest-bundle"
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    (root / ".omnix-owned-experiment").write_text(identity, encoding="ascii")
    (internal / "_ctypes.pyd").write_bytes(b"synthetic")
    monkeypatch.setattr(probe, "LpacWorker", object)
    monkeypatch.setattr(probe, "inspect_python_pe", lambda *_a, **_k: {"imports": ["libffi-8.dll"]})
    monkeypatch.setattr(probe.subprocess, "run", lambda args, **_k:
                        SimpleNamespace(returncode=0 if args[0] == "rustc" else 999))
    env = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_TEMP": str(tmp_path),
           "OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC": "1", "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1"}
    with pytest.raises(ValueError, match="host dependency control"):
        probe.check_ctypes_dependencies(bundle, env, "rustc", "C:/Windows")
