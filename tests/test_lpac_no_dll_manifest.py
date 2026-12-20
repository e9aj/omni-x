from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from scripts import check_lpac_no_dll_manifest as experiment
from scripts import lpac_narrow_boundary_entry as narrow
from scripts.run_lpac_socket_dependencies import copy_bundle


def test_setup_diagnostics_are_bounded_and_do_not_disclose_paths(capsys):
    def fail():
        raise OSError("private synthetic path")

    with pytest.raises(OSError):
        experiment.run_stage("copy_isolated", fail)
    output = capsys.readouterr().out
    assert "stage=copy_isolated result=failed category=os_error code=0" in output
    assert "private" not in output
    with pytest.raises(ValueError, match="unknown"):
        experiment.run_stage("arbitrary", lambda: pytest.fail("Unapproved stage executed"))
    assert experiment.run_stage("host_control", lambda: 42) == 42


@pytest.mark.parametrize(("message", "category"), [
    ("build exceeds bounds", "bounds"),
    ("redirected or unsupported experiment entry", "redirected"),
    ("build changed during copy", "identity"),
    ("private synthetic path", "invalid"),
])
def test_setup_diagnostic_classifies_only_known_validation_errors(capsys, message, category):
    def fail():
        raise ValueError(message)

    with pytest.raises(ValueError):
        experiment.run_stage("copy_backend", fail)
    output = capsys.readouterr().out
    assert f"category={category} code=0" in output
    assert "private" not in output


@pytest.mark.parametrize("argument", ["--provider-boundary-probe", "--guardian-boundary-probe"])
def test_narrow_probe_runs_only_fixed_probe_without_worker_authority(monkeypatch, argument):
    from omnix import lpac_provider_worker, guardian_isolated_worker

    def forbidden():
        pytest.fail("The actual worker protocol must not be invoked by the probe")

    monkeypatch.setattr(lpac_provider_worker, "broker_worker_main", forbidden)
    monkeypatch.setattr(guardian_isolated_worker, "worker_main", forbidden)
    monkeypatch.setitem(sys.modules, "lpac_worker_boundary_probe", SimpleNamespace(probe_main=lambda: 7))
    assert narrow.main([argument]) == 7
    assert narrow.main([argument, "extra"]) == 2
    assert narrow.main(["--provider-worker"]) == 2


def test_hosted_probe_build_uses_narrow_entry_and_checks_archive():
    root = Path(__file__).resolve().parents[1]
    build = (root / "scripts/run_lpac_cpython_experiment.ps1").read_text(encoding="utf-8")
    assert "scripts/lpac_narrow_boundary_entry.py" in build
    source = (root / "scripts/lpac_narrow_boundary_entry.py").read_text(encoding="utf-8")
    assert "omnix.lpac_provider_worker" in source and "omnix.guardian_isolated_worker" in source
    assert "omnix.provider_worker" not in source and "omnix.desktop_server" not in source


@pytest.mark.parametrize("change", [
    {"machine": 0x14C}, {"pe32_plus": False}, {"dll": False}, {"exports": []},
    {"embedded_manifest_present": True}, {"external_manifest_present": True},
])
def test_rejects_unverified_images(tmp_path, monkeypatch, change):
    image = tmp_path / "_socket.pyd"
    image.write_bytes(b"synthetic")
    valid = {"machine": 0x8664, "pe32_plus": True, "dll": True, "exports": ["PyInit__socket"],
             "embedded_manifest_present": False, "external_manifest_present": False}
    monkeypatch.setattr(experiment, "inspect_python_pe", lambda *_a, **_kw: valid | change)
    with pytest.raises(ValueError):
        experiment.validate_image(image, "_socket.pyd")


def test_replacement_preserves_original_and_rejects_alias(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment, "validate_image", lambda *_: None)
    original = tmp_path / "original.pyd"
    original.write_bytes(b"original")
    built = tmp_path / "built.pyd"
    built.write_bytes(b"built")
    bundle = tmp_path / "copy"
    (bundle / "_internal").mkdir(parents=True)
    target = bundle / "_internal" / "_socket.pyd"
    target.write_bytes(b"original")
    with pytest.raises(ValueError):
        experiment.replace_copy(bundle, target, built, "_socket.pyd")
    experiment.replace_copy(bundle, original, built, "_socket.pyd")
    assert target.read_bytes() == b"built"
    assert original.read_bytes() == b"original"


def test_copy_accepts_only_fixed_executable_names(tmp_path):
    source = tmp_path / "source"
    (source / "_internal").mkdir(parents=True)
    (source / "omnix-isolated-worker.exe").write_bytes(b"unchanged executable")
    with pytest.raises(ValueError):
        copy_bundle(source, tmp_path / "bad", executable_name="other.exe")
    copy_bundle(source, tmp_path / "copy", executable_name="omnix-isolated-worker.exe")
    assert (tmp_path / "copy" / "omnix-isolated-worker.exe").read_bytes() == b"unchanged executable"
