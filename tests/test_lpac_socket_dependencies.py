from types import SimpleNamespace

import pytest

from scripts import check_lpac_socket_dependencies as dependencies
from scripts import check_lpac_experimental_core as experiment
from scripts import run_lpac_socket_dependencies as runner


def test_dependency_selection_never_returns_unknown_names():
    selected, unknown = dependencies.select_dependencies(
        ["python313.dll", "kernel32.dll", "private.dll"], ["python313.dll", "ws2_32.dll", "api-ms-unknown.dll"])
    assert selected == [("kernel32.dll", "core"), ("python313.dll", "both"), ("ws2_32.dll", "socket")]
    assert unknown == 2
    with pytest.raises(ValueError):
        dependencies.select_dependencies(["PYTHON313.DLL"], [])
    with pytest.raises(ValueError):
        dependencies.select_dependencies(["x"] * 129, [])
    names = sorted(dependencies.DEPENDENCIES)
    selected, skipped = dependencies.select_dependencies(names, ["python313.dll"])
    assert len(selected) == dependencies.MAX_PROBES and skipped == len(names) - len(selected)
    assert ("python313.dll", "both") in selected


def test_disposable_copy_is_exact_and_preserves_source(tmp_path):
    source = tmp_path / "build"
    (source / "_internal" / "nested").mkdir(parents=True)
    (source / "omnix-backend.exe").write_bytes(b"synthetic executable")
    (source / "_internal" / "nested" / "data").write_bytes(b"synthetic data")
    destination = tmp_path / "copy"
    runner.copy_bundle(source, destination)
    assert (destination / "_internal" / "nested" / "data").read_bytes() == b"synthetic data"
    assert (source / "omnix-backend.exe").read_bytes() == b"synthetic executable"
    with pytest.raises(ValueError):
        runner.copy_bundle(source, destination)


def test_runner_requires_hosted_opt_in(monkeypatch, capsys):
    monkeypatch.delenv("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC", raising=False)
    assert runner.main() == 1
    assert "hosted opt-in required" in capsys.readouterr().out


def test_probe_requires_host_control_and_uses_only_fixed_names(tmp_path, monkeypatch):
    monkeypatch.setattr(dependencies, "inspect_python_pe", lambda path, **_kw: {
        "imports": ["python313.dll", "private.dll"] if path.name == "_socket.pyd" else ["kernel32.dll"]})
    calls = []
    def run(args, **_kw):
        calls.append(args)
        return SimpleNamespace(returncode=80 if args[-1] == "kernel32.dll" else 0)
    class Worker:
        def __init__(self, _path, args, **options):
            assert args in (("runtime-load-socket-dependency", "python313.dll"),
                            ("runtime-load-staged-vcruntime", "vcruntime140.dll"))
            self.args = args
            assert options == {"stage_bundle": True, "immutable_runtime": True}
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def wait(self, _ms): return 81 if self.args[-1] == "python313.dll" else 0
    monkeypatch.setattr(dependencies.subprocess, "run", run)
    monkeypatch.setattr(dependencies, "LpacWorker", Worker)
    lines = dependencies.probe(tmp_path, "rustc", "C:/Windows")
    assert lines == ["LPAC dependency: name=kernel32.dll origin=core host=access_denied lpac=not_run",
                     "LPAC dependency: name=python313.dll origin=socket host=loaded lpac=module_missing",
                     "LPAC staged vcruntime: host=loaded lpac=loaded",
                     "LPAC dependency unprobed count=1"]
    assert "private.dll" not in str(calls) + str(lines)


@pytest.mark.parametrize("host_code", [89, 91, 97, 98, 80])
def test_staged_runtime_requires_exact_host_control(tmp_path, monkeypatch, host_code):
    monkeypatch.setattr(dependencies, "inspect_python_pe", lambda *_a, **_k: {"imports": ["kernel32.dll"]})
    def run(args, **_kw):
        if args[0] == "rustc": return SimpleNamespace(returncode=0)
        return SimpleNamespace(returncode=host_code if args[-2] == "runtime-load-staged-vcruntime" else 80)
    class NoWorker:
        def __init__(self, *_a, **_k): raise AssertionError("unexpected LPAC launch")
    monkeypatch.setattr(dependencies.subprocess, "run", run)
    monkeypatch.setattr(dependencies, "LpacWorker", NoWorker)
    assert f"LPAC staged vcruntime: host={dependencies.STAGED_CODES[host_code]} lpac=not_run" in dependencies.probe(tmp_path, "rustc", "C:/Windows")


def test_staged_runtime_rejects_unknown_exit(tmp_path, monkeypatch):
    monkeypatch.setattr(dependencies, "inspect_python_pe", lambda *_a, **_k: {"imports": ["kernel32.dll"]})
    monkeypatch.setattr(dependencies.subprocess, "run", lambda args, **_k:
                        SimpleNamespace(returncode=0 if args[0] == "rustc" else
                                        123 if args[-2] == "runtime-load-staged-vcruntime" else 80))
    monkeypatch.setattr(dependencies, "LpacWorker", object)
    with pytest.raises(ValueError, match="staged runtime host control"):
        dependencies.probe(tmp_path, "rustc", "C:/Windows")


@pytest.mark.parametrize("output,expected", [
    (b"LPAC dependency: name=python313.dll origin=socket host=loaded lpac=module_missing\nLPAC staged vcruntime: host=loaded lpac=loaded\nLPAC dependency unprobed count=0\n", True),
    (b"LPAC dependency: name=python313.dll origin=socket host=loaded lpac=loaded\nLPAC dependency unprobed count=0\n", False),
    (b"LPAC dependency: name=python313.dll origin=socket host=loaded lpac=loaded\nLPAC staged vcruntime: host=module_missing lpac=loaded\nLPAC dependency unprobed count=0\n", False),
    (b"LPAC dependency: name=python313.dll origin=socket host=loaded lpac=loaded\n" + b"LPAC staged vcruntime: host=loaded lpac=loaded\n" * 2 + b"LPAC dependency unprobed count=0\n", False),
    (b"LPAC dependency: name=private.dll origin=socket host=loaded lpac=loaded\nLPAC dependency unprobed count=0\n", False),
    (b"LPAC dependency: name=python313.dll origin=socket host=loaded lpac=not_run\nLPAC dependency unprobed count=0\n", False),
    (b"LPAC dependency: name=python313.dll origin=socket host=loaded lpac=loaded\n" * 2 + b"LPAC dependency unprobed count=0\n", False),
])
def test_dependency_summary_rejects_untrusted_output(tmp_path, monkeypatch, capsys, output, expected):
    monkeypatch.setattr(experiment.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=output))
    assert experiment.check_socket_dependencies(tmp_path, {}) is expected
    assert "private.dll" not in capsys.readouterr().out
