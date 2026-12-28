import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from omnix import python_process


def test_windows_venv_launches_native_interpreter_with_venv_identity(monkeypatch):
    monkeypatch.setattr(python_process, "os", SimpleNamespace(name="nt", path=os.path, environ={}))
    monkeypatch.setattr(python_process, "sys", SimpleNamespace(
        executable=os.path.abspath("venv-python.exe"), _base_executable=os.path.abspath("base-python.exe"),
        prefix="venv", base_prefix="base", frozen=False))
    command, env = python_process.python_command(["-m", "worker"], {"__pyvenv_launcher__": "untrusted", "PATH": "safe"})
    assert command == [os.path.abspath("base-python.exe"), "-m", "worker"]
    assert env == {"PATH": "safe", "__PYVENV_LAUNCHER__": os.path.abspath("venv-python.exe")}


def test_frozen_and_non_venv_use_original_executable(monkeypatch):
    monkeypatch.setattr(python_process, "os", SimpleNamespace(name="nt", path=os.path, environ={}))
    runtime = SimpleNamespace(executable="app.exe", prefix="venv", base_prefix="base", frozen=True)
    monkeypatch.setattr(python_process, "sys", runtime)
    assert python_process.python_command(["--worker"], {}) == (["app.exe", "--worker"], {})
    runtime.frozen, runtime.prefix = False, "base"
    assert python_process.python_command(["-m", "worker"], {}) == (["app.exe", "-m", "worker"], {})


def test_windows_venv_without_native_interpreter_fails_closed(monkeypatch):
    monkeypatch.setattr(python_process, "os", SimpleNamespace(name="nt", path=os.path, environ={}))
    monkeypatch.setattr(python_process, "sys", SimpleNamespace(
        executable="venv.exe", prefix="venv", base_prefix="base", frozen=False))
    with pytest.raises(OSError, match="Native virtual environment interpreter"):
        python_process.python_command([], {})


def test_child_imports_the_tested_checkout(tmp_path):
    command, env = python_process.python_command(["-c", "import omnix.python_process as p; print(p.__file__)"])
    result = subprocess.run(command, env=env, cwd=tmp_path, capture_output=True, text=True, timeout=10, check=True)
    # The parent test process may have imported an editable package from a
    # different checkout (for example, an older OneDrive working copy).  The
    # child must be pinned to the repository whose tests are running, so derive
    # the expected source from this test file rather than the parent's import.
    expected = Path(__file__).resolve().parents[1] / "src" / "omnix" / "python_process.py"
    assert Path(result.stdout.strip()).resolve() == expected.resolve()
