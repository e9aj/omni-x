"""Small, policy-gated MCP JSON-RPC client.

The client deliberately owns no credentials and performs no implicit network
connection. Callers must construct a connection explicitly and supply a
permission/audit boundary owned by OMNI-X.
"""

from __future__ import annotations

import json
import ipaddress
import os
import queue
import subprocess
import threading
import time
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from dataclasses import dataclass
from typing import Any, Callable
from jsonschema import Draft202012Validator, SchemaError


class MCPError(RuntimeError):
    pass


@dataclass(frozen=True)
class MCPTool:
    name: str
    description: str = ""
    input_schema: dict[str, Any] | None = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        return None


class MCPConnection:
    def __init__(self, *, name: str, transport: str, endpoint: str = "", command: str = "",
                 args: tuple[str, ...] = (), headers: dict[str, str] | None = None,
                 permission: Callable[[str, dict[str, Any]], bool] | None = None,
                 audit: Callable[[str, str], None] | None = None, timeout: float = 10.0,
                 allowed_hosts: tuple[str, ...] = (), command_authorised: bool = False):
        if not name or len(name) > 120 or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in name):
            raise ValueError("MCP connection name is invalid")
        if transport not in {"stdio", "http"}:
            raise ValueError("MCP transport must be stdio or http")
        if transport == "stdio" and not command:
            raise ValueError("stdio MCP command is required")
        if transport == "http" and not endpoint.startswith(("http://", "https://")):
            raise ValueError("HTTP MCP endpoint must use http or https")
        self.name, self.transport, self.endpoint, self.command = name, transport, endpoint, command
        self.args, self.headers = args, dict(headers or {})
        self.permission, self.audit, self.timeout = permission, audit, timeout
        self.allowed_hosts, self.command_authorised = tuple(allowed_hosts), command_authorised
        self._resolved_ips: tuple[str, ...] | None = None
        self._process: subprocess.Popen[str] | None = None
        self._reader: threading.Thread | None = None
        self._messages: queue.Queue[dict[str, Any]] = queue.Queue()
        self._next_id = 0
        self._tools: dict[str, MCPTool] = {}
        self._lock = threading.Lock()

    def _record(self, event: str, detail: str = "") -> None:
        if self.audit:
            self.audit(event, detail[:500])

    def connect(self) -> dict[str, Any]:
        if self.transport == "stdio":
            if os.name == "nt":
                raise PermissionError("MCP executable launch is unavailable on Windows pending verified isolation")
            if not self.command_authorised:
                raise PermissionError("MCP executable requires explicit authorisation")
            if self._process is not None and self._process.poll() is None:
                return {"status": "connected", "transport": self.transport}
            self._process = subprocess.Popen([self.command, *self.args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                             shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._reader = threading.Thread(target=self._read_stdout, daemon=True)
            self._reader.start()
        result = self._request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                                "clientInfo": {"name": "OMNI-X", "version": "0.1.0"}})
        self._record("connected", self.transport)
        return {"status": "connected", "transport": self.transport, "server": result.get("serverInfo", {})}

    def _read_stdout(self) -> None:
        assert self._process and self._process.stdout
        for line in self._process.stdout:
            try:
                self._validate_response_size(line)
                value = json.loads(line)
                if isinstance(value, dict):
                    self._messages.put(value)
            except (ValueError, TypeError):
                self._record("protocol_error", "invalid JSON response")

    def _request(self, method: str, params: dict[str, Any], cancel: threading.Event | None = None) -> dict[str, Any]:
        with self._lock:
            self._next_id += 1
            ident = self._next_id
            payload = json.dumps({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
            if self.transport == "http":
                parsed = urlsplit(self.endpoint)
                if parsed.username or parsed.password or parsed.hostname not in self.allowed_hosts:
                    raise PermissionError("MCP HTTP host is not explicitly allowlisted")
                # Resolution checks alone do not pin urllib's later socket
                # connection. Until a pinned transport is available, only an
                # explicitly allowed numeric loopback address is safe here.
                try:
                    address = ipaddress.ip_address(parsed.hostname or "")
                except ValueError:
                    raise PermissionError("Remote MCP requires a pinned network transport") from None
                if not address.is_loopback or parsed.fragment:
                    raise PermissionError("Remote MCP requires a pinned network transport")
                try:
                    resolved = tuple(sorted({item[4][0] for item in socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)}))
                except OSError as exc:
                    raise MCPError("MCP host could not be resolved") from exc
                if self._resolved_ips is None:
                    self._resolved_ips = resolved
                elif resolved != self._resolved_ips:
                    raise PermissionError("MCP host resolution changed during the connection")
                request = urllib.request.Request(self.endpoint, data=payload.encode(), headers={"Content-Type": "application/json", **self.headers}, method="POST")
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
                    with opener.open(request, timeout=self.timeout) as response:
                        if int(response.headers.get("Content-Length", "0") or 0) > 2_000_000:
                            raise MCPError("MCP response exceeds the 2 MB limit")
                        raw = response.read(2_000_001)
                        if len(raw) > 2_000_000:
                            raise MCPError("MCP response exceeds the 2 MB limit")
                        value = json.loads(raw)
                except (OSError, ValueError) as exc:
                    raise MCPError("MCP HTTP request failed") from exc
            else:
                if not self._process or not self._process.stdin or self._process.poll() is not None:
                    raise MCPError("MCP stdio process is not connected")
                self._process.stdin.write(payload + "\n")
                self._process.stdin.flush()
                deadline = time.monotonic() + self.timeout
                while True:
                    if cancel and cancel.is_set():
                        raise MCPError("MCP request cancelled")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise MCPError("MCP request timed out")
                    try:
                        value = self._messages.get(timeout=min(0.2, remaining))
                    except queue.Empty:
                        continue
                    if value.get("id") == ident:
                        break
            if not isinstance(value, dict) or value.get("jsonrpc") != "2.0" or type(value.get("id")) is not int or value["id"] != ident:
                raise MCPError("MCP response envelope is invalid")
            if "error" in value:
                raise MCPError("MCP server returned an error")
            result = value.get("result")
            if not isinstance(result, dict):
                raise MCPError("MCP response result is invalid")
            return result

    def discover_tools(self) -> list[MCPTool]:
        result = self._request("tools/list", {})
        tools: list[MCPTool] = []
        for item in result.get("tools", []):
            if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]:
                tool = MCPTool(item["name"], str(item.get("description", "")), item.get("inputSchema"))
                tools.append(tool)
        self._tools = {item.name: item for item in tools}
        self._record("tools_discovered", str(len(tools)))
        return tools

    def call_tool(self, name: str, arguments: dict[str, Any], *, cancel: threading.Event | None = None) -> dict[str, Any]:
        if name not in self._tools:
            raise MCPError("MCP tool is not discovered or allowlisted")
        if not isinstance(arguments, dict):
            raise MCPError("MCP tool arguments must be an object")
        schema = self._tools[name].input_schema or {"type": "object"}
        try:
            Draft202012Validator.check_schema(schema)
            Draft202012Validator(schema).validate(arguments)
        except SchemaError as exc:
            raise MCPError("MCP tool schema is invalid") from exc
        except Exception as exc:
            raise MCPError("MCP tool arguments do not match the discovered schema") from exc
        if self.permission is None or not self.permission(name, arguments):
            self._record("tool_denied", name)
            raise PermissionError("MCP tool permission denied")
        self._record("tool_started", name)
        result = self._request("tools/call", {"name": name, "arguments": arguments}, cancel)
        self._record("tool_completed", name)
        return result

    def _validate_response_size(self, line: str) -> str:
        if len(line.encode("utf-8", "replace")) > 2_000_000:
            raise MCPError("MCP response exceeds the 2 MB limit")
        return line

    def close(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        self._record("closed", self.transport)


class MCPConnectionManager:
    """Bind MCP clients to an already reviewed and enabled registry entry."""

    def __init__(self, registry: Any, audit: Callable[[str, str], None] | None = None):
        self.registry = registry
        self.audit = audit
        self.connections: dict[str, MCPConnection] = {}

    def connect(self, name: str, **kwargs: Any) -> dict[str, Any]:
        spec = self.registry.get(name)
        if spec is None or "mcp" not in spec.interface.lower():
            raise MCPError("MCP integration is not registered")
        if not spec.enabled or spec.revoked or not spec.configured:
            raise PermissionError("MCP integration must be configured and enabled")
        connection = MCPConnection(name=name, audit=self.audit, **kwargs)
        result = connection.connect()
        self.connections[name] = connection
        return result

    def discover_tools(self, name: str) -> list[MCPTool]:
        connection = self.connections.get(name)
        if connection is None:
            raise MCPError("MCP connection is not active")
        return connection.discover_tools()

    def call_tool(self, name: str, tool: str, arguments: dict[str, Any], *, cancel: threading.Event | None = None) -> dict[str, Any]:
        connection = self.connections.get(name)
        if connection is None:
            raise MCPError("MCP connection is not active")
        return connection.call_tool(tool, arguments, cancel=cancel)

    def close(self, name: str) -> None:
        connection = self.connections.pop(name, None)
        if connection:
            connection.close()
