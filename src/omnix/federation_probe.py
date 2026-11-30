"""Explicit, read-only capability discovery for local agent gateways.

This module does not delegate tasks or provide tool access. Gateway credentials
may have operator-level authority; callers must obtain explicit approval and
must never pass the credential to a model or persist it in frontend storage.
"""
from __future__ import annotations

import http.client
import json
import unicodedata
from collections.abc import Callable


class FederationProbeError(RuntimeError):
    """The local gateway could not be checked safely."""


def discover_local_agents(*, kind: str, port: int, credential: str, approve: Callable[[str], bool]) -> list[str]:
    """Read advertised model identifiers from an approved loopback gateway.

    Only numeric IPv4 loopback is supported: no DNS, proxy, redirects or remote
    hosts. No upstream error body or credential is returned to the caller.
    """
    if kind not in {"openclaw", "hermes"}:
        raise ValueError("unsupported gateway kind")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("invalid gateway port")
    if not isinstance(credential, str) or not 1 <= len(credential) <= 4096 or any(c in credential for c in "\r\n"):
        raise ValueError("invalid gateway credential")
    if not approve(f"Read advertised agents from local {kind} gateway on port {port}"):
        raise PermissionError("gateway discovery requires explicit approval")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/v1/models", headers={"Authorization": "Bearer " + credential, "Accept": "application/json", "Connection": "close"})
        response = connection.getresponse()
        if response.status != 200:
            raise FederationProbeError("gateway discovery failed")
        raw = response.read(65537)
        if len(raw) > 65536:
            raise FederationProbeError("gateway discovery response too large")
        data = json.loads(raw)
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list) or len(rows) > 200:
            raise FederationProbeError("invalid gateway discovery response")
        identifiers = []
        for row in rows:
            ident = row.get("id") if isinstance(row, dict) else None
            if (not isinstance(ident, str) or not 1 <= len(ident) <= 200
                    or any(unicodedata.category(c).startswith("C") or unicodedata.category(c) in {"Zl", "Zp"} for c in ident)
                    or credential in ident):
                raise FederationProbeError("invalid gateway discovery response")
            identifiers.append(ident)
        return identifiers
    except FederationProbeError:
        raise
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        # Transport exceptions can contain request headers; suppress chaining.
        raise FederationProbeError("gateway discovery failed") from None
    finally:
        connection.close()
