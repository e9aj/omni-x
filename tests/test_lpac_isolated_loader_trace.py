import runpy
from pathlib import Path

import pytest

from scripts.lpac_isolated_loader_trace import require_hosted
from scripts.lpac_loader_snaps import _temporary_image_loader_flag, LoaderDiagnosticUnavailable

class FakeRegistry:
    HKEY_LOCAL_MACHINE = object()
    KEY_READ, KEY_WRITE, KEY_WOW64_64KEY = 1, 2, 4
    REG_SZ, REG_DWORD = 1, 4

    def __init__(self, values):
        self.values = dict(values)
        self.paths = []

    def OpenKey(self, _root, path, *_args):
        self.paths.append(path)
        return self

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError
        return self.values[name]

    def SetValueEx(self, _key, name, _reserved, kind, value):
        self.values[name] = (value, kind)

    def CloseKey(self, _key):
        pass


def test_fixed_image_selection_rejects_arbitrary_names_before_registry_access():
    with pytest.raises(ValueError, match="unsupported diagnostic image"):
        with _temporary_image_loader_flag(object(), "other.exe"):
            pytest.fail("unexpected image")


def test_narrow_image_restores_original_flag_on_failure():
    registry = FakeRegistry({"GlobalFlag": ("0x00000100", FakeRegistry.REG_SZ)})
    with pytest.raises(RuntimeError):
        with _temporary_image_loader_flag(registry, "omnix-isolated-worker.exe"):
            assert registry.values["GlobalFlag"] == ("0x00000102", FakeRegistry.REG_SZ)
            raise RuntimeError("synthetic")
    assert registry.values == {"GlobalFlag": ("0x00000100", FakeRegistry.REG_SZ)}
    assert registry.paths == [
        r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\omnix-isolated-worker.exe"
    ]


@pytest.mark.parametrize("runner", ["self-hosted", ""])
def test_trace_requires_disposable_hosted_runner(monkeypatch, runner):
    monkeypatch.setattr("scripts.lpac_isolated_loader_trace.os.name", "nt")
    for key in ("OMNIX_LPAC_LOADER_DIAGNOSTIC", "OMNIX_LPAC_DIAGNOSTIC_APPROVED",
                "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"):
        monkeypatch.setenv(key, "1")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RUNNER_ENVIRONMENT", runner)
    monkeypatch.setenv("RUNNER_TEMP", "synthetic")
    with pytest.raises(LoaderDiagnosticUnavailable, match="selection:invalid_state"):
        require_hosted()


def test_entrypoint_refuses_local_execution_without_raw_details(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    script = Path(__file__).resolve().parents[1] / "scripts" / "lpac_isolated_loader_trace.py"
    monkeypatch.syspath_prepend(str(script.parent))
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(script), run_name="__main__")
    assert stopped.value.code == 1
    assert capsys.readouterr().out == (
        "Isolated worker loader unavailable (selection:invalid_state); no raw trace was emitted.\n"
    )


@pytest.mark.parametrize("missing_kind", [None, "guardian", "--provider-broker-worker"])
def test_worker_loader_evidence_is_attributed_separately(tmp_path, monkeypatch, capsys, missing_kind):
    from contextlib import nullcontext
    from types import SimpleNamespace
    import sys
    from scripts import lpac_isolated_loader_trace as trace

    (tmp_path / "omnix-isolated-worker.exe").touch()
    (tmp_path / "_internal").mkdir()

    class Capture:
        def __init__(self):
            self.kind = None

        def attach(self, pid, handle):
            self.kind = pid

        def finish(self):
            return {"worker_count": int(self.kind is not None), "capture_complete": True,
                    "statuses": [{"failure_status_candidate": self.kind}]}

    def run_case(executable, argument, request, **options):
        if argument != missing_kind:
            options["diagnostic_attach"](argument, 1)
        return 0, b"expected", b"private diagnostic text"

    modules = {
        "check_packaged_lpac_protocol_boundaries": SimpleNamespace(
            _run_case=run_case, protocol_cases=lambda *_: [(None, "guardian", b"request", 0, {})]),
        "run_lpac_minimal_worker_probe": SimpleNamespace(
            _broker_request=lambda *_: b"request", _host_broker=lambda *_: None,
            response_category=lambda *_: "expected"),
        "verify_packaged_isolated_worker": SimpleNamespace(verify_archive=lambda *_: None),
        "check_packaged_worker_boundaries": SimpleNamespace(_host_environment=lambda: {}),
        "omnix.process_identity": SimpleNamespace(current_windows_creation_time=lambda: 1),
        "omnix.windows_lpac_diagnostics": SimpleNamespace(classify_lpac_boot=lambda *_: {
            key: "unavailable" for key in ("stage", "stderr_category", "loadlibrary_cause",
                "fatal_site", "fatal_import_reason", "fatal_wsa_status")}),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(trace, "require_hosted", lambda: None)
    monkeypatch.setattr(trace, "LoaderCapture", Capture)
    monkeypatch.setattr(trace, "temporary_image_loader_snaps", lambda *_: nullcontext())
    monkeypatch.setattr(trace, "verify_capture_control", lambda: {"passed": True})
    monkeypatch.setattr(trace.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout=b"expected", stderr=b""))
    if missing_kind:
        with pytest.raises(LoaderDiagnosticUnavailable, match="evidence:missing_loader_status"):
            trace.run(tmp_path)
    else:
        trace.run(tmp_path)
    output = capsys.readouterr().out
    assert "kind=guardian " in output and "kind=broker " in output
    if missing_kind is None:
        assert '"failure_status_candidate": "guardian"' in output
        assert '"failure_status_candidate": "--provider-broker-worker"' in output
    assert "private diagnostic text" not in output

def test_hosted_trace_excludes_protocol_suite_without_skipping_its_gate():
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    names = [
        "Start bounded LPAC loader file and registry trace",
        "Validate actual packaged worker LPAC boot with synthetic input",
        "Validate packaged Guardian LPAC worker with synthetic source",
        "Stop bounded LPAC loader File I/O trace",
        "Decode worker file requests with Microsoft TraceEvent",
        "Validate actual packaged LPAC worker protocol boundaries",
    ]
    offsets = [workflow.index(f"      - name: {name}\n") for name in names]
    assert offsets == sorted(offsets)
    protocol = workflow[offsets[-1] + len(f"      - name: {names[-1]}"):].split("      - name:", 1)[0]
    assert "if: always()" in protocol
    assert "run: python scripts/check_packaged_lpac_protocol_boundaries.py" in protocol
