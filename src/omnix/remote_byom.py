"""Scoped credentials and explicitly approved remote model requests."""
from __future__ import annotations

import hashlib
import json
import math
import uuid
from urllib.parse import urlsplit

from .pinned_http import PinnedHTTP, PinnedTransportError
from .secrets import delete_secret, get_secret, set_secret


class RemoteModelError(RuntimeError):
    pass


def connection(store, ident: str, permission: str | None = None) -> dict:
    if not isinstance(ident, str) or not ident or len(ident) > 64 or any(c not in "0123456789abcdef-" for c in ident):
        raise ValueError("invalid connection identifier")
    item = next((row for row in store.custom_connections() if row["id"] == ident), None)
    if not item or item.get("revoked"):
        raise RemoteModelError("connection unavailable or revoked")
    try:
        url = urlsplit(item["endpoint"])
        port = url.port
    except (KeyError, ValueError):
        raise RemoteModelError("invalid connection endpoint") from None
    if (item.get("kind") != "model" or item.get("protocol") != "openai-compatible" or
            item.get("auth") not in {"bearer", "api-key"} or url.scheme != "https" or
            not url.hostname or url.username is not None or url.password is not None or url.query or url.fragment or
            url.path.rstrip("/") != "/v1" or (port is not None and not 1 <= port <= 65535) or
            (permission is not None and permission not in item.get("permissions", []))):
        raise RemoteModelError("only permitted HTTPS OpenAI-compatible connections with scoped API credentials are supported")
    return item


def _slot(item: dict) -> str:
    # Bind the credential to the immutable record, exact endpoint and auth type.
    scope = json.dumps([item["id"], item["endpoint"], item["auth"]], separators=(",", ":"), ensure_ascii=True)
    return "OMNIX_CONNECTION_" + hashlib.sha256(scope.encode("ascii")).hexdigest()


def bind(store, ident: str, credential: str) -> None:
    item = connection(store, ident)
    if not isinstance(credential, str) or not 1 <= len(credential) <= 8192 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
        raise ValueError("invalid connection credential")
    set_secret(_slot(item), credential)


def disconnect(store, ident: str) -> bool:
    # Revoked records remain addressable for local credential cleanup.
    item = next((row for row in store.custom_connections() if row["id"] == ident), None)
    if not item:
        raise RemoteModelError("connection unavailable")
    return delete_secret(_slot(item))


def readiness(store, ident: str, settings) -> dict:
    """Report local gates only; never contact a provider or return a secret."""
    item = connection(store, ident)
    credential_present = bool(get_secret(_slot(item)))
    paid_setting = (settings.allow_paid is True and not isinstance(settings.max_cost_usd, bool)
                    and isinstance(settings.max_cost_usd, (int, float))
                    and math.isfinite(settings.max_cost_usd) and settings.max_cost_usd > 0)
    return {
        "connection_id": ident,
        "discovery_permission": "discover" in item.get("permissions", []),
        "inference_permission": "inference" in item.get("permissions", []),
        "managed_policy": item.get("execution_policy", "strict-free") == "managed",
        "nonfree_mode": settings.mode in {"SMART", "PERFORMANCE"},
        "paid_setting_enabled": paid_setting,
        "credential_present": credential_present,
        "remote_verified": False,
    }


def health(store, ident: str, approve) -> dict:
    item = connection(store, ident, "discover")
    endpoint = item["endpoint"]
    host = urlsplit(endpoint).hostname
    if not approve(f"Send this connection's credential to {endpoint}/models to discover model identifiers. The remote service and its billing are unverified."):
        raise RemoteModelError("remote model discovery denied")
    if connection(store, ident, "discover") != item:
        raise RemoteModelError("connection changed after approval")
    credential = get_secret(_slot(item))
    if not credential:
        raise RemoteModelError("connection credential unavailable")
    headers = {"Accept": "application/json"}
    headers["Authorization" if item["auth"] == "bearer" else "X-API-Key"] = ("Bearer " if item["auth"] == "bearer" else "") + credential
    try:
        transport = PinnedHTTP(endpoint.rstrip("/") + "/models", (host,), timeout=5)
        # Revocation is checked immediately before dispatch. In-flight requests
        # and DNS resolution performed by the transport cannot be recalled.
        if connection(store, ident, "discover") != item:
            raise RemoteModelError("connection changed after approval")
        status, raw = transport.request("GET", headers=headers, max_bytes=65536)
        if status != 200:
            raise RemoteModelError("remote model discovery failed")
        value = json.loads(raw)
        rows = value.get("data") if isinstance(value, dict) else None
        if not isinstance(rows, list) or len(rows) > 200:
            raise RemoteModelError("invalid remote model list")
        models = []
        for row in rows:
            name = row.get("id") if isinstance(row, dict) else None
            if not isinstance(name, str) or not 1 <= len(name) <= 200 or credential in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
                raise RemoteModelError("invalid remote model list")
            models.append(name)
        return {"models": models, "billing": "unverified; remote inference is disabled"}
    except RemoteModelError:
        raise
    except (PinnedTransportError, PermissionError, ValueError, UnicodeError, TypeError):
        raise RemoteModelError("remote model discovery failed") from None


