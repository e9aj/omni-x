"""Guard the hosted fixture's staged-image path contract without launching LPAC."""
from pathlib import Path


def test_socket_probes_use_the_staged_executable_directory():
    source = (Path(__file__).resolve().parents[1] / "scripts/windows_isolation_fixture.rs").read_text()
    helper = source.split("fn staged_internal()", 1)[1].split("\n}", 1)[0]
    assert "env::current_exe()" in helper and 'join("_internal")' in helper
    preload = source.split('"runtime-load-socket-after-core" |', 1)[1].split('"runtime-load-socket-manifest-control"', 1)[0]
    extension = source.split('"runtime-load-socket-extension" =>', 1)[1].split('"runtime-load-diagnostic-copy"', 1)[0]
    for probe in (preload, extension):
        assert "staged_internal()" in probe
        assert "LOCALAPPDATA" not in probe
    assert 'join("_socket.pyd")' in extension
    assert '(args[1] == "runtime-load-socket-after-core" && args[2] == "_socket.pyd")' in preload
    assert '(args[1] == "runtime-load-ctypes-after-core" && args[2] == "_ctypes.pyd")' in preload
    assert 'join(&args[2])' in preload
    assert 'join("python313.dll")' in preload


def test_runtime_diagnostics_never_use_the_profile_as_the_staged_bundle():
    source = (Path(__file__).resolve().parents[1] / "scripts/windows_isolation_fixture.rs").read_text()
    for name in ("probe_activation_context", "probe_external_activation_context", "probe_import_symbols"):
        body = source.split(f"fn {name}(", 1)[1].split("\n}\n", 1)[0]
        assert "staged_internal()" in body and "LOCALAPPDATA" not in body
    for name in ("runtime-execute-bundle", "runtime-load-bundle", "runtime-load-control",
                 "runtime-load-diagnostic-copy", "runtime-last-status", "runtime-search-bundle", "runtime-probe-imports"):
        body = source.split(f'"{name}" =>', 1)[1].split("\n        \"", 1)[0]
        assert "staged_internal()" in body and "LOCALAPPDATA" not in body
