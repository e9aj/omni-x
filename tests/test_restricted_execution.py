import pytest

from omnix.hermes_browser import HermesBrowserAdapter
from omnix.tools import PermissionDenied, ToolRegistry


def test_unverified_commands_and_browser_are_denied_even_with_approval(tmp_path, monkeypatch):
    source = tmp_path / "hermes"
    (source / "tools").mkdir(parents=True)
    (source / "tools" / "browser_use_cli.py").write_text("", encoding="utf-8")
    monkeypatch.setattr("omnix.tools.subprocess.Popen", lambda *_a, **_k: pytest.fail("process launched"))
    monkeypatch.setattr("omnix.hermes_browser.subprocess.run", lambda *_a, **_k: pytest.fail("process launched"))
    registry = ToolRegistry(tmp_path, approver=lambda _: True)
    assert "run_command" not in registry.tools
    assert "unknown tool" in registry.call("run_command", {"command": "echo fixture"})
    with pytest.raises(PermissionDenied, match="sandbox isolation"):
        registry.run_command("echo fixture")
    browser = HermesBrowserAdapter(source=source, approver=lambda _: True)
    assert not browser.available
    assert "isolation" in browser.execute("fixture")
    assert "isolation" in browser.shutdown()
    assert "browser_exec" not in registry.tools
