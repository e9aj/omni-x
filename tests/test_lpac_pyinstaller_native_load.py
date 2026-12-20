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
    worker = next(call for call in calls if call[0] == "worker")
    assert worker[2:] == (("runtime-load-pyinstaller-core", "python313.dll"),
                          {"stage_bundle": True, "immutable_runtime": True})
    assert calls[-2][1][1:] == probe.ARGUMENTS
    assert "host=loaded" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_native_fixture_uses_fixed_target_and_single_upstream_load():
    source = probe.SOURCE.read_text(encoding="utf-8")
    body = source.split("fn probe_pyinstaller_core()", 1)[1].split("\n}\n", 1)[0]
    assert 'internal.join("python313.dll")' in body
    assert "SetDllDirectoryW(directory.as_ptr())" in body
    assert "LoadLibraryExW(image.as_ptr(), ptr::null_mut(), 0x0008)" in body
    assert body.count("LoadLibraryExW(") == 1
    assert '"runtime-load-pyinstaller-core" if args[2] == "python313.dll"' in source
