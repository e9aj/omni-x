"""Headless OpenRouter PKCE exchange; no browser or callback server required."""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import secrets
from urllib.parse import urlencode


class OAuthError(RuntimeError):
    """An authorisation exchange failed without exposing upstream content."""


def new_authorisation() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    query = urlencode({"code_challenge": challenge, "code_challenge_method": "S256", "key_label": "OMNI-X"})
    return verifier, "https://openrouter.ai/auth?" + query


def exchange_code(code: str, verifier: str) -> str:
    """Exchange a one-time code via the fixed official origin, without redirects."""
    if not isinstance(code, str) or not 1 <= len(code) <= 2048 or any(ord(c) < 33 or ord(c) > 126 for c in code):
        raise OAuthError("Invalid authorisation code")
    if not isinstance(verifier, str) or not 43 <= len(verifier) <= 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~" for c in verifier):
        raise OAuthError("Invalid authorisation verifier")
    payload = json.dumps({"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}).encode("utf-8")
    connection = http.client.HTTPSConnection("openrouter.ai", timeout=10)
    try:
        connection.request("POST", "/api/v1/auth/keys", body=payload, headers={"Content-Type": "application/json", "Accept": "application/json", "Connection": "close"})
        response = connection.getresponse()
        if response.status != 200:
            raise OAuthError("OpenRouter authorisation exchange failed")
        raw = response.read(65537)
        if len(raw) > 65536:
            raise OAuthError("OpenRouter authorisation response exceeded the limit")
        result = json.loads(raw)
        key = result.get("key") if isinstance(result, dict) else None
        if not isinstance(key, str) or not 1 <= len(key) <= 8192 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise OAuthError("OpenRouter authorisation response was invalid")
        return key
    except OAuthError:
        raise
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        raise OAuthError("OpenRouter authorisation exchange failed") from None
    finally:
        connection.close()
