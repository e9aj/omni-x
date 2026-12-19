"""Approval-gated, tool-free inference against a user-selected local model.

Only numeric IPv4 loopback and the fixed OpenAI-compatible /v1 API are
supported. The local server is an untrusted service and may itself forward data
or incur costs; the operator must review it before approving a request.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import socket
import threading
import time
from urllib.parse import urlsplit


class LocalModelError(RuntimeError):
    pass


_REQUEST_DEADLINE_SECONDS = 5.0


def _connection(store, ident: str, permission: str) -> tuple[dict, int]:
    if not isinstance(ident, str) or not ident or len(ident) > 64 or any(c not in "0123456789abcdef-" for c in ident):
        raise ValueError("invalid connection identifier")
    item = next((row for row in store.custom_connections() if row["id"] == ident), None)
    if not item or item["revoked"]:
        raise LocalModelError("connection unavailable or revoked")
    try:
        url = urlsplit(item["endpoint"])
        port = url.port
    except (KeyError, ValueError):
        raise LocalModelError("invalid connection endpoint") from None
    if (item.get("kind") != "model" or item.get("protocol") != "openai-compatible" or
            item.get("auth") != "none" or item.get("billing") != "free" or
            permission not in item.get("permissions", []) or url.scheme != "http" or
            url.hostname != "127.0.0.1" or not port or url.path.rstrip("/") != "/v1" or
            url.username is not None or url.password is not None or url.query or url.fragment):
        raise LocalModelError("only explicitly permitted, unauthenticated local free model connections are supported")
    if permission == "inference" and item.get("execution_policy", "strict-free") not in {"strict-free", "managed"}:
        raise LocalModelError("local model inference is disabled by the connection policy")
    return item, port


def _request(port: int, method: str, path: str, payload: dict | None = None) -> dict:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=_REQUEST_DEADLINE_SECONDS)
    timer = None
    started = time.monotonic()
    try:
        connection.connect()
        sock = connection.sock
        if sock is None:
            raise LocalModelError("local model request failed")
        def interrupt() -> None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        remaining = _REQUEST_DEADLINE_SECONDS - (time.monotonic() - started)
        if remaining <= 0:
            raise LocalModelError("local model request timed out")
        timer = threading.Timer(remaining, interrupt)
        timer.daemon = True
        timer.start()
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        connection.request(method, path, body=body, headers={"Accept": "application/json", "Content-Type": "application/json", "Connection": "close"})
        response = connection.getresponse()
        if response.status != 200:
            raise LocalModelError("local model request failed")
        raw = response.read(1_000_001)
        if time.monotonic() - started >= _REQUEST_DEADLINE_SECONDS:
            raise LocalModelError("local model request timed out")
        if len(raw) > 1_000_000:
            raise LocalModelError("local model response exceeded limit")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise LocalModelError("invalid local model response")
        return result
    except LocalModelError:
        raise
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        raise LocalModelError("local model request failed") from None
    finally:
        if timer is not None:
            timer.cancel()
        connection.close()


def _models(port: int) -> list[str]:
    rows = _request(port, "GET", "/v1/models").get("data")
    if not isinstance(rows, list) or len(rows) > 200:
        raise LocalModelError("invalid local model list")
    result = []
    for row in rows:
        ident = row.get("id") if isinstance(row, dict) else None
        if not isinstance(ident, str) or not 1 <= len(ident) <= 200 or any(ord(c) < 32 or ord(c) == 127 for c in ident):
            raise LocalModelError("invalid local model list")
        result.append(ident)
    return result


def health(store, ident: str, approve) -> dict:
    item, port = _connection(store, ident, "discover")
    if not approve(f"Discover model identifiers from local connection {item['name']} at 127.0.0.1:{port}"):
        raise LocalModelError("local model discovery denied")
    _connection(store, ident, "discover")
    return {"models": _models(port), "billing": "user-declared free; local server may forward requests or incur charges"}


def infer(store, ident: str, model: str, prompt: str, approve) -> dict:
    item, port = _connection(store, ident, "inference")
    if not isinstance(model, str) or not 1 <= len(model) <= 200 or any(ord(c) < 32 or ord(c) == 127 for c in model):
        raise ValueError("invalid model identifier")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        raise ValueError("prompt must contain 1 to 8000 characters")
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    if not approve(f"Send prompt (SHA-256 {digest}, {len(prompt)} characters) to local connection {item['name']} at 127.0.0.1:{port}, model {model}; maximum output 256 tokens. The local server may forward data or incur charges."):
        raise LocalModelError("local model inference denied")
    current, current_port = _connection(store, ident, "inference")
    if current != item or current_port != port:
        raise LocalModelError("connection changed after approval")
    if model not in _models(port):
        raise LocalModelError("selected model is not advertised by the local server")
    _connection(store, ident, "inference")
    response = _request(port, "POST", "/v1/chat/completions", {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 256, "stream": False})
    choices = response.get("choices")
    message = choices[0].get("message") if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict) else None
    answer = message.get("content") if isinstance(message, dict) else None
    if not isinstance(answer, str) or len(answer) > 100_000 or (isinstance(message, dict) and message.get("tool_calls")):
        raise LocalModelError("invalid local model response")
    usage = response.get("usage")
    return {"answer": answer, "model": model, "usage": usage if isinstance(usage, dict) else None}
