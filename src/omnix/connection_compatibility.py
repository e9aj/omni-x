"""Local-only transport compatibility review for registered connections.

The result describes prerequisites for requesting approval. It never reads
credentials, resolves hosts, contacts a service or grants execution authority.
"""
from __future__ import annotations

import ipaddress
import math
from urllib.parse import urlsplit

from . import a2a_discovery, local_byom, remote_byom


def _pinned_endpoint_supported(endpoint: str) -> bool:
    """Check only literal URL restrictions. DNS and address checks remain deferred."""
    if not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 2048 or any(
            ord(char) < 33 or ord(char) == 127 or char == "\\" for char in endpoint):
        return False
    try:
        parts = urlsplit(endpoint)
        host, port = parts.hostname, parts.port
        if (parts.scheme not in {"http", "https"} or not host or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment
                or port is not None and not 1 <= port <= 65535):
            return False
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        return ((parts.scheme != "http" or address is not None and address.is_loopback)
                and (address is None or address.is_loopback or address.is_global))
    except ValueError:
        return False


def connection_compatibility(store, ident: str, settings) -> dict:
    if not isinstance(ident, str) or not 1 <= len(ident) <= 64 or any(c not in "0123456789abcdef-" for c in ident):
        raise ValueError("invalid connection identifier")
    item = next((row for row in store.custom_connections() if row.get("id") == ident), None)
    if not item:
        raise ValueError("connection unavailable")
    operations = {}

    def result(operation, state, reason):
        operations[operation] = {"state": state, "reason": reason}

    if item.get("revoked"):
        for operation in ("discover", "infer", "delegate"):
            result(operation, "blocked", "revoked")
    elif item.get("kind") == "model" and item.get("protocol") == "openai-compatible":
        result("delegate", "unsupported", "model_connection")
        scheme = urlsplit(item.get("endpoint", "")).scheme
        for operation, permission in (("discover", "discover"), ("infer", "inference")):
            if permission not in item.get("permissions", []):
                result(operation, "blocked", "permission_missing")
                continue
            if operation == "infer" and item.get("execution_policy") == "discovery-only":
                result(operation, "blocked", "discovery_only")
                continue
            try:
                if scheme == "http":
                    local_byom._connection(store, ident, permission)
                else:
                    remote_byom.connection(store, ident, permission)
            except (ValueError, local_byom.LocalModelError, remote_byom.RemoteModelError):
                result(operation, "unsupported", "transport_configuration")
                continue
            if scheme != "http" and not _pinned_endpoint_supported(item["endpoint"]):
                result(operation, "unsupported", "transport_configuration")
                continue
            if operation == "infer" and scheme != "http":
                if item.get("execution_policy", "strict-free") != "managed":
                    result(operation, "blocked", "managed_policy_required")
                    continue
                limit = settings.max_cost_usd
                if (settings.mode not in {"SMART", "PERFORMANCE"} or settings.allow_paid is not True
                        or isinstance(limit, bool) or not isinstance(limit, (int, float))
                        or not math.isfinite(limit) or limit <= 0):
                    result(operation, "blocked", "paid_mode_required")
                    continue
            result(operation, "approval_required", "local_prerequisites_met")
    elif item.get("kind") == "agent" and item.get("protocol") == "a2a":
        result("infer", "unsupported", "agent_connection")
        try:
            a2a_discovery._record(store, ident)
            if not _pinned_endpoint_supported(item["endpoint"]):
                raise a2a_discovery.AgentDiscoveryError("unsupported endpoint")
        except (ValueError, a2a_discovery.AgentDiscoveryError):
            reason = "permission_missing" if "discover" not in item.get("permissions", []) else "transport_configuration"
            result("discover", "blocked", reason)
            result("delegate", "blocked", reason)
        else:
            result("discover", "approval_required", "local_prerequisites_met")
            if item.get("execution_policy", "strict-free") != "external-delegation":
                result("delegate", "blocked", "delegation_policy_required")
            elif "delegate" not in item.get("permissions", []):
                result("delegate", "blocked", "permission_missing")
            elif item.get("auth") != "bearer" or urlsplit(item["endpoint"]).scheme != "https":
                result("delegate", "unsupported", "bearer_https_required")
            elif settings.mode not in {"SMART", "PERFORMANCE"}:
                result("delegate", "blocked", "nonfree_mode_required")
            else:
                result("delegate", "approval_required", "local_prerequisites_met")
    else:
        for operation in ("discover", "infer", "delegate"):
            result(operation, "unsupported", "protocol_unsupported")
    return {"connection_id": ident, "operations": operations, "credential_checked": False,
            "remote_verified": False, "approval_granted": False}
