"""Synthetic tests for the hosted-only importer instrumentation."""
import hashlib
import marshal
from pathlib import Path
from types import SimpleNamespace

import pytest

from omnix.windows_lpac_diagnostics import classify_lpac_boot
from scripts import prepare_lpac_importer_probe as probe
from scripts import run_lpac_importer_probe as runner


SOURCE = '''import sys
import os
import io
import _frozen_importlib
import _thread
import pyimod01_archive
class PyiFrozenFinder:
    def find_spec(self):
        raise ImportError("private detail")
class PyiFrozenLoader:
    def exec_module(self):
        return self.get_code()
    def get_code(self):
        raise ImportError("private detail")
class PyiFrozenResourceReader:
    pass
class PyiFrozenEntryPointLoader:
    def get_code(self):
        raise ImportError("private detail")
def install():
    raise ImportError("private detail")
'''


def test_instrumentation_marks_fixed_operations_without_private_text(monkeypatch, capsys):
    import sys
    monkeypatch.setitem(sys.modules, "pyimod01_archive", SimpleNamespace())
    namespace = {}
    exec(compile(probe.instrument_source(SOURCE), "synthetic.py", "exec"), namespace)
    with pytest.raises(ImportError):
        namespace["PyiFrozenLoader"]().exec_module()
    stderr = capsys.readouterr().err
    assert "private detail" not in stderr
    assert "OMNIX_LPAC_IMPORTER_PROBE:loader_code" in stderr
    result = classify_lpac_boot(stderr.encode(), b"", 1, "exit")
    assert result["bootstrap_probe_marker"] == "loader_code"
    assert result["bootstrap_probe_marker"] in probe.MARKERS
    assert classify_lpac_boot(b"OMNIX_LPAC_IMPORTER_PROBE:private_value\n", b"", 1, "exit")["bootstrap_probe_marker"] == "unavailable"


def test_instrumentation_reports_only_allowlisted_native_import_cause(monkeypatch, capsys):
    import sys
    monkeypatch.setitem(sys.modules, "pyimod01_archive", SimpleNamespace())
    namespace = {}
    exec(compile(probe.instrument_source(SOURCE), "synthetic.py", "exec"), namespace)
    namespace["_omnix_probe_error"](ImportError("DLL load failed while importing _socket: private detail", name="_socket"))
    namespace["_omnix_probe_error"](ImportError("private detail", name="private_module"))
    output = capsys.readouterr().err
    assert "private" not in output
    result = classify_lpac_boot(output.encode(), b"", 1, "exit")
    assert (result["bootstrap_probe_target"], result["bootstrap_probe_reason"]) == ("_socket", "dll_load")
    invalid = classify_lpac_boot(b"OMNIX_LPAC_IMPORTER_ERROR:private_module:private_reason\n", b"", 1, "exit")
    assert invalid["bootstrap_probe_target"] == invalid["bootstrap_probe_reason"] == "unavailable"


def test_instrumentation_reports_only_explicit_allowlisted_winerror(monkeypatch, capsys):
    import sys
    monkeypatch.setitem(sys.modules, "pyimod01_archive", SimpleNamespace())
    namespace = {}
    exec(compile(probe.instrument_source(SOURCE), "synthetic.py", "exec"), namespace)
    report = namespace["_omnix_probe_error"]
    report(ImportError("DLL load failed with error code 126 while importing _ctypes", name="_ctypes"))
    error = ImportError("private detail", name="_socket")
    error.winerror = 5
    report(error)
    error.winerror = 12345
    report(error)
    output = capsys.readouterr().err
    assert "private" not in output and "12345" not in output
    assert "OMNIX_LPAC_IMPORTER_WINERROR:_ctypes:126" in output
    assert "OMNIX_LPAC_IMPORTER_WINERROR:_socket:5" in output
    result = classify_lpac_boot(output.encode(), b"", 1, "exit")
    assert result["bootstrap_probe_target"] == "_ctypes"
    assert result["bootstrap_probe_winerror"] == "126"
    forged = b"OMNIX_LPAC_IMPORTER_ERROR:_ctypes:dll_load\nOMNIX_LPAC_IMPORTER_WINERROR:_socket:5\n"
    assert classify_lpac_boot(forged, b"", 1, "exit")["bootstrap_probe_winerror"] == "unavailable"


@pytest.mark.parametrize(("statement", "marker"), [
    ("_TOP_LEVEL_DIRECTORY = fail()", "top_path"),
    ("if fail():\n    pass", "top_condition"),
    ("class PyiFrozenResourceReader:\n    fail()", "class_resource"),
    ("def extra(value=fail()):\n    pass", "top_definition"),
])
def test_top_level_failure_is_attributed_without_private_text(monkeypatch, capsys, statement, marker):
    import sys
    monkeypatch.setitem(sys.modules, "pyimod01_archive", SimpleNamespace())
    source = SOURCE + "\n" + statement + "\n"

    def fail():
        raise ImportError("private path and details", name="ntpath")

    with pytest.raises(ImportError):
        exec(compile(probe.instrument_source(source), "synthetic.py", "exec"), {"fail": fail})
    output = capsys.readouterr().err
    assert "private" not in output
    result = classify_lpac_boot(output.encode(), b"", 1, "exit")
    assert result["bootstrap_probe_marker"] == marker
    assert result["bootstrap_probe_target"] == "ntpath"
    assert marker in probe.MARKERS


