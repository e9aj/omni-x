import json
import os
import subprocess
import sys
import textwrap
from threading import Event

import pytest

from omnix.integrations import IntegrationRegistry, IntegrationSpec
from omnix.mcp_client import MCPConnection, MCPConnectionManager, MCPError, MCPTool


def use_local_mcp_fixture(monkeypatch):
    # Only tests substitute an owned local process for the unavailable launcher.
    def launch(command, args):
        return subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    monkeypatch.setattr("omnix.mcp_client.restricted_execution.launch_mcp_stdio", launch)


SERVER = """import json, sys
for line in sys.stdin:
    request = json.loads(line)
    method = request['method']
    if method == 'initialize':
        result = {'serverInfo': {'name': 'fixture'}}
    elif method == 'tools/list':
        result = {'tools': [{'name': 'read_note', 'description': 'read', 'inputSchema': {'type': 'object', 'required': ['path'], 'properties': {'path': {'type': 'string'}}}}]}
    elif method == 'tools/call':
        result = {'content': [{'type': 'text', 'text': 'fixture-result'}]}
    else:
        result = {}
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
"""


@pytest.mark.skipif(os.name == "nt", reason="Windows MCP subprocesses require verified isolation")
def test_stdio_mcp_connects_discovers_and_executes_with_permission(tmp_path, monkeypatch):
    use_local_mcp_fixture(monkeypatch)
    events = []
    connection = MCPConnection(name="fixture", transport="stdio", command=sys.executable,
                               args=("-u", "-c", SERVER),
                               permission=lambda name, arguments: name == "read_note" and arguments == {"path": "x.md"},
                               audit=lambda event, detail: events.append((event, detail)), command_authorised=True)
    try:
        assert connection.connect()["status"] == "connected"
        assert [tool.name for tool in connection.discover_tools()] == ["read_note"]
        result = connection.call_tool("read_note", {"path": "x.md"})
        assert result["content"][0]["text"] == "fixture-result"
        with pytest.raises(PermissionError):
            connection.call_tool("read_note", {"path": "secret.md"})
        with pytest.raises(MCPError):
            connection.call_tool("unknown", {})
        assert ("tool_completed", "read_note") in events
        assert ("tool_denied", "read_note") in events
    finally:
        connection.close()


@pytest.mark.skipif(os.name == "nt", reason="Windows MCP subprocesses require verified isolation")
def test_mcp_cancellation_is_bounded(tmp_path, monkeypatch):
    use_local_mcp_fixture(monkeypatch)
    slow_server = textwrap.dedent("""import json, sys, time
for line in sys.stdin:
    request = json.loads(line)
    if request['method'] == 'initialize':
        result = {'serverInfo': {'name': 'fixture'}}
    else:
        time.sleep(30)
        result = {}
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
    """)
    connection = MCPConnection(name="fixture", transport="stdio", command=sys.executable,
                               args=("-u", "-c", slow_server), timeout=0.2, command_authorised=True)
    cancel = Event()
    try:
        connection.connect()
        cancel.set()
        with pytest.raises(MCPError):
            connection._request("tools/list", {}, cancel=cancel)
    finally:
        connection.close()


def test_mcp_manager_requires_reviewed_enabled_configured_entry():
    registry = IntegrationRegistry()
    registry.register(IntegrationSpec("fixture-mcp", "mcp", interface="mcp", enabled=False, configured=False))
    manager = MCPConnectionManager(registry)
    with pytest.raises(PermissionError):
        manager.connect("fixture-mcp", transport="stdio", command=sys.executable, args=("-u", "-c", SERVER), command_authorised=True)


def test_mcp_rejects_unauthorised_executable_and_unallowlisted_http():
    with pytest.raises(PermissionError):
        MCPConnection(name="fixture", transport="stdio", command=sys.executable).connect()
    connection = MCPConnection(name="remote", transport="http", endpoint="http://127.0.0.1:9/mcp", allowed_hosts=("example.com",))
    with pytest.raises(PermissionError):
        connection._request("initialize", {})


def test_discovery_does_not_grant_tool_permission(monkeypatch):
    connection = MCPConnection(name="fixture", transport="http", endpoint="https://127.0.0.1/mcp", allowed_hosts=("127.0.0.1",))
    connection._tools["example"] = MCPTool("example", input_schema={"type": "object"})
    monkeypatch.setattr(connection, "_request", lambda *_args, **_kwargs: pytest.fail("tool request sent without permission"))
    with pytest.raises(PermissionError, match="permission denied"):
        connection.call_tool("example", {})


@pytest.mark.parametrize("payload", [b'{"jsonrpc":"2.0","id":999,"result":{}}', b" " * 2_000_001])
def test_http_rejects_mismatched_or_oversized_response(monkeypatch, payload):
    from omnix.pinned_http import PinnedTransportError
    def request(*_args, **_kwargs):
        if len(payload) > 2_000_000:
            raise PinnedTransportError("too large")
        return 200, payload
    monkeypatch.setattr("omnix.mcp_client.PinnedHTTP.request", request)
    connection = MCPConnection(name="fixture", transport="http", endpoint="https://127.0.0.1/mcp", allowed_hosts=("127.0.0.1",))
    with pytest.raises(MCPError):
        connection._request("initialize", {})


def test_remote_mcp_requires_explicit_host_allowlist(monkeypatch):
    monkeypatch.setattr("omnix.pinned_http.socket.getaddrinfo", lambda *_a, **_k: pytest.fail("DNS queried"))
    connection = MCPConnection(name="remote", transport="http", endpoint="https://example.com/mcp", allowed_hosts=("example.com",))
    connection.allowed_hosts = ()
    with pytest.raises(PermissionError, match="not permitted"):
        connection._request("initialize", {})


@pytest.mark.skipif(os.name == "nt", reason="Windows MCP subprocesses require verified isolation")
def test_mcp_rejects_schema_invalid_arguments(monkeypatch):
    use_local_mcp_fixture(monkeypatch)
    connection = MCPConnection(name="fixture", transport="stdio", command=sys.executable,
                               args=("-u", "-c", SERVER), command_authorised=True)
    try:
        connection.connect()
        connection.discover_tools()
        with pytest.raises(MCPError):
            connection.call_tool("read_note", {"path": 42})
    finally:
        connection.close()


def test_mcp_executable_is_denied_without_verified_isolation_even_when_authorised(monkeypatch):
    monkeypatch.setattr("omnix.mcp_client.restricted_execution.restricted_execution_verified", lambda: True)
    monkeypatch.setattr("omnix.mcp_client.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("MCP executable launched"))
    connection = MCPConnection(name="fixture", transport="stdio", command=sys.executable, command_authorised=True)
    with pytest.raises(PermissionError, match="pending verified isolation"):
        connection.connect()
