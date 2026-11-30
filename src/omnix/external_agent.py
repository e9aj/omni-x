"""Explicit, bounded A2A delegation to a user-managed external agent.

The remote runtime is a separate trust boundary. This client cannot enforce
its tools, spending, data retention or cancellation. A2A 0.3 JSON-RPC only.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from urllib.parse import urlsplit

from .a2a_discovery import _record, discover_agent_card
from .pinned_http import PinnedHTTP, PinnedTransportError
from .remote_byom import _slot
from .secrets import get_secret


class DelegationError(RuntimeError):
    pass


def _require_paid_authorisation(settings_for) -> None:
    settings = settings_for()
    if settings.mode not in {"SMART", "PERFORMANCE"} or settings.allow_paid is not True:
        raise DelegationError("external delegation requires paid usage to be explicitly enabled; remote spending cannot be enforced")


def delegate(store, ident: str, task_url: str, prompt: str, settings_for, approve) -> dict:
    """Make one approved message/send request; do not poll or retry remote work."""
    record = _record(store, ident)
    if record.get("execution_policy", "strict-free") != "external-delegation" or "delegate" not in record.get("permissions", []):
        raise DelegationError("external delegation is not enabled for this connection")
    _require_paid_authorisation(settings_for)
    if record.get("auth") != "bearer":
        raise DelegationError("external delegation requires a scoped bearer credential")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        raise ValueError("prompt must contain 1 to 8000 characters")
    if not isinstance(task_url, str) or len(task_url) > 2048:
        raise ValueError("invalid task endpoint")
    try:
        card, target = urlsplit(record["endpoint"]), urlsplit(task_url)
        same_origin = (target.scheme, target.hostname, target.port or 443) == (card.scheme, card.hostname, card.port or 443)
    except ValueError:
        raise ValueError("invalid task endpoint") from None
    if not same_origin or target.scheme != "https" or not target.hostname or target.username is not None or target.password is not None or target.query or target.fragment:
        raise DelegationError("task endpoint must be HTTPS on the registered agent origin")
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    description = (f"Read the agent card at {record['endpoint']} and delegate prompt SHA-256 {digest} ({len(prompt)} characters) to {record['name']} at {task_url}. "
                   "The external agent can use its own tools, retain or forward data, and incur costs. "
                   "OMNI-X cannot enforce remote spending, permissions or cancellation; revocation cannot recall dispatched work.")
    if not approve(description):
        raise DelegationError("external delegation denied")
    _require_paid_authorisation(settings_for)
    if _record(store, ident) != record:
        raise DelegationError("connection changed after approval")
    credential = get_secret(_slot(record))
    if not credential or len(credential) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
        raise DelegationError("scoped agent credential unavailable")
    card_summary = discover_agent_card(store, ident, lambda _: True, lambda _: credential)
    if card_summary["protocol_version"] != "0.3.0":
        raise DelegationError("only A2A 0.3.0 JSON-RPC is supported")
    _require_paid_authorisation(settings_for)
    if _record(store, ident) != record:
        raise DelegationError("connection changed before dispatch")
    request_id = str(uuid.uuid4())
    request = {"jsonrpc": "2.0", "id": request_id, "method": "message/send", "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": prompt}], "messageId": str(uuid.uuid4())}, "configuration": {"blocking": True, "acceptedOutputModes": ["text/plain"], "historyLength": 1}}}
    audit_id = "external:" + request_id
    # Fail closed if local audit cannot be written before any task dispatch.
    store.event(audit_id, "external_delegation_started", json.dumps({"connection_id": ident, "prompt_sha256": digest, "endpoint_sha256": hashlib.sha256(task_url.encode("utf-8")).hexdigest()}))
    try:
        status, raw = PinnedHTTP(task_url, (target.hostname,), timeout=30).request("POST", json.dumps(request).encode("utf-8"), {"Authorization": "Bearer " + credential, "Content-Type": "application/json", "Accept": "application/json"}, max_bytes=100000)
        if status != 200 or credential.encode() in raw:
            raise DelegationError("external agent returned an invalid response")
        response = json.loads(raw)
        if not isinstance(response, dict) or response.get("jsonrpc") != "2.0" or response.get("id") != request_id or "error" in response or not isinstance(response.get("result"), dict):
            raise DelegationError("external agent returned an invalid response")
        result = response["result"]
        # Return bounded untrusted JSON rather than inventing completion. A2A
        # may return a pending task; callers must not imply it has stopped.
        kind = result.get("kind")
        audit_warning = None
        try:
            store.event(audit_id, "external_delegation_response", json.dumps({"connection_id": ident, "result_kind": kind if kind in ("message", "task") else "unknown"}))
        except Exception:
            # Work has already been dispatched. Preserve the received result
            # and do not invite a duplicate submission if the audit disk fails.
            audit_warning = "The response was received, but its audit outcome could not be recorded."
        return {"result": result, "trust": "untrusted remote output", "limitations": "Remote permissions, cost and cancellation are not enforced by OMNI-X; dispatched work may continue.", "audit_warning": audit_warning}
    except (DelegationError, PinnedTransportError, OSError, ValueError, TypeError, PermissionError):
        try:
            store.event(audit_id, "external_delegation_uncertain", json.dumps({"connection_id": ident}))
        except Exception:
            pass
        raise DelegationError("external request failed; remote work may still be running") from None