def infer(store, ident: str, model: str, prompt: str, approve, settings_for_request, audit) -> dict:
    """Run one tool-free managed request after explicit, per-request consent.

    A remote provider's pricing and actual output cannot be bounded by this
    client. Strict-free and discovery-only policies therefore never execute.
    ``settings_for_request`` and ``audit`` must be supplied by the authoritative runtime,
    not by request payloads.
    """
    item = connection(store, ident, "inference")
    if item.get("execution_policy", "strict-free") != "managed":
        raise RemoteModelError("remote inference requires Managed connection policy")
    def check_settings():
        settings = settings_for_request()
        limit = settings.max_cost_usd
        if settings.mode not in {"SMART", "PERFORMANCE"} or settings.allow_paid is not True or isinstance(limit, bool) or not isinstance(limit, (float, int)) or not math.isfinite(limit) or limit <= 0:
            raise RemoteModelError("remote inference requires paid access and a positive configured cost setting")
    check_settings()
    if not isinstance(model, str) or not 1 <= len(model) <= 200 or any(ord(c) < 33 or ord(c) == 127 for c in model):
        raise ValueError("invalid model identifier")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        raise ValueError("prompt must contain 1 to 8000 characters")
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    endpoint = item["endpoint"]
    if not approve(f"Send prompt (SHA-256 {digest}, {len(prompt)} characters) to {endpoint}, model {model}. "
                   "This managed request may incur remote charges. OMNI-X cannot enforce the provider's actual "
                   "spending or cancellation; output is requested at most 256 tokens. No tools are sent."):
        raise RemoteModelError("remote model inference denied")
    if connection(store, ident, "inference") != item:
        raise RemoteModelError("connection changed after approval")
    check_settings()
    credential = get_secret(_slot(item))
    if not credential:
        raise RemoteModelError("connection credential unavailable")
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    headers["Authorization" if item["auth"] == "bearer" else "X-API-Key"] = ("Bearer " if item["auth"] == "bearer" else "") + credential
    try:
        transport = PinnedHTTP(endpoint.rstrip("/") + "/chat/completions", (urlsplit(endpoint).hostname,), timeout=15)
    except (PinnedTransportError, PermissionError, ValueError, UnicodeError, TypeError):
        raise RemoteModelError("remote model request could not be prepared") from None
    if connection(store, ident, "inference") != item:
        raise RemoteModelError("connection changed after approval")
    check_settings()
    # A durable pre-dispatch audit is required; payload and credentials never
    # appear in audit entries. Correlate outcomes with a random request ID.
    attempt_id = uuid.uuid4().hex
    try:
        audit("remote_model_approved", f"request={attempt_id}; managed tool-free; requested output maximum 256")
    except Exception:
        raise RemoteModelError("Audit unavailable; remote request was not sent") from None
    if connection(store, ident, "inference") != item:
        raise RemoteModelError("connection changed after approval")
    check_settings()
    try:
        payload = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 256, "stream": False}, ensure_ascii=False).encode("utf-8")
        status, raw = transport.request("POST", body=payload, headers=headers, max_bytes=1_000_000)
        if status != 200:
            raise RemoteModelError("remote model request failed")
        response = json.loads(raw)
        choices = response.get("choices") if isinstance(response, dict) else None
        message = choices[0].get("message") if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict) else None
        answer = message.get("content") if isinstance(message, dict) else None
        if not isinstance(answer, str) or len(answer) > 100_000 or credential in answer or message.get("tool_calls"):
            raise RemoteModelError("invalid remote model response")
        usage = response.get("usage")
        if not isinstance(usage, dict):
            usage = None
        else:
            usage = {key: usage[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens") if type(usage.get(key)) is int and 0 <= usage[key] <= 1_000_000_000}
    except Exception:
        try:
            audit("remote_model_outcome_uncertain", f"request={attempt_id}; remote request may have executed")
        except Exception:
            raise RemoteModelError("Remote request may have executed and its outcome could not be audited; do not retry automatically") from None
        raise RemoteModelError("Remote request may have executed; outcome is uncertain. Do not retry automatically") from None
    try:
        audit("remote_model_completed", f"request={attempt_id}; provider response accepted")
    except Exception:
        raise RemoteModelError("Remote request completed but its outcome could not be audited; do not retry automatically") from None
    return {"answer": answer, "model": model, "usage": usage,
            "notice": "Remote usage and spending are not independently enforced; cancellation cannot recall a dispatched request."}
