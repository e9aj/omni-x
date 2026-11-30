"""Approved A2A Agent Card discovery; never delegates or trusts card URLs.

The remote agent's advertised capabilities are self-reported, not evidence
that OMNI-X can enforce remote tool permissions, costs, or cancellation.
"""
from __future__ import annotations

import json
import unicodedata
from urllib.parse import urlsplit

from .pinned_http import PinnedHTTP, PinnedTransportError
from .remote_byom import _slot
from .secrets import get_secret, set_secret


class AgentDiscoveryError(RuntimeError):
    """A card could not be obtained without disclosing remote data."""


def _record(store, ident: str) -> dict:
    if not isinstance(ident, str) or not ident or len(ident) > 64 or any(c not in "0123456789abcdef-" for c in ident):
        raise ValueError("invalid connection identifier")
    record = next((row for row in store.custom_connections() if row.get("id") == ident), None)
    if not record or record.get("revoked") or record.get("kind") != "agent" or record.get("protocol") != "a2a" or "discover" not in record.get("permissions", []):
        raise AgentDiscoveryError("A2A discovery is unavailable for this connection")
    if record.get("auth") not in {"none", "bearer"}:
        raise AgentDiscoveryError("A2A authentication type is unavailable")
    endpoint = urlsplit(record["endpoint"])
    # Recorded URL is the explicitly selected Agent Card URL, not a server
    # supplied URL. Sending bearer credentials over HTTP is never permitted.
    if record["auth"] == "bearer" and endpoint.scheme != "https":
        raise AgentDiscoveryError("A2A bearer credentials require HTTPS")
    return record


def connection_for_binding(store, ident: str) -> dict:
    """Resolve the exact active HTTPS Agent Card record for a bearer secret."""
    record = _record(store, ident)
    if record["auth"] != "bearer":
        raise AgentDiscoveryError("A2A bearer authentication is required for credential binding")
    return record


def bind_credential(store, ident: str, credential: str) -> None:
    record = connection_for_binding(store, ident)
    if not isinstance(credential, str) or not 1 <= len(credential) <= 4096 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
        raise ValueError("invalid connection credential")
    # The secret slot includes the connection ID, exact URL and auth scheme;
    # a later endpoint change cannot cause this secret to follow it.
    set_secret(_slot(record), credential)


def discover_registered_agent(store, ident: str, approve) -> dict:
    return discover_agent_card(store, ident, approve, lambda record: get_secret(_slot(record)))


def discover_agent_card(store, ident: str, approve, credential_for) -> dict:
    """Return a small untrusted summary after a user-approved pinned GET.

    ``credential_for`` resolves a secret bound to this exact immutable record.
    No redirect, task call, user content, or card-supplied endpoint is followed.
    """
    record = _record(store, ident)
    endpoint = record["endpoint"]
    host = urlsplit(endpoint).hostname
    if not host:
        raise AgentDiscoveryError("invalid A2A endpoint")
    if not approve(f"Discover the untrusted A2A Agent Card for {record['name']} at {endpoint}; this contacts the selected service"):
        raise AgentDiscoveryError("A2A discovery denied")
    if _record(store, ident) != record:
        raise AgentDiscoveryError("connection changed after approval")
    credential = None
    headers = {"Accept": "application/json"}
    if record["auth"] == "bearer":
        credential = credential_for(record)
        if not isinstance(credential, str) or not 1 <= len(credential) <= 4096 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
            raise AgentDiscoveryError("A2A credential unavailable or invalid")
        headers["Authorization"] = "Bearer " + credential
    if _record(store, ident) != record:
        raise AgentDiscoveryError("connection changed after approval")
    try:
        transport = PinnedHTTP(endpoint, (host,), timeout=5)
        status, raw = transport.request("GET", headers=headers, max_bytes=65536)
        if status != 200:
            raise AgentDiscoveryError("A2A discovery failed")
        card = json.loads(raw)
    except (PinnedTransportError, OSError, ValueError, TypeError, PermissionError):
        raise AgentDiscoveryError("A2A discovery failed") from None
    if not isinstance(card, dict):
        raise AgentDiscoveryError("invalid A2A Agent Card")
    def safe_text(value, limit):
        if not isinstance(value, str) or not 1 <= len(value) <= limit or any(unicodedata.category(c).startswith("C") or unicodedata.category(c) in {"Zl", "Zp"} for c in value) or (credential and credential in value):
            raise AgentDiscoveryError("invalid A2A Agent Card")
        return value
    name = safe_text(card.get("name"), 200)
    version = safe_text(card.get("protocolVersion", "0.3.0"), 40)
    skills = card.get("skills", [])
    if not isinstance(skills, list) or len(skills) > 100:
        raise AgentDiscoveryError("invalid A2A Agent Card")
    skill_ids = [safe_text(item.get("id"), 100) if isinstance(item, dict) else safe_text(None, 100) for item in skills]
    capabilities = card.get("capabilities", {})
    if not isinstance(capabilities, dict):
        raise AgentDiscoveryError("invalid A2A Agent Card")
    flags = {key: capabilities.get(key, False) for key in ("streaming", "pushNotifications", "stateTransitionHistory")}
    if any(type(value) is not bool for value in flags.values()):
        raise AgentDiscoveryError("invalid A2A Agent Card")
    return {"name": name, "protocol_version": version, "skills": skill_ids, "capabilities": flags,
            "trust": "unverified self-reported capabilities", "task_delegation": "unavailable"}
