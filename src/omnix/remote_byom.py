"""Scoped credentials and approved read-only discovery for remote model endpoints.

Remote inference is deliberately unavailable: a server's self-declared price is
not evidence sufficient to enforce OMNI-X's free-only or spending policies.
"""
from __future__ import annotations

import hashlib
import json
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
