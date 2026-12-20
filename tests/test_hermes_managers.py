from pathlib import Path
import sys
import io
import os
import pytest

pytestmark = pytest.mark.usefixtures("simulated_restricted_execution")
from types import SimpleNamespace

from omnix.credentials import CredentialManager
from omnix.integrations import IntegrationRegistry, IntegrationSpec
from omnix.hermes_memory import HermesMemoryAdapter
from omnix.hermes_browser import HermesBrowserAdapter
from omnix.hermes_sessions import HermesSessionBridge
from omnix.skills_manager import SkillsManager
from omnix.store import Store


def test_enabled_skill_context_is_relevant_and_dependency_checked(tmp_path: Path):
    root = tmp_path / "workspace"
    skill = root / ".omnix" / "skills" / "review"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("description: Review\npermissions: filesystem.read\nReview safely.", encoding="utf-8")
    events = []
    manager = SkillsManager(root, audit=lambda *item: events.append(item))
    manager.state_path = tmp_path / "skills-state.json"
    manager.set_enabled("review", True, manager.inspect("review")["sha256"])
    text, loaded, skipped = manager.relevant_context("please review this", allowed_permissions={"filesystem.read"}, credentials=CredentialManager(tmp_path / "creds.json"))
    assert "Review safely." in text
    assert loaded == ["review"]
    assert skipped == []
    assert events == [("review", "loaded", "relevant enabled skill")]


def test_integration_registry_is_declarative_and_health_is_fail_closed():
    registry = IntegrationRegistry()
    registry.register(IntegrationSpec("demo", "api", credentials=("DEMO_KEY",), permissions=("network.read",)))
    assert registry.health("demo")["healthy"] is False
    assert registry.health("missing")["healthy"] is False


def test_hermes_session_memory_adapters_preserve_sqlite(tmp_path: Path):
    store = Store(tmp_path / "omnix.sqlite3")
    sessions = HermesSessionBridge(store)
    session_id = sessions.begin()
    sessions.record_turn(session_id, "remember this", "stored")
    sessions.bind(session_id, "hermes-session-1")
    memory = HermesMemoryAdapter(store)
    memory.remember("test-key", "test-value")
    assert sessions.history(session_id)[-1]["content"] == "stored"
    assert store.hermes_session(session_id) == "hermes-session-1"
    assert memory.recall("test-key")[0]["value"] == "test-value"
    assert store.skill_events() == []
    store.db.close()


@pytest.mark.skipif(os.name == "nt", reason="Windows browser execution is disabled pending isolation")
def test_hermes_browser_adapter_requires_omnix_approval(tmp_path: Path):
    source = tmp_path / "hermes"
    (source / "tools").mkdir(parents=True)
    (source / "tools" / "browser_use_cli.py").write_text("", encoding="utf-8")
    adapter = HermesBrowserAdapter(source=source, approver=lambda _: False)
    assert "denied" in adapter.execute("open('https://example.com')").lower()


@pytest.mark.skipif(os.name == "nt", reason="Windows browser execution is disabled pending isolation")
def test_browser_code_is_delivered_over_stdin_not_command_line(tmp_path: Path, monkeypatch):
    source = tmp_path / "hermes"
    (source / "tools").mkdir(parents=True)
    (source / "tools" / "browser_use_cli.py").write_text("", encoding="utf-8")
    class Input(io.StringIO):
        def close(self):
            self.received = self.getvalue()
    process = type("Process", (), {"stdin": Input(), "stdout": io.StringIO("ok"), "stderr": io.StringIO("")})()
    calls = []
    monkeypatch.setattr("omnix.hermes_browser.hermes_python", lambda: Path(sys.executable))
    monkeypatch.setattr("omnix.hermes_browser.subprocess.Popen", lambda args, **kwargs: calls.append(args) or process)
    monkeypatch.setattr("omnix.hermes_browser.wait_owned_process", lambda *_args: ("completed", False))
    adapter = HermesBrowserAdapter(source=source, approver=lambda _: True)
    assert adapter.execute("private fixture code") == "ok"
    assert process.stdin.received == "private fixture code"
    assert all("private fixture code" not in arg for arg in calls[0])


@pytest.mark.skipif(os.name == "nt", reason="Windows browser execution is disabled pending isolation")
def test_browser_rejects_oversized_code_without_launch(tmp_path: Path, monkeypatch):
    source = tmp_path / "hermes"
    (source / "tools").mkdir(parents=True)
    (source / "tools" / "browser_use_cli.py").write_text("", encoding="utf-8")
    monkeypatch.setattr("omnix.hermes_browser.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("browser launched"))
    adapter = HermesBrowserAdapter(source=source, approver=lambda _: True)
    assert "size limit" in adapter.execute("x" * 100_001)


@pytest.mark.skipif(os.name == "nt", reason="Windows browser execution is disabled pending isolation")
def test_hermes_browser_drains_verbose_child_output(tmp_path: Path, monkeypatch):
    source = tmp_path / "hermes"
    (source / "tools").mkdir(parents=True)
    (source / "tools" / "browser_use_cli.py").write_text(
        "import sys\ndef browser_exec(code, timeout_s):\n"
        "    sys.stdout.write('o' * 200000)\n"
        "    sys.stderr.write('e' * 200000)\n"
        "    return 'finished'\n", encoding="utf-8")
    monkeypatch.setattr("omnix.hermes_browser.hermes_python", lambda: Path(sys.executable))
    adapter = HermesBrowserAdapter(source=source, approver=lambda _: True)
    result = adapter.execute("fixture", timeout_s=2)
    assert "timeout" not in result.lower()
    assert len(result) <= 20_000
    assert "e" in result


@pytest.mark.skipif(os.name != "nt", reason="Windows-specific fail-closed boundary")
def test_windows_browser_cannot_launch_even_with_approval(tmp_path: Path, monkeypatch):
    source = tmp_path / "hermes"
    (source / "tools").mkdir(parents=True)
    (source / "tools" / "browser_use_cli.py").write_text("", encoding="utf-8")
    monkeypatch.setattr("omnix.hermes_browser.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("browser launched"))
    monkeypatch.setattr("omnix.hermes_browser.subprocess.run", lambda *_args, **_kwargs: pytest.fail("browser shutdown launched"))
    adapter = HermesBrowserAdapter(source=source, approver=lambda _: True)
    assert not adapter.available
    assert "unavailable" in adapter.execute("fixture").lower()
    assert "unavailable" in adapter.shutdown().lower()
