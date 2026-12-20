"""The optional hosted experiment never changes a product runtime in place."""
from pathlib import Path

import pytest

from scripts.check_lpac_experimental_core import diagnostic_category, host_load_control, make_experimental_copy
from scripts.prepare_lpac_cpython_source import without_core_manifest_resource


def test_socket_abi_requires_x64_entrypoint_and_no_manifest(monkeypatch, tmp_path):
    from scripts import check_lpac_experimental_core as experiment, check_lpac_python_pe as pe
    valid = {"machine": 0x8664, "pe32_plus": True, "dll": True, "exports": ["PyInit__socket"],
             "embedded_manifest_present": False, "external_manifest_present": False}
    monkeypatch.setattr(pe, "inspect_python_pe", lambda *_args, **_kwargs: valid)
    experiment.validate_socket_abi(tmp_path / "original", tmp_path / "built")
    for change in ({"machine": 0x14c}, {"dll": False}, {"exports": []},
                   {"embedded_manifest_present": True}, {"external_manifest_present": True}):
        def inspect(path, **_kwargs):
            return valid if path.name == "original" else valid | change
        monkeypatch.setattr(pe, "inspect_python_pe", inspect)
        with pytest.raises(ValueError):
            experiment.validate_socket_abi(tmp_path / "original", tmp_path / "built")


def test_socket_replacement_preserves_original_and_rejects_alias(monkeypatch, tmp_path):
    from scripts import check_lpac_experimental_core as experiment
    original = tmp_path / "original.pyd"
    original.write_bytes(b"original")
    target = tmp_path / "copy" / "_internal" / "_socket.pyd"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"original")
    source = tmp_path / "built.pyd"
    source.write_bytes(b"built")
    monkeypatch.setattr(experiment, "validate_socket_abi", lambda *_: None)
    with pytest.raises(ValueError):
        experiment.install_experimental_socket(target.parent.parent, target, source)
    experiment.install_experimental_socket(target.parent.parent, original, source)
    assert target.read_bytes() == b"built" and original.read_bytes() == b"original"


def test_static_core_abi_requires_x64_dll_exports_and_no_manifest(monkeypatch, tmp_path):
    from scripts import check_lpac_experimental_core as experiment
    from scripts import check_lpac_python_pe as pe
    exports = ["Py_Initialize", "Py_GetVersion", "Py_FinalizeEx", "PyImport_ImportModule",
               "PyObject_CallObject", "PyErr_Occurred", "PyLong_FromLong"]
    original = {"machine": 0x8664, "pe32_plus": True, "dll": True, "exports": exports,
                "imports": ["kernel32.dll"], "embedded_manifest_present": True,
                "external_manifest_present": False, "certificate_table_present": True}
    built = original | {"embedded_manifest_present": False, "certificate_table_present": False}
    monkeypatch.setattr(pe, "inspect_python_pe", lambda path, **_kwargs: original if path.name == "original" else built)
    report = experiment.validate_core_abi(tmp_path / "original", tmp_path / "built")
    assert report["missing_exports"] == 0 and report["experimental_certificate_table"] is False
    for change in ({"machine": 0x14C}, {"dll": False}, {"exports": exports[:-1]},
                   {"embedded_manifest_present": True}, {"external_manifest_present": True}):
        broken = built | change
        monkeypatch.setattr(pe, "inspect_python_pe", lambda path, **_kwargs: original if path.name == "original" else broken)
        with pytest.raises(ValueError):
            experiment.validate_core_abi(tmp_path / "original", tmp_path / "built")


RESOURCE = b'''// Resource script for Python core DLL.
// Include the manifest file that indicates we support all current versions of Windows.
2 RT_MANIFEST "python.manifest"

VS_VERSION_INFO VERSIONINFO
  FILETYPE VFT_DLL
'''


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_only_exact_core_manifest_resource_is_removed(newline):
    original = RESOURCE.replace(b"\n", newline)
    updated = without_core_manifest_resource(original)
    assert updated == original.replace(b'2 RT_MANIFEST "python.manifest"' + newline, b"")
    assert b"VS_VERSION_INFO VERSIONINFO" in updated


@pytest.mark.parametrize("original", [
    RESOURCE.replace(b"2 RT_MANIFEST", b"1 RT_MANIFEST"),
    RESOURCE.replace(b"python.manifest", b"other.manifest"),
    RESOURCE.replace(b"2 RT_MANIFEST", b"2 RT_MANIFEST") + b'2 RT_MANIFEST "python.manifest"\n',
    RESOURCE.replace(b"VS_VERSION_INFO VERSIONINFO", b"missing version"),
])
def test_unexpected_resource_script_is_rejected(original):
    with pytest.raises(ValueError):
        without_core_manifest_resource(original)


