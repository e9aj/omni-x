"""Explicit, bounded A2A delegation to a user-managed external agent.

The remote runtime is a separate trust boundary. This client cannot enforce
its tools, spending, data retention or cancellation. A2A 0.3 JSON-RPC only.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from urllib.parse import urlsplit

from .a2a_discovery import _record, discover_agent_card
from .pinned_http import PinnedHTTP, PinnedTransportError
from .remote_byom import _slot
from .secrets import get_secret


class DelegationError(RuntimeError):
    pass


def _require_delegation_mode(settings_for) -> None:
    settings = settings_for()
    if settings.mode not in {"SMART", "PERFORMANCE"}:
        raise DelegationError("external delegation is unavailable in Strict Free or an unknown mode; remote spending cannot be verified")


def delegate(store, ident: str, task_url: str, prompt: str, settings_for, approve) -> dict:
    """Make one approved message/send request; do not poll or retry remote work."""
    record = _record(store, ident)
    if record.get("execution_policy", "strict-free") != "external-delegation" or "delegate" not in record.get("permissions", []):
        raise DelegationError("external delegation is not enabled for this connection")
    _require_delegation_mode(settings_for)
    if record.get("auth") != "bearer":
        raise DelegationError("external delegation requires a scoped bearer credential")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        raise ValueError("prompt must contain 1 to 8000 characters")
    if not isinstance(task_url, str) or not 1 <= len(task_url) <= 2048 or any(ord(c) < 33 or ord(c) == 127 or c == "\\" for c in task_url):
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
    _require_delegation_mode(settings_for)
    if _record(store, ident) != record:
        raise DelegationError("connection changed after approval")
    credential = get_secret(_slot(record))
    if not credential or len(credential) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
        raise DelegationError("scoped agent credential unavailable")
    card_summary = discover_agent_card(store, ident, lambda _: True, lambda _: credential)
    if card_summary["protocol_version"] != "0.3.0":
        raise DelegationError("only A2A 0.3.0 JSON-RPC is supported")
    _require_delegation_mode(settings_for)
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
            if kind == "task":
                remote_id = result.get("id")
                if not isinstance(remote_id, str) or not 1 <= len(remote_id) <= 200 or any(ord(c) < 33 or ord(c) > 126 for c in remote_id):
                    raise ValueError("invalid remote task identifier")
                store.event(audit_id, "external_task_owned", _owned_task_detail(ident, task_url, remote_id))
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


def _owned_task_detail(ident: str, task_url: str, task_id: str) -> str:
    return json.dumps({"connection_id": ident, "endpoint_sha256": hashlib.sha256(task_url.encode()).hexdigest(),
                       "task_sha256": hashlib.sha256(task_id.encode()).hexdigest()}, sort_keys=True)


def task_operation(store, ident: str, task_url: str, task_id: str, action: str,
                   max_polls: int, settings_for, approve) -> dict:
    """Fetch or request cancellation of an A2A 0.3 task, with no background polling.

    Each operation has separate approval and a durable pre-dispatch audit.
    Cancellation is a request to an independent runtime, not proof it stopped.
    """
    record = _record(store, ident)
    if record.get("execution_policy", "strict-free") != "external-delegation" or "delegate" not in record.get("permissions", []) or record.get("auth") != "bearer":
        raise DelegationError("external delegation is not enabled for this connection")
    if action not in {"get", "cancel"}:
        raise ValueError("invalid task action")
    if not isinstance(max_polls, int) or isinstance(max_polls, bool) or not 1 <= max_polls <= 5 or (action == "cancel" and max_polls != 1):
        raise ValueError("invalid polling limit")
    if not isinstance(task_id, str) or not 1 <= len(task_id) <= 200 or any(ord(c) < 33 or ord(c) > 126 for c in task_id):
        raise ValueError("invalid remote task identifier")
    if not isinstance(task_url, str) or not 1 <= len(task_url) <= 2048 or any(ord(c) < 33 or ord(c) == 127 or c == "\\" for c in task_url):
        raise ValueError("invalid task endpoint")
    try:
        card, target = urlsplit(record["endpoint"]), urlsplit(task_url)
        same_origin = (target.scheme, target.hostname, target.port or 443) == (card.scheme, card.hostname, card.port or 443)
    except ValueError:
        raise ValueError("invalid task endpoint") from None
    if not same_origin or target.scheme != "https" or not target.hostname or target.username is not None or target.password is not None or target.query or target.fragment:
        raise DelegationError("task endpoint must be HTTPS on the registered agent origin")
    if not store.has_exact_event("external_task_owned", _owned_task_detail(ident, task_url, task_id)):
        raise DelegationError("remote task is not recorded as owned by this connection")
    if action == "get":
        _require_delegation_mode(settings_for)
    task_hash = hashlib.sha256(task_id.encode()).hexdigest()
    if not approve(f"{('Read status and results for' if action == 'get' else 'Request cancellation of')} remote task SHA-256 {task_hash} at {task_url}. "
                   f"At most {max_polls} request(s). The remote service may incur costs; cancellation is not guaranteed."):
        raise DelegationError("remote task operation denied")
    if action == "get":
        _require_delegation_mode(settings_for)
    if _record(store, ident) != record:
        raise DelegationError("connection changed after approval")
    credential = get_secret(_slot(record))
    if not credential or len(credential) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
        raise DelegationError("scoped agent credential unavailable")
    audit_id = "external-task:" + str(uuid.uuid4())
    store.event(audit_id, "external_task_requested", json.dumps({"connection_id": ident, "task_sha256": task_hash, "action": action, "max_polls": max_polls}))
    terminal = {"completed", "canceled", "failed", "rejected", "input-required", "auth-required"}
    last = None
    try:
        transport = PinnedHTTP(task_url, (target.hostname,), timeout=5)
        for attempt in range(max_polls):
            if _record(store, ident) != record:
                raise DelegationError("connection changed before request")
            if action == "get":
                _require_delegation_mode(settings_for)
            request_id = str(uuid.uuid4())
            params = {"id": task_id}
            if action == "get":
                params["historyLength"] = 1
            request = {"jsonrpc": "2.0", "id": request_id, "method": "tasks/" + action, "params": params}
            status, raw = transport.request("POST", json.dumps(request).encode(), {"Authorization": "Bearer " + credential, "Content-Type": "application/json", "Accept": "application/json"}, max_bytes=100000)
            if status != 200 or credential.encode() in raw:
                raise DelegationError("invalid remote task response")
            response = json.loads(raw)
            if not isinstance(response, dict) or response.get("jsonrpc") != "2.0" or response.get("id") != request_id or "error" in response or not isinstance(response.get("result"), dict):
                raise DelegationError("invalid remote task response")
            last = response["result"]
            if last.get("id") != task_id or last.get("kind") != "task" or not isinstance(last.get("status"), dict):
                raise DelegationError("invalid remote task response")
            state = last["status"].get("state")
            if not isinstance(state, str) or state not in terminal | {"submitted", "working", "unknown"}:
                raise DelegationError("invalid remote task response")
            if action == "cancel" or state in terminal:
                break
            if attempt + 1 < max_polls:
                time.sleep(0.25)
        warning = None
        try:
            store.event(audit_id, "external_task_response", json.dumps({"connection_id": ident, "action": action, "state": last["status"]["state"], "requests": attempt + 1}))
        except Exception:
            warning = "The response was received, but its audit outcome could not be recorded."
        return {"result": last, "requests": attempt + 1, "trust": "untrusted remote output", "limitations": "Remote costs and cancellation are not enforced by OMNI-X.", "audit_warning": warning}
    except (DelegationError, PinnedTransportError, OSError, ValueError, TypeError, PermissionError):
        try:
            store.event(audit_id, "external_task_uncertain", json.dumps({"connection_id": ident, "action": action}))
        except Exception:
            pass
        raise DelegationError("remote task operation failed; cancellation or remote work may still be in progress") from None
