from pathlib import Path
import threading
import io
import os
import time
import sys
import pytest

# Existing lifecycle tests simulate proof; real admission is tested separately.
pytestmark = pytest.mark.usefixtures("simulated_restricted_execution")

from omnix.tools import PermissionDenied, ToolRegistry, _command_environment


def test_tools_are_workspace_scoped_and_writes_need_approval(tmp_path: Path):
    registry = ToolRegistry(tmp_path)
    (tmp_path / "note.txt").write_text("hello OMNI-X", encoding="utf-8")
    assert "OMNI-X" in registry.read_file("note.txt")
    assert "note.txt" in registry.search_text("omni")
    assert "requires explicit approval" in registry.call("write_file", {"path": "new.txt", "content": "x"})
    assert "outside" in registry.call("read_file", {"path": ".."})


def test_search_skips_linked_files_outside_workspace(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("private fixture", encoding="utf-8")
    try:
        (workspace / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("file symlinks are unavailable")
    assert ToolRegistry(workspace).search_text("private fixture") == "No matches."


def test_search_stops_after_result_limit(tmp_path: Path):
    (tmp_path / "many.txt").write_text("match\n" * 300, encoding="utf-8")
    result = ToolRegistry(tmp_path).search_text("match")
    assert len(result.splitlines()) == 200
    assert "many.txt:200:match" in result


def test_approved_write(tmp_path: Path):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    assert registry.write_file("new.txt", "content") == "Wrote new.txt"
    assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "content"


def test_tool_policy_revoked_during_approval_prevents_write(tmp_path: Path):
    enabled = [True]
    def approve(_action):
        enabled[0] = False
        return True
    registry = ToolRegistry(tmp_path, approver=approve)
    registry.policy_guard = lambda: enabled[0]
    result = registry.call("write_file", {"path": "new.txt", "content": "fixture"})
    assert "approval" in result
    assert not (tmp_path / "new.txt").exists()


@pytest.mark.parametrize("name,arguments", [
    ("write_file", {"path": "new.txt", "content": "content"}),
    ("run_command", {"command": "echo unexpected"}),
])
def test_cancel_during_approval_prevents_action(tmp_path: Path, monkeypatch, name, arguments):
    if os.name == "nt" and name == "run_command":
        pytest.skip("Windows command execution is disabled pending isolation")
    cancel = threading.Event()

    def approve(_action):
        cancel.set()
        return True

    registry = ToolRegistry(tmp_path, approver=approve, cancel_event=cancel)
    monkeypatch.setattr("omnix.tools.subprocess.Popen", lambda *args, **kwargs: pytest.fail("command started after cancellation"))
    with pytest.raises(RuntimeError, match="Task cancelled"):
        registry.call(name, arguments)
    assert not (tmp_path / "new.txt").exists()


@pytest.mark.parametrize("name,arguments", [
    ("write_file", {"path": "new.txt", "content": "content"}),
    ("run_command", {"command": "echo unexpected"}),
])
def test_deadline_during_approval_prevents_action(tmp_path: Path, monkeypatch, name, arguments):
    if os.name == "nt" and name == "run_command":
        pytest.skip("Windows command execution is disabled pending isolation")
    registry = ToolRegistry(tmp_path)

    def approve(_action):
        registry.set_deadline(time.monotonic() - 1)
        return True

    registry.approver = approve
    registry.set_deadline(time.monotonic() + 10)
    monkeypatch.setattr("omnix.tools.subprocess.Popen", lambda *args, **kwargs: pytest.fail("command started after deadline"))
    with pytest.raises(RuntimeError, match="Task timeout exceeded"):
        registry.call(name, arguments)
    assert not (tmp_path / "new.txt").exists()


@pytest.mark.skipif(os.name == "nt", reason="Windows browser execution is disabled pending isolation")
def test_deadline_during_browser_approval_prevents_launch(tmp_path: Path, monkeypatch):
    registry = ToolRegistry(tmp_path)
    source = tmp_path / "browser"
    (source / "tools").mkdir(parents=True)
    (source / "tools" / "browser_use_cli.py").write_text("", encoding="utf-8")
    registry.browser.source = source
    registry.set_deadline(time.monotonic() + 10)
    registry.approver = lambda _action: (registry.set_deadline(time.monotonic() - 1) or True)
    monkeypatch.setattr("omnix.hermes_browser.subprocess.Popen", lambda *args, **kwargs: pytest.fail("browser started after deadline"))
    with pytest.raises(RuntimeError, match="Task timeout exceeded"):
        registry.browser.execute("fixture")


@pytest.mark.skipif(os.name == "nt", reason="Windows command execution is disabled pending isolation")
def test_deadline_stops_an_active_command(tmp_path: Path, monkeypatch):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    registry.set_deadline(time.monotonic() + 10)
    process = type("Process", (), {"stdout": io.StringIO(""), "stderr": io.StringIO("")})()
    monkeypatch.setattr("omnix.tools.subprocess.Popen", lambda *args, **kwargs: process)

    def wait(_process, stop, _timeout):
        assert not stop.is_set()
        registry.set_deadline(time.monotonic() - 1)
        assert stop.is_set()
        return "force stopped", True

    monkeypatch.setattr("omnix.tools.wait_owned_process", wait)
    with pytest.raises(RuntimeError, match="Task timeout exceeded"):
        registry.run_command("fixture")


def test_command_environment_excludes_credentials(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "secret")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("SAFE_LOCALE", "en-GB")
    environment = _command_environment()
    assert "OMNIX_IPC_TOKEN" not in environment
    assert "OPENAI_API_KEY" not in environment
    assert environment["SAFE_LOCALE"] == "en-GB"
    isolated = _command_environment("C:/isolated-profile")
    assert isolated["USERPROFILE"].endswith("isolated-profile")
    assert isolated["APPDATA"].endswith("isolated-profile\\AppData\\Roaming") or isolated["APPDATA"].endswith("isolated-profile/AppData/Roaming")


@pytest.mark.skipif(os.name == "nt", reason="Windows command execution is disabled pending isolation")
@pytest.mark.parametrize("command", [
    "python -c \"print('password=secret')\"",
    "echo %OPENAI_API_KEY%",
    "echo $ACCESS_TOKEN",
])
def test_secret_references_are_rejected_before_process_launch(tmp_path: Path, command: str, monkeypatch):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    monkeypatch.setattr("omnix.tools.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("secret-bearing command launched"))
    with pytest.raises(PermissionDenied, match="secret references"):
        registry.run_command(command)


@pytest.mark.skipif(os.name == "nt", reason="Windows command execution is disabled pending isolation")
@pytest.mark.parametrize("command", ["curl https://example.com", "Invoke-WebRequest https://example.com", "ssh user@example.com"])
def test_network_commands_are_rejected(tmp_path: Path, command: str, monkeypatch):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    monkeypatch.setattr("omnix.tools.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("network command launched"))
    with pytest.raises(PermissionDenied, match="network commands"):
        registry.run_command(command)


def test_browser_reports_task_deadline_after_stop_signal(tmp_path: Path, monkeypatch):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    registry.set_deadline(time.monotonic() + 10)

    def execute(_code, _timeout):
        registry.set_deadline(time.monotonic() - 1)
        assert registry.browser.cancel_event.is_set()
        return "Browser cancelled"

    monkeypatch.setattr(registry.browser, "execute", execute)
    with pytest.raises(RuntimeError, match="Task timeout exceeded"):
        registry.browser_exec("fixture")


@pytest.mark.skipif(os.name == "nt" or os.environ.get("OMNIX_RUN_PROVIDER_PROCESS_TESTS") != "1", reason="real process test requires enabled command execution in hosted CI")
def test_real_command_stops_at_task_deadline(tmp_path: Path):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    registry.set_deadline(time.monotonic() + 1)
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="Task timeout exceeded"):
        registry.run_command(f'"{sys.executable}" -c "import time; time.sleep(30)"')
    assert time.monotonic() - started < 12


@pytest.mark.skipif(os.name == "nt", reason="Windows command execution is disabled pending isolation")
def test_dangerous_command_is_rejected(tmp_path: Path):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    assert "dangerous command rejected" in registry.call("run_command", {"command": "git reset --hard HEAD"})


@pytest.mark.skipif(os.name == "nt", reason="Windows command execution is disabled pending isolation")
def test_verbose_command_output_is_bounded(tmp_path: Path):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    result = registry.run_command(f'"{sys.executable}" -c "import sys; sys.stdout.write(\'x\' * 2000000); sys.stderr.write(\'done\')"')
    assert len(result) <= 20_000
    assert result.endswith("done")


@pytest.mark.skipif(os.name == "nt", reason="Windows command execution is disabled pending isolation")
def test_hanging_command_is_gracefully_then_hard_cancelled(tmp_path: Path):
    cancel = threading.Event()
    registry = ToolRegistry(tmp_path, approver=lambda _: True, cancel_event=cancel)
    result = []

    def run():
        try:
            result.append(registry.run_command(f'"{sys.executable}" -c "import time; time.sleep(30)"'))
        except RuntimeError as exc:
            result.append(str(exc))

    thread = threading.Thread(target=run)
    thread.start(); time.sleep(.3); cancel.set(); thread.join(8)
    assert not thread.is_alive()
    assert result == ["Task cancelled"]


@pytest.mark.skipif(os.name != "nt", reason="Windows-specific fail-closed boundary")
def test_windows_command_execution_is_unavailable_even_with_approval(tmp_path: Path, monkeypatch):
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    monkeypatch.setattr("omnix.tools.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("command launched"))
    assert "run_command" not in registry.tools
    assert "unknown tool" in registry.call("run_command", {"command": "arbitrary executable"})
    with pytest.raises(PermissionDenied, match="sandbox isolation"):
        registry.run_command("arbitrary executable")