def test_embedded_importer_requires_fixed_instrumentation_markers(tmp_path):
    source = tmp_path / "pyimod02_importers.py"
    source.write_text(probe.instrument_source(SOURCE), encoding="utf-8")
    expected = compile(source.read_bytes(), "pyimod02_importers.py", "exec", dont_inherit=True)

    class Reader:
        def __init__(self, _filename):
            self.toc = {"pyimod02_importers": (0, len(payload), len(payload), 0, "m")}

        def extract(self, _name):
            return payload

    payload = marshal.dumps(expected)
    runner.verify_embedded_importer(tmp_path / "fixture.exe", source, Reader)
    payload = marshal.dumps(compile("pass", "other.py", "exec"))
    with pytest.raises(ValueError, match="not embedded"):
        runner.verify_embedded_importer(tmp_path / "fixture.exe", source, Reader)

    class OversizedReader(Reader):
        def __init__(self, filename):
            super().__init__(filename)
            self.toc["pyimod02_importers"] = (0, 2_000_001, 10, 0, "m")

    with pytest.raises(ValueError, match="archive entry"):
        runner.verify_embedded_importer(tmp_path / "fixture.exe", source, OversizedReader)


def test_copy_requires_pin_and_preserves_original(tmp_path, monkeypatch):
    package = tmp_path / "installed" / "PyInstaller"
    loader = package / "loader" / "pyimod02_importers.py"
    loader.parent.mkdir(parents=True)
    loader.write_text(SOURCE, encoding="utf-8", newline="\n")
    (package / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(probe.importlib.metadata, "version", lambda _: probe.PIN)
    monkeypatch.setattr(probe.importlib.util, "find_spec", lambda _: SimpleNamespace(origin=str(package / "__init__.py")))
    monkeypatch.setattr(probe, "SOURCE_SHA256", hashlib.sha256(SOURCE.encode()).hexdigest())
    destination = tmp_path / "copy"
    probe.prepare_package(destination)
    assert loader.read_text(encoding="utf-8") == SOURCE
    assert "_omnix_probe_wrap" in (destination / "PyInstaller/loader/pyimod02_importers.py").read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        probe.prepare_package(destination)
    monkeypatch.setattr(probe, "SOURCE_SHA256", "0" * 64)
    with pytest.raises(ValueError):
        probe.prepare_package(tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_probe_requires_hosted_opt_in(monkeypatch, capsys):
    monkeypatch.delenv("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC", raising=False)
    assert runner.main() == 1
    assert "hosted opt-in required" in capsys.readouterr().out


def test_importer_trace_workflow_is_explicitly_opt_in():
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    assert 'lpac_importer_trace:\n' in workflow
    input_block = workflow.split("      lpac_importer_trace:\n", 1)[1].split("\n  pull_request:", 1)[0]
    assert "default: false" in input_block
    step = workflow.split("      - name: Experimental instrumented pinned LPAC importer\n", 1)[1].split("\n      - ", 1)[0]
    assert "runner.environment == 'github-hosted'" in step
    assert "github.event_name == 'workflow_dispatch' && (inputs.lpac_dependency_experiment || inputs.lpac_importer_trace)" in step
    assert "github.event_name == 'push'" in step and "'[lpac-importer-trace]'" in step
    assert "run: python scripts/run_lpac_importer_probe.py" in step


def test_worker_variant_prepares_only_owned_copies_in_order(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "core").write_bytes(b"original")
    root = tmp_path / "owned"
    root.mkdir()
    calls = []

    def copy(src, dst):
        calls.append(("copy", dst.name))
        dst.mkdir()
        (dst / "core").write_bytes((src / "core").read_bytes())

    def prepare_images(dst, env):
        calls.append(("images", dst.name))
        assert env == {"hosted": "test"}
        (dst / "core").write_bytes(b"prepared")
        return True

    def prepare_workers(dst, env):
        calls.append(("workers", dst.name))
        assert (dst / "core").read_bytes() == b"prepared"
        assert (dst.parent / "bundle" / "core").read_bytes() == b"original"

    monkeypatch.setattr(runner, "copy_bundle", copy)
    monkeypatch.setattr(runner, "prepare_disposable_images", prepare_images)
    monkeypatch.setattr(runner, "prepare_worker_comparison", prepare_workers)
    result = runner.prepare_worker_variant(root, source, {"hosted": "test"})
    assert result == root / "manifest-bundle"
    assert calls == [("copy", "bundle"), ("copy", "manifest-bundle"),
                     ("images", "manifest-bundle"), ("workers", "manifest-bundle")]
    assert (source / "core").read_bytes() == b"original"


def test_worker_variant_fails_closed_when_manifest_preparation_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "copy_bundle", lambda *_: None)
    monkeypatch.setattr(runner, "prepare_disposable_images", lambda *_: False)
    monkeypatch.setattr(runner, "prepare_worker_comparison", lambda *_: pytest.fail("unexpected preparation"))
    with pytest.raises(ValueError, match="preparation unavailable"):
        runner.prepare_worker_variant(tmp_path, tmp_path / "source", {})


@pytest.mark.parametrize("previous", [None, "previous"])
def test_ctypes_observation_scopes_hosted_staging_gate(tmp_path, monkeypatch, previous):
    import os
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RUNNER_ENVIRONMENT", "github-hosted")
    monkeypatch.setenv("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC", "1")
    if previous is None:
        monkeypatch.delenv("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", raising=False)
    else:
        monkeypatch.setenv("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", previous)
    def probe(*_args, **kwargs):
        assert os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] == "1"
        assert kwargs == {"preload_core": True, "ctypes": True}
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr(runner, "probe_socket_extension", probe)
    with pytest.raises(RuntimeError):
        runner.observe_ctypes(tmp_path, "rustc", "system")
    assert os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") == previous
    monkeypatch.setenv("RUNNER_ENVIRONMENT", "self-hosted")
    with pytest.raises(ValueError, match="hosted diagnostic"):
        runner.observe_ctypes(tmp_path, "rustc", "system")
