"""The documented test launcher removes credentials before pytest starts."""
import importlib.util
import sys
from pathlib import Path


def test_launcher_sanitises_environment_before_starting_pytest(monkeypatch, tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts" / "run_isolated_tests.py"
    spec = importlib.util.spec_from_file_location("isolated_test_launcher", script)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    monkeypatch.setenv("PRIVATE_PROVIDER_TOKEN", "synthetic-secret")
    monkeypatch.setenv("HOME", str(tmp_path / "real-home-placeholder"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "--some-untrusted-plugin")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "untrusted"))
    monkeypatch.setattr(sys, "argv", [str(script), "tests/test_example.py"])

    def fake_call(arguments, *, env):
        assert arguments == [sys.executable, "-m", "pytest", "tests/test_example.py"]
        assert "PRIVATE_PROVIDER_TOKEN" not in env
        assert "PYTEST_ADDOPTS" not in env
        assert env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
        assert Path(env["PYTHONPATH"]) == script.parents[1] / "src"
        assert env["HOME"] != str(tmp_path / "real-home-placeholder")
        assert Path(env["OMNIX_DATA_DIR"]).is_relative_to(Path(env["HOME"]))
        return 17

    monkeypatch.setattr(launcher.subprocess, "call", fake_call)
    assert launcher.main() == 17
