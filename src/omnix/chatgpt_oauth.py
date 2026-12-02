"""OpenAI Sign in with ChatGPT for open-source local clients.

This module implements the documented public-client loopback/PKCE flow. It
stores credentials only after validating a signed ID token. Identity sign-in
and plan-inference permission are separate; possessing inference scope does
not permit routing around OMNI-X's FREE or spending controls.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from .config import data_dir
from .pinned_http import PinnedHTTP, PinnedTransportError
from .secrets import delete_secret, get_secret, set_secret
from .worker_lock import WorkerLock

AUTH_HOST = "auth.openai.com"
ISSUER = "https://auth.openai.com"
AUTH_PATH = "/api/accounts/authorize"
TOKEN_PATH = "/api/accounts/oauth/token"
DISCOVERY_PATH = "/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
ACCOUNT_INDEX = "chatgpt_oauth_accounts_v1"
HOST_ID_NAME = "chatgpt_oauth_host_id_v1"
ACTIVE_ACCOUNT_NAME = "chatgpt_oauth_active_account_v1"
MAX_RESPONSE = 128 * 1024


@contextmanager
def _process_lock(name: str, *, timeout: float = 5.0):
    """Serialize OAuth store changes across OMNI-X backend processes."""
    lock_name = "chatgpt-oauth-" + hashlib.sha256(name.encode("ascii")).hexdigest()
    lock = WorkerLock(data_dir() / lock_name)
    deadline = time.monotonic() + timeout
    try:
        while not lock.acquire():
            if time.monotonic() >= deadline:
                raise ChatGPTAuthError("This ChatGPT account is being updated elsewhere; try again shortly")
            time.sleep(0.05)
        yield
    finally:
        lock.close()


def _process_account_lock(client_id: str, *, timeout: float = 5.0):
    """Serialize rotating refresh-token use for one account across processes."""
    return _process_lock("account:" + client_id, timeout=timeout)


def _process_index_lock():
    """Protect read-modify-write updates to the shared credential index."""
    return _process_lock("index")


class ChatGPTAuthError(RuntimeError):
    """A safe OAuth error without upstream bodies or token values."""

    def __init__(self, message: str, *, oauth_code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.oauth_code = oauth_code
        self.retryable = retryable


def _valid_client_id(value: str) -> bool:
    return isinstance(value, str) and value.startswith("oaiapp_") and 8 <= len(value) <= 256 and all(char.isascii() and (char.isalnum() or char in "_-") for char in value)


class _LoopbackServer(ThreadingHTTPServer):
    daemon_threads = True
    _request_slots = threading.BoundedSemaphore(4)

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(5)
        return request, address

    def process_request(self, request, client_address):
        if not self._request_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


@dataclass
class _Pending:
    flow_id: str
    state: str
    nonce: str
    verifier: str
    redirect_uri: str
    requested_client_id: str
    host_id: str
    request_plan: bool
    expected_subject: str | None = None
    status: str = "waiting"
    message: str = "Waiting for authorisation in the browser."
    account: dict | None = None
    server: ThreadingHTTPServer | None = field(default=None, repr=False)
    thread: threading.Thread | None = field(default=None, repr=False)


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _bounded_json(raw: bytes) -> dict:
    if len(raw) > MAX_RESPONSE:
        raise ChatGPTAuthError("ChatGPT authorisation response exceeded its size limit")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ChatGPTAuthError("ChatGPT authorisation response was invalid")
    return value


def _https_request(method: str, path: str, body: bytes | None = None, headers: dict | None = None) -> tuple[int, bytes]:
    """Call only the official auth origin over bounded DNS-pinned HTTPS."""
    try:
        return PinnedHTTP("https://" + AUTH_HOST + path, (AUTH_HOST,), timeout=10).request(
            method, body or b"", {"Accept": "application/json", **(headers or {})}, MAX_RESPONSE
        )
    except PinnedTransportError:
        raise ChatGPTAuthError("ChatGPT authorisation service is temporarily unavailable", retryable=True) from None
    except PermissionError:
        raise ChatGPTAuthError("ChatGPT authorisation endpoint was not permitted") from None
    except (ValueError, TypeError):
        raise ChatGPTAuthError("ChatGPT authorisation request was invalid") from None


def _https_json(method: str, path: str, body: bytes | None = None, headers: dict | None = None) -> dict:
    status, raw = _https_request(method, path, body, headers)
    try:
        value = _bounded_json(raw)
    except ChatGPTAuthError:
        if status >= 500:
            raise ChatGPTAuthError("ChatGPT authorisation service is temporarily unavailable", retryable=True) from None
        raise
    if status != 200:
        raw_code = value.get("error")
        code = raw_code if isinstance(raw_code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", raw_code) else None
        raise ChatGPTAuthError("ChatGPT authorisation request failed", oauth_code=code, retryable=status >= 500)
    return value


def _stop_loopback(server: ThreadingHTTPServer) -> None:
    server.shutdown()
    server.server_close()


def _validate_id_token(token: str, client_id: str, nonce: str) -> dict:
    if not isinstance(token, str) or len(token) > 32_768:
        raise ChatGPTAuthError("ChatGPT identity token was invalid")
    try:
        import jwt

        parts = token.split(".")
        if len(parts) != 3 or len(parts[0]) > 4096:
            raise ChatGPTAuthError("ChatGPT identity token was invalid")
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise ChatGPTAuthError("ChatGPT identity token used an unsupported signing key")
        discovery = _https_json("GET", DISCOVERY_PATH)
        if discovery.get("issuer") != ISSUER or discovery.get("jwks_uri") != ISSUER + "/.well-known/jwks.json":
            raise ChatGPTAuthError("ChatGPT identity metadata was invalid")
        jwks = _https_json("GET", "/.well-known/jwks.json")
        keys = jwks.get("keys")
        if not isinstance(keys, list) or len(keys) > 100:
            raise ChatGPTAuthError("ChatGPT identity keys were invalid")
        candidates = [key for key in keys if isinstance(key, dict) and key.get("kid") == header["kid"] and key.get("kty") == "RSA" and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"]
        if len(candidates) != 1:
            raise ChatGPTAuthError("ChatGPT identity signing key was unavailable")
        public_key = jwt.PyJWK.from_dict(candidates[0], algorithm="RS256").key
        claims = jwt.decode(token, public_key, algorithms=["RS256"], audience=client_id, issuer=ISSUER,
                            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]})
        audiences = claims.get("aud")
        if isinstance(audiences, list) and len(audiences) > 1 and claims.get("azp") != client_id:
            raise ChatGPTAuthError("ChatGPT identity token audience was invalid")
        if not (audiences == client_id or isinstance(audiences, list) and client_id in audiences):
            raise ChatGPTAuthError("ChatGPT identity token audience was invalid")
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise ChatGPTAuthError("ChatGPT identity nonce did not match")
        if not isinstance(claims.get("sub"), str) or not claims["sub"] or len(claims["sub"]) > 512:
            raise ChatGPTAuthError("ChatGPT identity subject was invalid")
        return claims
    except ChatGPTAuthError:
        raise
    except ImportError:
        raise ChatGPTAuthError("ChatGPT sign-in requires the verified JWT security dependency") from None
    except Exception:
        # Never return decoder details, token fragments, or JWKS contents.
        raise ChatGPTAuthError("ChatGPT identity token verification failed") from None


class ChatGPTOAuth:
    """In-memory pending flows; protected local token storage via DPAPI."""

    def __init__(self):
        self._lock = threading.RLock()
        self._pending: dict[str, _Pending] = {}
        self._account_locks: dict[str, threading.Lock] = {}

    def _account_lock(self, client_id: str) -> threading.Lock:
        with self._lock:
            return self._account_locks.setdefault(client_id, threading.Lock())

    @staticmethod
    def _host_id() -> str:
        existing = get_secret(HOST_ID_NAME)
        if existing and existing.startswith("urn:uuid:"):
            return existing
        value = "urn:uuid:" + str(uuid.uuid4())
        set_secret(HOST_ID_NAME, value)
        return value

    def start(self, *, request_plan: bool = False, client_id: str | None = None) -> dict:
        if not isinstance(request_plan, bool):
            raise ChatGPTAuthError("Inference permission choice is invalid")
        if client_id is not None and not _valid_client_id(client_id):
            raise ChatGPTAuthError("ChatGPT account registration is invalid")
        with self._lock:
            if sum(item.status in {"waiting", "verifying"} for item in self._pending.values()) >= 3:
                raise ChatGPTAuthError("Too many ChatGPT sign-in attempts are already active")
            if len(self._pending) >= 32:
                for key in list(self._pending)[:-16]:
                    if self._pending[key].status not in {"waiting", "verifying"}:
                        del self._pending[key]
        host_id = self._host_id()
        saved = self._accounts_raw().get(client_id) if client_id else None
        if client_id and not isinstance(saved, dict):
            raise ChatGPTAuthError("Saved ChatGPT account registration was not found")
        server = None
        serving = False
        try:
            callback = self._handler_for(None)
            server = _LoopbackServer(("127.0.0.1", 0), callback)
            port = int(server.server_address[1])
            redirect_uri = f"http://127.0.0.1:{port}/auth/callback"
            state = secrets.token_urlsafe(32)
            nonce = secrets.token_urlsafe(32)
            verifier = secrets.token_urlsafe(64)
            challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
            flow_id = secrets.token_urlsafe(24)
            pending = _Pending(flow_id, state, nonce, verifier, redirect_uri,
                               client_id or "dynamic_agent_client", host_id, request_plan,
                               expected_subject=saved.get("subject") if saved else None, server=server)
            server.pending = pending  # type: ignore[attr-defined]
            server.manager = self  # type: ignore[attr-defined]
            with self._lock:
                self._pending[flow_id] = pending
            thread = threading.Thread(target=server.serve_forever, name="omnix-chatgpt-oauth-loopback", daemon=True)
            pending.thread = thread
            thread.start()
            serving = True
            timer = threading.Timer(600, self._expire, args=(pending,))
            timer.daemon = True
            pending.timer = timer  # type: ignore[attr-defined]
            timer.start()
            scope = "openid profile email"
            if request_plan:
                scope += " offline_access resource.invoke chatgpt.tokens.use.direct"
            query = {"client_id": pending.requested_client_id, "ext_agent_host_id": pending.host_id,
                     "response_type": "code", "redirect_uri": redirect_uri, "scope": scope,
                     "resource": RESOURCE, "state": state, "nonce": nonce,
                     "code_challenge_method": "S256", "code_challenge": challenge}
            if client_id is None:
                query["agent_name_hint"] = "OMNI-X"
            elif saved and isinstance(saved.get("id_token"), str):
                query["id_token_hint"] = saved["id_token"]
                if isinstance(saved.get("email"), str):
                    query["login_hint"] = saved["email"]
            return {"flow_id": flow_id, "authorization_url": ISSUER + AUTH_PATH + "?" + urlencode(query),
                    "request_plan": request_plan, "message": "Complete sign-in in your system browser."}
        except ChatGPTAuthError:
            if server:
                if serving:
                    threading.Thread(target=_stop_loopback, args=(server,), daemon=True).start()
                else:
                    server.server_close()
            raise
        except Exception:
            if server:
                if serving:
                    threading.Thread(target=_stop_loopback, args=(server,), daemon=True).start()
                else:
                    server.server_close()
            raise ChatGPTAuthError("Could not start the local ChatGPT sign-in listener") from None

    @staticmethod
    def _handler_for(_unused):
        class CallbackHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_GET(self):
                pending = self.server.pending  # type: ignore[attr-defined]
                parsed = urlsplit(self.path)
                if len(self.path) > 8192 or parsed.path != "/auth/callback":
                    self._reply(404, "This OMNI-X sign-in callback is unavailable.")
                    return
                try:
                    values = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True, max_num_fields=16)
                except ValueError:
                    self._reply(400, "Sign-in callback was invalid. Return to OMNI-X and try again.")
                    return
                if any(len(items) != 1 for items in values.values()) or values.get("state", [""])[0] != pending.state:
                    self._reply(400, "Sign-in could not be verified. Return to OMNI-X and try again.")
                    return
                with self.server.manager._lock:  # type: ignore[attr-defined]
                    if pending.status != "waiting":
                        self._reply(409, "This OMNI-X sign-in callback has already been used.")
                        return
                    pending.status, pending.message = "verifying", "Verifying the ChatGPT account identity."
                try:
                    if values.get("error"):
                        raise ChatGPTAuthError("Sign-in was declined or cancelled")
                    code = values.get("code", [""])[0]
                    callback_client = values.get("client_id", [""])[0]
                    if not code or len(code) > 4096:
                        raise ChatGPTAuthError("Sign-in callback did not contain a valid code")
                    if pending.requested_client_id == "dynamic_agent_client":
                        if not _valid_client_id(callback_client):
                            raise ChatGPTAuthError("First-time sign-in did not return a client registration")
                        issued_client_id = callback_client
                    else:
                        if callback_client and callback_client != pending.requested_client_id:
                            raise ChatGPTAuthError("Sign-in callback returned another account registration")
                        issued_client_id = pending.requested_client_id
                    pending.status, pending.message = "verifying", "Verifying the ChatGPT account identity."
                    payload = urlencode({"grant_type": "authorization_code", "client_id": issued_client_id,
                                         "code": code, "code_verifier": pending.verifier,
                                         "redirect_uri": pending.redirect_uri, "resource": RESOURCE}).encode()
                    result = _https_json("POST", TOKEN_PATH, payload, {"Content-Type": "application/x-www-form-urlencoded"})
                    id_token = result.get("id_token")
                    claims = _validate_id_token(id_token, issued_client_id, pending.nonce)
                    if pending.expected_subject and claims["sub"] != pending.expected_subject:
                        raise ChatGPTAuthError("The ChatGPT account identity changed during reconnection")
                    granted = result.get("scope", "")
                    if not isinstance(granted, str) or len(granted) > 4096:
                        raise ChatGPTAuthError("ChatGPT returned invalid permissions")
                    scopes = sorted(set(granted.split()))
                    if "openid" not in scopes:
                        raise ChatGPTAuthError("ChatGPT did not grant identity sign-in")
                    access = result.get("access_token")
                    refresh = result.get("refresh_token")
                    token_type = result.get("token_type", "Bearer")
                    if (not isinstance(token_type, str) or token_type.casefold() != "bearer"
                            or not isinstance(access, str) or not 1 <= len(access) <= 16384):
                        raise ChatGPTAuthError("ChatGPT access token was invalid")
                    if refresh is not None and (not isinstance(refresh, str) or len(refresh) > 16384):
                        raise ChatGPTAuthError("ChatGPT refresh token was invalid")
                    expires_in = result.get("expires_in")
                    if type(expires_in) is not int or not 1 <= expires_in <= 3600:
                        raise ChatGPTAuthError("ChatGPT token lifetime was invalid")
                    profile = {"client_id": issued_client_id, "subject": claims["sub"],
                               "email": claims.get("email") if isinstance(claims.get("email"), str) else None,
                               "name": claims.get("name") if isinstance(claims.get("name"), str) else None,
                               "access_token": access, "refresh_token": refresh, "id_token": id_token,
                               "token_type": "Bearer", "expires_at": int(time.time()) + expires_in,
                               "scopes": scopes, "host_id": pending.host_id, "saved_at": int(time.time()),
                               "reauthorization_required": False}
                    self.server.manager._save_account(profile)  # type: ignore[attr-defined]
                    pending.account = {"client_id": issued_client_id, "email": profile["email"], "name": profile["name"],
                                       "identity_authenticated": True,
                                       "inference_authorized": "chatgpt.tokens.use.direct" in scopes,
                                       "inference_eligibility": "unknown",
                                       "inference_available_in_strict_free": False}
                    pending.status, pending.message = "complete", "ChatGPT account connected. Inference remains subject to OMNI-X spending policy."
                    self._reply(200, "ChatGPT sign-in complete. Return to OMNI-X.")
                except Exception as exc:
                    pending.status, pending.message = "failed", str(exc) if isinstance(exc, ChatGPTAuthError) else "ChatGPT sign-in could not be verified."
                    self._reply(400, "OMNI-X could not verify sign-in. Return to the app and try again.")
                finally:
                    timer = getattr(pending, "timer", None)
                    if timer:
                        timer.cancel()
                    threading.Thread(target=_stop_loopback, args=(self.server,), daemon=True).start()

            def _reply(self, status: int, message: str):
                body = ("<!doctype html><meta charset=utf-8><title>OMNI-X sign-in</title><p>" + message + "</p>").encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return CallbackHandler

    def _finish_pending(self, pending: _Pending, status: str, message: str) -> bool:
        with self._lock:
            if pending.status != "waiting":
                return False
            pending.status, pending.message = status, message
            # A waiting flow no longer needs its one-time PKCE or state values.
            pending.state = ""
            pending.nonce = ""
            pending.verifier = ""
            server = pending.server
            timer = getattr(pending, "timer", None)
            if timer:
                timer.cancel()
        if server:
            threading.Thread(target=_stop_loopback, args=(server,), daemon=True).start()
        return True

    def _expire(self, pending: _Pending) -> None:
        self._finish_pending(pending, "expired", "This sign-in attempt expired. Start again in OMNI-X.")

    def cancel(self, flow_id: str) -> dict:
        """Cancel a waiting browser flow and immediately discard local PKCE state."""
        if not isinstance(flow_id, str) or not flow_id or len(flow_id) > 128:
            raise ChatGPTAuthError("Sign-in flow identifier is invalid")
        with self._lock:
            pending = self._pending.get(flow_id)
        if pending is None:
            raise ChatGPTAuthError("Sign-in flow is unavailable")
        cancelled = self._finish_pending(
            pending, "cancelled", "Sign-in was cancelled. Start a new attempt if you still want to connect."
        )
        return {"flow_id": flow_id, "status": pending.status, "message": pending.message, "cancelled": cancelled}

    def _save_account(self, account: dict) -> None:
        client_id = account["client_id"]
        with self._account_lock(client_id):
            with _process_account_lock(client_id):
                with _process_index_lock():
                    with self._lock:
                        index = self._accounts_raw()
                        index[client_id] = account
                        if len(index) > 10:
                            raise ChatGPTAuthError("At most ten ChatGPT account registrations may be stored")
                        set_secret(ACCOUNT_INDEX, json.dumps(index, separators=(",", ":"), ensure_ascii=True))

    @staticmethod
    def _accounts_raw() -> dict:
        raw = get_secret(ACCOUNT_INDEX)
        if not raw:
            return {}
        value = json.loads(raw)
        if not isinstance(value, dict) or len(value) > 10 or any(not isinstance(row, dict) for row in value.values()):
            raise ChatGPTAuthError("Saved ChatGPT account records are invalid")
        return value

    def status(self, flow_id: str) -> dict:
        if not isinstance(flow_id, str) or len(flow_id) > 128:
            raise ChatGPTAuthError("Sign-in flow identifier is invalid")
        with self._lock:
            item = self._pending.get(flow_id)
        if item is None:
            raise ChatGPTAuthError("Sign-in flow is unavailable")
        return {"flow_id": item.flow_id, "status": item.status, "message": item.message, "account": item.account}

    def accounts(self) -> list[dict]:
        with self._lock:
            rows = list(self._accounts_raw().values())
        active_client_id = get_secret(ACTIVE_ACCOUNT_NAME)
        now = int(time.time())
        result = []
        for row in rows:
            expires_at = row.get("expires_at", 0)
            expires_at = expires_at if isinstance(expires_at, int) and not isinstance(expires_at, bool) else 0
            reauthorization_required = row.get("reauthorization_required", False) is True
            result.append({"client_id": row["client_id"], "email": row.get("email"), "name": row.get("name"),
                           "active": row["client_id"] == active_client_id,
                           "identity_authenticated": True,
                           "inference_authorized": "chatgpt.tokens.use.direct" in row.get("scopes", []),
                           "inference_eligibility": "unknown",
                           "inference_available_in_strict_free": False,
                           "credential_state": "reauthorization_required" if reauthorization_required else "expired" if expires_at <= now else "connected",
                           "expires_at": expires_at,
                           "refresh_available": bool(row.get("refresh_token")) and not reauthorization_required})
        return result

    def select_account(self, client_id: str) -> dict:
        """Select a saved identity profile without enabling inference or spending."""
        if not _valid_client_id(client_id):
            raise ChatGPTAuthError("ChatGPT account registration is invalid")
        with _process_index_lock():
            with self._lock:
                if client_id not in self._accounts_raw():
                    raise ChatGPTAuthError("Saved ChatGPT account registration was not found")
                set_secret(ACTIVE_ACCOUNT_NAME, client_id)
        return {"client_id": client_id, "active": True}

    def refresh_account(self, client_id: str) -> dict:
        """Rotate one account's refresh token under a per-registration lock.

        Refresh is explicit in the desktop. It is never attempted during app
        startup, account-list rendering, or as an inference billing fallback.
        """
        if not _valid_client_id(client_id):
            raise ChatGPTAuthError("ChatGPT account registration is invalid")
        with self._lock:
            if client_id not in self._accounts_raw():
                raise ChatGPTAuthError("Saved ChatGPT account registration was not found")
        with self._account_lock(client_id):
            with _process_account_lock(client_id):
                with _process_index_lock():
                    accounts = self._accounts_raw()
                    account = accounts.get(client_id)
                if not isinstance(account, dict):
                    raise ChatGPTAuthError("Saved ChatGPT account registration was not found")
                if account.get("reauthorization_required") is True or not isinstance(account.get("refresh_token"), str):
                    raise ChatGPTAuthError("This account needs sign-in again; no renewable session is available")
                expires_at = account.get("expires_at", 0)
                if isinstance(expires_at, int) and expires_at > int(time.time()) + 120:
                    return self._account_summary(account, refresh_status="already_fresh")

                previous_refresh = account["refresh_token"]
                payload = urlencode({"grant_type": "refresh_token", "client_id": client_id,
                                     "refresh_token": previous_refresh, "resource": RESOURCE}).encode()
                try:
                    result = _https_json("POST", TOKEN_PATH, payload,
                                         {"Content-Type": "application/x-www-form-urlencoded"})
                except ChatGPTAuthError as exc:
                    terminal = {"invalid_grant", "invalid_refresh_token", "token_expired",
                                "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"}
                    if exc.oauth_code in terminal:
                        with _process_index_lock():
                            accounts = self._accounts_raw()
                            account = accounts.get(client_id, account)
                            account.update({"access_token": None, "refresh_token": None, "id_token": None,
                                            "expires_at": 0, "reauthorization_required": True})
                            accounts[client_id] = account
                            set_secret(ACCOUNT_INDEX, json.dumps(accounts, separators=(",", ":"), ensure_ascii=True))
                        return self._account_summary(account, refresh_status="reauthorization_required")
                    raise

                access = result.get("access_token")
                replacement_refresh = result.get("refresh_token")
                token_type = result.get("token_type", "Bearer")
                expires_in = result.get("expires_in")
                if (not isinstance(access, str) or not 1 <= len(access) <= 16384
                        or not isinstance(replacement_refresh, str) or not 1 <= len(replacement_refresh) <= 16384
                        or not isinstance(token_type, str) or token_type.casefold() != "bearer"
                        or type(expires_in) is not int or not 1 <= expires_in <= 3600):
                    raise ChatGPTAuthError("ChatGPT token refresh response was invalid")
                scopes = account.get("scopes", [])
                granted = result.get("scope")
                if granted is not None:
                    if not isinstance(granted, str) or len(granted) > 4096:
                        raise ChatGPTAuthError("ChatGPT token refresh permissions were invalid")
                    refreshed_scopes = sorted(set(granted.split()))
                    if not set(refreshed_scopes).issubset(set(scopes)):
                        raise ChatGPTAuthError("ChatGPT token refresh changed permissions unexpectedly")
                    scopes = refreshed_scopes

                # Persist the replacement rotating token before returning success.
                with _process_index_lock():
                    accounts = self._accounts_raw()
                    account = accounts.get(client_id, account)
                    account.update({"access_token": access, "refresh_token": replacement_refresh,
                                    "token_type": "Bearer", "expires_at": int(time.time()) + expires_in,
                                    "scopes": scopes, "reauthorization_required": False,
                                    "refreshed_at": int(time.time())})
                    accounts[client_id] = account
                    set_secret(ACCOUNT_INDEX, json.dumps(accounts, separators=(",", ":"), ensure_ascii=True))
                return self._account_summary(account, refresh_status="refreshed")

    def active_account_client_id(self) -> str:
        """Return the opaque active registration identifier for request pinning."""
        client_id = get_secret(ACTIVE_ACCOUNT_NAME)
        if not _valid_client_id(client_id):
            raise ChatGPTAuthError("Select a connected ChatGPT account before using its plan")
        with _process_index_lock():
            if client_id not in self._accounts_raw():
                raise ChatGPTAuthError("Select a connected ChatGPT account before using its plan")
        return client_id

    def inference_access_token(self, client_id: str | None = None) -> tuple[str, str]:
        """Return the pinned or active account's plan-authorised token.

        The token remains in-process and in the protected credential store; it
        is never copied to frontend storage, a subprocess argument, or an env var.
        A caller may pin a confirmed client ID so account switching cannot
        redirect an already-approved request to another profile.
        """
        client_id = client_id if client_id is not None else get_secret(ACTIVE_ACCOUNT_NAME)
        if not _valid_client_id(client_id):
            raise ChatGPTAuthError("Select a connected ChatGPT account before using its plan")
        with _process_index_lock():
            account = self._accounts_raw().get(client_id)
        required = {"openid", "chatgpt.tokens.use.direct"}
        scopes = account.get("scopes") if isinstance(account, dict) else None
        if (not isinstance(account, dict) or account.get("reauthorization_required") is True
                or not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes)
                or not required.issubset(set(scopes))):
            raise ChatGPTAuthError("The selected ChatGPT account has not authorised plan use")
        expires_at = account.get("expires_at")
        access = account.get("access_token")
        if type(expires_at) is not int or not isinstance(access, str) or not access:
            raise ChatGPTAuthError("The selected ChatGPT account needs to sign in again")
        if expires_at <= int(time.time()) + 120:
            if not isinstance(account.get("refresh_token"), str):
                raise ChatGPTAuthError("The selected ChatGPT account needs to sign in again")
            try:
                self.refresh_account(client_id)
            except ChatGPTAuthError:
                # A still-valid access token may be used if a transient refresh
                # outage occurs. Never use it after its recorded expiry.
                with _process_index_lock():
                    account = self._accounts_raw().get(client_id)
                expires_at = account.get("expires_at") if isinstance(account, dict) else 0
                access = account.get("access_token") if isinstance(account, dict) else None
                if type(expires_at) is not int or expires_at <= int(time.time()) or not isinstance(access, str):
                    raise ChatGPTAuthError("The selected ChatGPT account needs to sign in again") from None
        with _process_index_lock():
            account = self._accounts_raw().get(client_id)
        scopes = account.get("scopes") if isinstance(account, dict) else None
        access = account.get("access_token") if isinstance(account, dict) else None
        expires_at = account.get("expires_at") if isinstance(account, dict) else 0
        if (not isinstance(access, str) or not access or type(expires_at) is not int
                or expires_at <= int(time.time()) or account.get("reauthorization_required") is True
                or not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes)
                or not required.issubset(set(scopes))):
            raise ChatGPTAuthError("The selected ChatGPT account is not authorised for plan use")
        return access, client_id

    @staticmethod
    def _account_summary(account: dict, *, refresh_status: str) -> dict:
        now = int(time.time())
        expires_at = account.get("expires_at", 0)
        expires_at = expires_at if isinstance(expires_at, int) and not isinstance(expires_at, bool) else 0
        return {"client_id": account["client_id"], "refresh_status": refresh_status,
                "credential_state": "reauthorization_required" if account.get("reauthorization_required") else "expired" if expires_at <= now else "connected",
                "expires_at": expires_at, "refresh_available": bool(account.get("refresh_token")),
                "inference_authorized": "chatgpt.tokens.use.direct" in account.get("scopes", []),
                "inference_eligibility": "unknown", "inference_available_in_strict_free": False}

    def disconnect(self, client_id: str) -> bool:
        if not _valid_client_id(client_id):
            raise ChatGPTAuthError("ChatGPT account registration is invalid")
        with self._lock:
            if client_id not in self._accounts_raw():
                return False
        with self._account_lock(client_id):
            with _process_account_lock(client_id):
                with _process_index_lock():
                    accounts = self._accounts_raw()
                    account = accounts.get(client_id)
                if not isinstance(account, dict):
                    return False
                refresh_token = account.get("refresh_token")
                # Clear local credentials and selection before attempting any
                # network revocation. A slow or unavailable auth service must
                # not delay local sign-out or leave the profile selected.
                with _process_index_lock():
                    accounts = self._accounts_raw()
                    if client_id in accounts:
                        account = accounts[client_id]
                        account.update({"access_token": None, "refresh_token": None, "id_token": None,
                                        "expires_at": 0, "reauthorization_required": True})
                        accounts[client_id] = account
                        set_secret(ACCOUNT_INDEX, json.dumps(accounts, separators=(",", ":"), ensure_ascii=True))
                        if get_secret(ACTIVE_ACCOUNT_NAME) == client_id:
                            delete_secret(ACTIVE_ACCOUNT_NAME)
                # Remote revocation is best effort; the caller receives its
                # result separately from the already-completed local sign-out.
                return _revoke_refresh_token(client_id, refresh_token)


def _revoke_refresh_token(client_id: str, refresh: object) -> bool:
    if not isinstance(refresh, str) or not refresh:
        return False
    for attempt in range(2):
        try:
            metadata = _https_json("GET", DISCOVERY_PATH)
            endpoint = urlsplit(metadata.get("revocation_endpoint", ""))
            if (endpoint.scheme != "https" or endpoint.hostname != AUTH_HOST or endpoint.port is not None
                    or endpoint.username is not None or endpoint.password is not None
                    or endpoint.query or endpoint.fragment or endpoint.path != "/api/accounts/oauth/revoke"):
                return False
            payload = urlencode({"token": refresh, "token_type_hint": "refresh_token", "client_id": client_id}).encode()
            # Revocation commonly returns an empty 200 body; the token remains
            # confined to the pinned official auth origin.
            status, _ = _https_request("POST", endpoint.path, payload, {"Content-Type": "application/x-www-form-urlencoded"})
            if status == 200:
                return True
            if status < 500 or attempt == 1:
                return False
        except ChatGPTAuthError as exc:
            if not exc.retryable or attempt == 1:
                return False
        except (OSError, http.client.HTTPException, ValueError):
            if attempt == 1:
                return False
        time.sleep(0.25 * (attempt + 1))
    return False


_DEFAULT: ChatGPTOAuth | None = None
_DEFAULT_LOCK = threading.Lock()


def manager() -> ChatGPTOAuth:
    global _DEFAULT
    with _DEFAULT_LOCK:
        if _DEFAULT is None:
            _DEFAULT = ChatGPTOAuth()
        return _DEFAULT