def test_copy_is_new_and_original_is_untouched(tmp_path: Path):
    bundle = tmp_path / "product"
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    (bundle / "omnix-backend.exe").write_bytes(b"synthetic executable")
    original = internal / "python313.dll"
    original.write_bytes(b"signed original fixture")
    (internal / "other.bin").write_bytes(b"unchanged")
    core = tmp_path / "experimental.dll"
    core.write_bytes(b"experimental fixture")
    destination = tmp_path / "copy"
    before, experimental = make_experimental_copy(bundle, core, destination)
    assert before != experimental
    assert original.read_bytes() == b"signed original fixture"
    assert (destination / "_internal/python313.dll").read_bytes() == core.read_bytes()
    assert (destination / "_internal/other.bin").read_bytes() == b"unchanged"
    with pytest.raises(ValueError):
        make_experimental_copy(bundle, core, destination)
    with pytest.raises(ValueError):
        make_experimental_copy(bundle, core, bundle / "copy")
    with pytest.raises(ValueError, match="must differ"):
        make_experimental_copy(bundle, original, tmp_path / "unchanged-copy")
    assert not (tmp_path / "unchanged-copy").exists()


def test_diagnostics_never_return_raw_output():
    from scripts.check_lpac_experimental_core import diagnostic_bootstrap_details, diagnostic_bundle_cause
    assert diagnostic_category(b'private path "stderr_category": "dependency_load"') == "dependency_load"
    assert diagnostic_category(b'"stderr_category": "private data"') == "unavailable"
    assert diagnostic_bundle_cause(b'private path "stderr_category": "bundle_or_archive", "bundle_cause": "archive_open"') == "archive_open"
    assert diagnostic_bundle_cause(b'"stderr_category": "dependency_load", "bundle_cause": "archive_open"') == "unavailable"
    assert diagnostic_bundle_cause(b'"stderr_category": "bundle_or_archive", "bundle_cause": "private data"') == "unavailable"
    details = diagnostic_bootstrap_details(
        b'private path "bootstrap_module": "pyimod03_ctypes", "bootstrap_error": "importerror", '
        b'"bootstrap_winerror": "126", "bootstrap_extension": "_ctypes"')
    assert details == {"bootstrap_module": "pyimod03_ctypes", "bootstrap_error": "importerror",
                       "bootstrap_winerror": "126", "bootstrap_extension": "_ctypes",
                       "bootstrap_site": "unavailable", "bootstrap_missing": "unavailable",
                       "bootstrap_extension_cause": "unavailable",
                       "bootstrap_operation": "unavailable", "bootstrap_capture": "unavailable",
                       "bootstrap_reason": "unavailable", "bootstrap_target": "unavailable",
                       "bootstrap_importer_line": "unavailable", "bootstrap_probe_marker": "unavailable"}
    assert set(diagnostic_bootstrap_details(b'"bootstrap_module": "private"').values()) == {"unavailable"}


