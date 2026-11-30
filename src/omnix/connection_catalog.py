"""Validation for inert, user-declared external connection metadata.

This catalogue neither connects nor stores credentials, and declarations are not
an authorisation to transfer data or execute work. URL validation here is not a
network or SSRF policy; any future transport must apply its own policy.
"""
from __future__ import annotations

from urllib.parse import urlsplit


def validate_connection(value: object) -> tuple[str, dict]:
    required = {"name", "kind", "protocol", "endpoint", "auth", "billing", "permissions"}
    if not isinstance(value, dict) or not required <= set(value) or set(value) - required - {"execution_policy"}:
        raise ValueError("invalid connection fields")
    name = value["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 100 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("invalid connection name")
    if value["kind"] not in ("model", "agent") or value["protocol"] not in ("openai-compatible", "mcp", "a2a", "rest", "webhook"):
        raise ValueError("invalid connection kind or protocol")
    if value["auth"] not in ("none", "bearer", "api-key", "oauth2") or value["billing"] not in ("unknown", "free", "subscription", "api"):
        raise ValueError("invalid connection authentication or billing")
    policy = value.get("execution_policy", "strict-free")
    if policy not in ("strict-free", "managed", "external-delegation", "discovery-only"):
        raise ValueError("invalid connection execution policy")
    if (policy == "managed" and value["kind"] != "model") or (policy == "external-delegation" and value["kind"] != "agent"):
        raise ValueError("execution policy is incompatible with connection kind")
    permissions = value["permissions"]
    if not isinstance(permissions, list) or len(permissions) > 3 or any(not isinstance(p, str) or p not in ("discover", "inference", "delegate") for p in permissions) or len(set(permissions)) != len(permissions):
        raise ValueError("invalid requested permissions")
    endpoint = value["endpoint"]
    if not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 2048 or any(ord(c) < 33 or ord(c) == 127 or c == "\\" for c in endpoint):
        raise ValueError("invalid endpoint")
    try:
        parts = urlsplit(endpoint)
        host, port = parts.hostname, parts.port
    except ValueError as exc:
        raise ValueError("invalid endpoint") from exc
    if parts.scheme not in ("https", "http") or not host or parts.username is not None or parts.password is not None or parts.query or parts.fragment or (port is not None and not 1 <= port <= 65535):
        raise ValueError("endpoint must not contain credentials, query or fragment")
    if parts.scheme == "http" and host not in ("127.0.0.1", "::1"):
        raise ValueError("unencrypted endpoints require numeric loopback")
    metadata = {key: value[key] for key in ("kind", "protocol", "endpoint", "auth", "billing", "permissions")}
    metadata["execution_policy"] = policy
    return name.strip(), metadata
