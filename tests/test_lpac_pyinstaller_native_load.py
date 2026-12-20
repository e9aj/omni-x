from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import check_lpac_pyinstaller_native_load as probe


@pytest.mark.parametrize("override", [
    {"GITHUB_ACTIONS": "false"}, {"RUNNER_ENVIRONMENT": "self-hosted"},
    {"OMNIX_LPAC_NATIVE_LOAD_DIAGNOSTIC": "0"}, {"OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "0"},
    {"RUNNER_TEMP": ""},
])
def test_requires_explicit_hosted_gate(tmp_path, monkeypatch, override):
    environment = dict(GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="github-hosted", RUNNER_TEMP=str(tmp_path),
                       OMNIX_LPAC_NATIVE_LOAD_DIAGNOSTIC="1", OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC="1")
    environment.update(override)
    monkeypatch.setattr(probe, "os", SimpleNamespace(name="nt", environ=environment))
    with pytest.raises(ValueError, match="hosted diagnostic required"):
        probe.require_hosted()


def test_fixed_native_probe_compares_host_and_immutable_lpac(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(probe, "require_hosted", lambda: tmp_path)
    monkeypatch.setattr(probe, "os", SimpleNamespace(environ={"SystemRoot": str(tmp_path / "windows")}))
    monkeypatch.setattr(probe.shutil, "which", lambda _: "rustc")
    monkeypatch.setattr(probe, "verify_archive", lambda path: calls.append(("verify", path)))
    monkeypatch.setattr(probe, "verify_probe_imports", lambda path: calls.append(("imports", path)))

    def copy(source, destination, *, executable_name):
        assert source == probe.BUNDLE and executable_name == "omnix-isolated-worker.exe"
        destination.mkdir()

    def run(arguments, **_kwargs):
        calls.append(("run", tuple(arguments)))
        if arguments[0] == "rustc":
            Path(arguments[-1]).touch()
        return SimpleNamespace(returncode=0)

    class Worker:
        def __init__(self, executable, arguments, **options):
            calls.append(("worker", executable, arguments, options))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def wait(self, timeout):
            assert timeout == 15_000
            return 80

    monkeypatch.setattr(probe, "copy_bundle", copy)
    monkeypatch.setattr(probe.subprocess, "run", run)
    monkeypatch.setattr(probe, "LpacWorker", Worker)
    probe.run()
    workers = [call for call in calls if call[0] == "worker"]
    assert len(workers) == 2
    assert all(worker[2:] == ((), {"stage_bundle": True, "immutable_runtime": True}) for worker in workers)
    compiles = [call[1] for call in calls if call[0] == "run" and call[1][0] == "rustc"]
    assert len(compiles) == 2
    assert "--cfg" not in compiles[0] and ("--cfg", "actctx_probe") == compiles[1][3:5]
    assert any(call[0] == "imports" for call in calls)
    output = capsys.readouterr().out
    assert "load: host=loaded" in output and "actctx: host=context_created" in output
    assert list(tmp_path.iterdir()) == []


def test_native_fixture_uses_fixed_target_and_single_upstream_load():
    source = probe.SOURCE.read_text(encoding="utf-8")
    body = source.split("unsafe fn probe()", 1)[1].split("\n}\n", 1)[0]
    assert 'b"\\\\python313.dll"' in body
    assert "SetDllDirectoryW(target)" in body
    assert "LoadLibraryExW(target, ptr::null_mut(), 0x0008)" in body
    assert body.count("LoadLibraryExW(") == 1
    assert "#![no_std]" in source and "#![no_main]" in source
    assert '#[link(name = "kernel32")]' in source
    assert "CreateActCtxW(&context)" in body and "ReleaseActCtx(handle)" in body
    assert "flags: 8" in body and "2usize as *const u16" in body
    assert "ActivateActCtx" not in source


@pytest.mark.parametrize("imports,delay,accepted", [
    (["KERNEL32.dll"], [], True), (["kernel32.dll", "ws2_32.dll"], [], False),
    (["kernel32.dll"], ["ws2_32.dll"], False), ([], [], False),
])
def test_import_check_rejects_extra_or_delayed_dependencies(monkeypatch, tmp_path, imports, delay, accepted):
    monkeypatch.setattr(probe, "inspect_python_pe", lambda *_args, **_kwargs: {
        "imports": imports, "delay_imports": delay})
    if accepted:
        probe.verify_probe_imports(tmp_path / "probe.exe")
    else:
        with pytest.raises(ValueError, match="imports are unverified"):
            probe.verify_probe_imports(tmp_path / "probe.exe")