def test_host_control_fails_closed_and_hides_output(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts import check_lpac_experimental_core as experiment
    calls = []
    def run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        return SimpleNamespace(returncode=1, stderr=b"private fixture")
    monkeypatch.setattr(experiment.subprocess, "run", run)
    with pytest.raises(ValueError, match="host positive control failed"):
        host_load_control(tmp_path / "python313.dll")
    assert calls[0][0][1:3] == ["-I", "-c"]
    assert calls[0][1]["timeout"] == 20 and calls[0][1]["capture_output"]


def test_hosted_build_uses_the_single_verified_interpreter():
    script = (Path(__file__).resolve().parents[1] / "scripts/run_lpac_cpython_experiment.ps1").read_text(encoding="utf-8")
    assert "$python = & python -c 'import sys; print(sys.executable)'" in script
    assert "$python -isnot [string]" in script
    assert "Test-Path -LiteralPath $python -PathType Leaf" in script
    assert "(Get-Command python -CommandType Application).Source" not in script


def test_protected_experiment_uses_real_checks_and_redacts_output(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts import check_lpac_experimental_core as experiment
    calls = []
    def run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        return SimpleNamespace(returncode=1, stdout=b"private output", stderr=b"private error")
    monkeypatch.setattr(experiment.subprocess, "run", run)
    assert experiment.check_protected_workers(tmp_path, {"EXISTING": "value"}) == "failed"
    arguments, options = calls[0]
    assert arguments[-1] == "scripts/check_packaged_lpac_immutable.py"
    assert options["env"]["OMNIX_LPAC_ONEDIR"] == str(tmp_path)
    assert options["env"]["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] == "1"
    assert options["capture_output"] and options["timeout"] == 180
    assert experiment.diagnostic_load_cause(b'"loadlibrary_cause": "access_denied"') == "access_denied"
    assert experiment.diagnostic_load_cause(b'"loadlibrary_cause": "private path"') == "unavailable"


def test_protected_experiment_timeout_is_inconclusive(tmp_path, monkeypatch):
    from scripts import check_lpac_experimental_core as experiment
    def timeout(*args, **kwargs):
        raise experiment.subprocess.TimeoutExpired("synthetic", 180)
    monkeypatch.setattr(experiment.subprocess, "run", timeout)
    assert experiment.check_protected_workers(tmp_path, {}) == "timeout"


@pytest.mark.parametrize(("marker", "returncode", "expected"), [
    (b"LPAC socket extension load: host=loaded host_code=0 lpac=access_denied lpac_code=80", 0, True),
    (b"LPAC socket extension load: host=loaded host_code=0 lpac=access_denied lpac_code=0", 0, False),
    (b"LPAC socket extension load: host=loaded host_code=0 lpac=loaded lpac_code=0", 1, False),
    (b"private diagnostic text", 0, False),
])
def test_socket_observation_requires_a_fixed_consistent_marker(tmp_path, monkeypatch, capsys, marker, returncode, expected):
    from types import SimpleNamespace
    from scripts import check_lpac_experimental_core as experiment
    def run(_arguments, **options):
        assert options["env"]["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] == "1"
        return SimpleNamespace(returncode=returncode, stdout=marker +
            b"\nLPAC socket after core load: host=loaded host_code=0 lpac=core_access_denied lpac_code=180\nprivate output")
    monkeypatch.setattr(experiment.subprocess, "run", run)
    assert experiment.check_socket_extension(tmp_path, {}) is expected
    assert "private" not in capsys.readouterr().out


@pytest.mark.parametrize("extra", [b"", b"LPAC socket after core load: host=loaded host_code=0 lpac=core_access_denied lpac_code=81\n",
    b"LPAC socket after core load: host=loaded host_code=0 lpac=core_access_denied lpac_code=180\n" * 2])
def test_preload_observation_rejects_missing_inconsistent_or_duplicate_markers(tmp_path, monkeypatch, extra):
    from types import SimpleNamespace
    from scripts import check_lpac_experimental_core as experiment
    output = b"LPAC socket extension load: host=loaded host_code=0 lpac=loaded lpac_code=0\n" + extra
    monkeypatch.setattr(experiment.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=output))
    assert not experiment.check_socket_extension(tmp_path, {})


def test_protected_summary_accepts_only_fixed_worker_categories():
    from scripts.check_lpac_experimental_core import protected_worker_summary
    output = (b"private path and data\n"
              b"Immutable LPAC actual worker: kind=provider result=failed category=worker_boot\n"
              b"Immutable LPAC actual worker: kind=guardian result=passed\n"
              b"Immutable LPAC actual worker: kind=private result=failed category=secret\n")
    assert protected_worker_summary(output) == [("provider", "failed", "worker_boot"), ("guardian", "passed", "none")]


def test_protected_boot_summary_redacts_and_rejects_untrusted_labels():
    import json
    from scripts.check_lpac_experimental_core import protected_boot_summary
    from omnix.windows_lpac_diagnostics import classify_lpac_boot
    details = classify_lpac_boot(b'ImportError: DLL load failed while importing _socket: Access is denied.', b"", 1, "exit")
    prefix = b"Immutable provider boot categories: "
    valid = prefix + json.dumps(details | {"private": "secret path"}).encode() + b"\n"
    rows = protected_boot_summary(b"private output\n" + valid)
    assert len(rows) == 1 and rows[0][0] == "provider"
    assert rows[0][1]["bootstrap_extension_cause"] == "access_denied"
    assert "secret" not in str(rows)
    assert protected_boot_summary(valid + valid) == []
    assert protected_boot_summary(prefix + b'{"stage":"private path"}') == []


@pytest.mark.parametrize("complete", [False, True])
def test_protected_experiment_requires_all_exact_successes(tmp_path, monkeypatch, complete):
    from types import SimpleNamespace
    from scripts import check_lpac_experimental_core as experiment
    names = ["native-access", "provider", "guardian", "protocol"]
    output = "\n".join(f"Immutable LPAC actual worker: kind={name} result=passed"
                       for name in names[:4 if complete else 3]).encode()
    monkeypatch.setattr(experiment.subprocess, "run", lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout=output))
    assert experiment.check_protected_workers(tmp_path, {}) == ("passed" if complete else "failed")
