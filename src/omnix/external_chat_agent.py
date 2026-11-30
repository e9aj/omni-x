"""Approved external agent delegation via OpenAI-compatible chat gateways.

Hermes and OpenClaw may run remote tools under their own policy. No local tool,
spending, data retention, or cancellation guarantees extend to those runtimes.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from urllib.parse import urlsplit

from .external_agent import DelegationError, _require_delegation_mode
from .pinned_http import PinnedHTTP, PinnedTransportError
from .remote_byom import _slot
from .secrets import get_secret, set_secret


def connection_for_binding(store, ident: str) -> dict:
    if not isinstance(ident, str) or not ident or len(ident) > 64 or any(c not in "0123456789abcdef-" for c in ident):
        raise ValueError("invalid connection identifier")
    record = next((item for item in store.custom_connections() if item.get("id") == ident), None)
    if not record or record.get("revoked"):
        raise DelegationError("connection unavailable or revoked")
    try:
        endpoint = urlsplit(record["endpoint"])
        port = endpoint.port
    except (KeyError, ValueError):
        raise DelegationError("invalid agent endpoint") from None
    if (record.get("kind") != "agent" or record.get("protocol") != "openai-compatible" or
            record.get("auth") != "bearer" or endpoint.scheme != "https" or not endpoint.hostname or
            endpoint.username is not None or endpoint.password is not None or endpoint.query or endpoint.fragment or
            endpoint.path.rstrip("/") != "/v1" or (port is not None and not 1 <= port <= 65535)):
        raise DelegationError("only HTTPS OpenAI-compatible agent connections with bearer authentication are supported")
    return record


def bind_credential(store, ident: str, credential: str) -> None:
    record = connection_for_binding(store, ident)
    if not isinstance(credential, str) or not 1 <= len(credential) <= 4096 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
        raise ValueError("invalid connection credential")
    set_secret(_slot(record), credential)


def delegate_chat(store, ident: str, model: str, prompt: str, settings_for, approve) -> dict:
    """Send one approved task; return a bounded, untrusted response without retries."""
    record = connection_for_binding(store, ident)
    if record.get("execution_policy", "strict-free") != "external-delegation" or "delegate" not in record.get("permissions", []):
        raise DelegationError("external delegation is not enabled for this connection")
    _require_delegation_mode(settings_for)
    if not isinstance(model, str) or not 1 <= len(model) <= 200 or any(ord(c) < 33 or ord(c) == 127 for c in model):
        raise ValueError("invalid agent target")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        raise ValueError("prompt must contain 1 to 8000 characters")
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    endpoint = record["endpoint"].rstrip("/") + "/chat/completions"
    if not approve(f"Send prompt SHA-256 {digest} ({len(prompt)} characters) to external agent {record['name']} at {endpoint}, target {model}. The remote runtime may use tools, retain or forward data, and incur costs. OMNI-X cannot enforce remote spending, permissions or cancellation; dispatched work may continue."):
        raise DelegationError("external delegation denied")
    _require_delegation_mode(settings_for)
    if connection_for_binding(store, ident) != record:
        raise DelegationError("connection changed after approval")
    credential = get_secret(_slot(record))
    if not isinstance(credential, str) or not 1 <= len(credential) <= 4096 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
        raise DelegationError("scoped agent credential unavailable")
    _require_delegation_mode(settings_for)
    if connection_for_binding(store, ident) != record:
        raise DelegationError("connection changed before dispatch")
    request_id = str(uuid.uuid4())
    audit_id = "external:" + request_id
    store.event(audit_id, "external_delegation_started", json.dumps({"connection_id": ident, "prompt_sha256": digest, "endpoint_sha256": hashlib.sha256(endpoint.encode()).hexdigest()}))
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False}
    try:
        status, raw = PinnedHTTP(endpoint, (urlsplit(endpoint).hostname,), timeout=30).request(
            "POST", json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            {"Authorization": "Bearer " + credential, "Content-Type": "application/json", "Accept": "application/json"}, max_bytes=1_000_000)
        if status != 200 or credential.encode() in raw:
            raise DelegationError("invalid external agent response")
        response = json.loads(raw)
        choices = response.get("choices") if isinstance(response, dict) else None
        choice = choices[0] if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict) else None
        message = choice.get("message") if choice else None
        answer = message.get("content") if isinstance(message, dict) else None
        finish = choice.get("finish_reason") if choice else None
        if not isinstance(answer, str) or len(answer) > 100000 or message.get("tool_calls") or finish not in {"stop", "length", "cancelled", "error"}:
            raise DelegationError("invalid external agent response")
        audit_warning = None
        try:
            store.event(audit_id, "external_delegation_response", json.dumps({"connection_id": ident, "finish_reason": finish}))
        except Exception:
            audit_warning = "The response was received, but its audit outcome could not be recorded."
        return {"answer": answer, "finish_reason": finish, "trust": "untrusted remote output", "limitations": "Remote permissions, cost and cancellation are not enforced by OMNI-X; dispatched work may continue.", "audit_warning": audit_warning}
    except (DelegationError, PinnedTransportError, OSError, ValueError, TypeError, PermissionError):
        try:
            store.event(audit_id, "external_delegation_uncertain", json.dumps({"connection_id": ident}))
        except Exception:
            pass
        raise DelegationError("external request failed; remote work may still be running") from None
