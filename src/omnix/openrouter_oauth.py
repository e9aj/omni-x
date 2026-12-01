"""Headless OpenRouter PKCE exchange; no browser or callback server required."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
import time
from urllib.parse import urlencode
import uuid

from .pinned_http import PinnedHTTP, PinnedTransportError
from .secrets import delete_secret, has_secret, set_secret

OPENROUTER_SECRET = "OPENROUTER_API_KEY"


class OAuthError(RuntimeError):
    """An authorisation exchange failed without exposing upstream content."""


class OpenRouterOAuthManager:
    """Short-lived PKCE state and secure local key lifecycle for desktop clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, float]] = {}

    def status(self) -> dict[str, object]:
        local = has_secret(OPENROUTER_SECRET)
        environment = bool(os.environ.get(OPENROUTER_SECRET))
        return {
            "credential_state": "connected" if local else "environment" if environment else "not_connected",
            "local_credential_present": local,
            "environment_credential_present": environment,
            "inference_eligibility": "unknown",
        }

    def start(self, *, replace_existing: bool = False) -> dict[str, object]:
        local = has_secret(OPENROUTER_SECRET)
        environment = bool(os.environ.get(OPENROUTER_SECRET))
        if (local or environment) and not replace_existing:
            raise OAuthError("An OpenRouter credential is already configured; confirm replacement before switching accounts")
        verifier, url = new_authorisation()
        flow_id = uuid.uuid4().hex
        expires_at = time.time() + 600
        with self._lock:
            now = time.time()
            self._pending = {key: value for key, value in self._pending.items() if value[1] > now}
            if len(self._pending) >= 8:
                raise OAuthError("Too many OpenRouter sign-in attempts are active")
            self._pending[flow_id] = (verifier, expires_at)
        return {"flow_id": flow_id, "authorization_url": url, "expires_at": expires_at}

    def cancel(self, flow_id: str) -> bool:
        with self._lock:
            return self._pending.pop(flow_id, None) is not None

    def complete(self, flow_id: str, code: str) -> dict[str, object]:
        if not isinstance(flow_id, str) or not 1 <= len(flow_id) <= 128 or any(not char.isascii() or not char.isalnum() for char in flow_id):
            raise OAuthError("Invalid OpenRouter sign-in attempt")
        with self._lock:
            pending = self._pending.pop(flow_id, None)
        if not pending or pending[1] <= time.time():
            raise OAuthError("OpenRouter sign-in expired or was already used; start again")
        key = exchange_code(code, pending[0])
        try:
            set_secret(OPENROUTER_SECRET, key)
        except Exception:
            raise OAuthError("The new key could not be stored securely; revoke it in OpenRouter before retrying") from None
        return {"connected": True, "inference_eligibility": "unknown", "billing": "OpenRouter API account; paid use is controlled separately"}

    def disconnect(self) -> dict[str, object]:
        removed = delete_secret(OPENROUTER_SECRET)
        environment = bool(os.environ.get(OPENROUTER_SECRET))
        return {
            "local_credential_removed": removed,
            "environment_credential_remains": environment,
            "remote_revoked": False,
        }


def new_authorisation() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    query = urlencode({"code_challenge": challenge, "code_challenge_method": "S256", "key_label": "OMNI-X"})
    return verifier, "https://openrouter.ai/auth?" + query


def exchange_code(code: str, verifier: str) -> str:
    """Exchange a one-time code through pinned HTTPS to the official origin."""
    if not isinstance(code, str) or not 1 <= len(code) <= 2048 or any(ord(c) < 33 or ord(c) > 126 for c in code):
        raise OAuthError("Invalid authorisation code")
    if not isinstance(verifier, str) or not 43 <= len(verifier) <= 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~" for c in verifier):
        raise OAuthError("Invalid authorisation verifier")
    payload = json.dumps({"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}).encode("utf-8")
    try:
        transport = PinnedHTTP(
            "https://openrouter.ai/api/v1/auth/keys",
            allowed_hosts=("openrouter.ai",),
            timeout=10,
        )
        status, raw = transport.request(
            "POST",
            body=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            max_bytes=65536,
        )
        if status != 200:
            raise OAuthError("OpenRouter authorisation exchange failed")
        result = json.loads(raw)
        key = result.get("key") if isinstance(result, dict) else None
        if not isinstance(key, str) or not 1 <= len(key) <= 8192 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise OAuthError("OpenRouter authorisation response was invalid")
        return key
    except OAuthError:
        raise
    except (PinnedTransportError, OSError, ValueError, UnicodeError):
        raise OAuthError("OpenRouter authorisation exchange failed") from None
