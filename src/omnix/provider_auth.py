"""Explicit, read-only credential checks against fixed provider origins."""
from __future__ import annotations

import http.client
import json

from .providers import PROVIDERS
from .secrets import get_secret
import os


class CredentialCheckError(RuntimeError):
    """A provider check failed without exposing the upstream response."""


def verify_credential(provider: str) -> None:
    """Check model-list access; this does not validate inference or billing.

    Network access is deliberately limited to these official HTTPS endpoints.
    Redirects and proxy environment variables are not followed. The caller is
    responsible for obtaining explicit consent before this sends a credential.
    """
    endpoints = {
        "openai": ("api.openai.com", "/v1/models"),
        "nvidia": ("integrate.api.nvidia.com", "/v1/models"),
        "anthropic": ("api.anthropic.com", "/v1/models?limit=1"),
    }
    if provider not in endpoints:
        raise CredentialCheckError("Credential verification is unavailable for this provider")
    key_name = PROVIDERS[provider].key_name
    credential = get_secret(key_name) or os.environ.get(key_name)
    if not credential:
        raise CredentialCheckError("No credential configured")
    if len(credential) > 8192 or any(ord(c) < 33 or ord(c) > 126 for c in credential):
        raise CredentialCheckError("Configured credential has an invalid format")
    host, path = endpoints[provider]
    headers = {"Accept": "application/json", "Connection": "close"}
    if provider == "anthropic":
        headers.update({"x-api-key": credential, "anthropic-version": "2023-06-01"})
    else:
        headers["Authorization"] = "Bearer " + credential
    connection = http.client.HTTPSConnection(host, timeout=5)
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            raise CredentialCheckError("Provider did not accept the credential check")
        body = response.read(65537)
        if len(body) > 65536:
            raise CredentialCheckError("Provider response exceeded the check limit")
        parsed = json.loads(body)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("data"), list):
            raise CredentialCheckError("Provider returned an invalid check response")
    except CredentialCheckError:
        raise
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        raise CredentialCheckError("Provider credential check failed") from None
    finally:
        connection.close()
