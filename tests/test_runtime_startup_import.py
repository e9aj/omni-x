"""The desktop health service should not initialise the agent runtime on import."""
import json
from pathlib import Path
import subprocess
import sys


def test_desktop_import_defers_agent_runtime():
    source = Path(__file__).resolve().parents[1] / "src"
    code = ("import json,sys; sys.path.insert(0,sys.argv[1]); import omnix.desktop_server; "
            "print(json.dumps([name for name in ('omnix.runtime','omnix.agent_backend','omnix.providers','omnix.tools') if name in sys.modules]))")
    result = subprocess.run([sys.executable, "-I", "-c", code, str(source)], capture_output=True,
                            text=True, timeout=30, check=True)
    assert json.loads(result.stdout) == []


def test_runtime_factory_preserves_arguments(monkeypatch):
    from omnix import runtime, runtime_factory

    monkeypatch.setattr(runtime, "AgentRuntime", lambda *args, **kwargs: (args, kwargs))
    assert runtime_factory.create_agent_runtime("settings", policy="fixture") == (("settings",), {"policy": "fixture"})
