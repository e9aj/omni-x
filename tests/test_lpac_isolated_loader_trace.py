import runpy
from pathlib import Path

import pytest

from scripts.lpac_isolated_loader_trace import require_hosted
from scripts.lpac_loader_snaps import _temporary_image_loader_flag, LoaderDiagnosticUnavailable
from tests.test_lpac_loader_snaps import FakeRegistry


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
