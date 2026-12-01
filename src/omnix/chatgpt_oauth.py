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
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from .secrets import get_secret, set_secret

AUTH_HOST = "auth.openai.com"
ISSUER = "https://auth.openai.com"
AUTH_PATH = "/api/accounts/authorize"
TOKEN_PATH = "/api/accounts/oauth/token"
DISCOVERY_PATH = "/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
ACCOUNT_INDEX = "chatgpt_oauth_accounts_v1"
HOST_ID_NAME = "chatgpt_oauth_host_id_v1"
MAX_RESPONSE = 128 * 1024


class ChatGPTAuthError(RuntimeError):
    """A safe OAuth error without upstream bodies or token values."""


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


def _bounded_json(response: http.client.HTTPResponse) -> dict:
    raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ChatGPTAuthError("ChatGPT authorisation response exceeded its size limit")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ChatGPTAuthError("ChatGPT authorisation response was invalid")
    return value


def _https_json(method: str, path: str, body: bytes | None = None, headers: dict | None = None) -> dict:
    """Talk only to the fixed official host, without proxy or redirect handling."""
    connection = http.client.HTTPSConnection(AUTH_HOST, timeout=10)
    try:
        connection.request(method, path, body=body, headers={"Accept": "application/json", "Connection": "close", **(headers or {})})
        response = connection.getresponse()
        if response.status != 200:
            raise ChatGPTAuthError("ChatGPT authorisation request failed")
        return _bounded_json(response)
    except ChatGPTAuthError:
        raise
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        raise ChatGPTAuthError("ChatGPT authorisation request failed") from None
    finally:
        connection.close()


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
                    if result.get("token_type", "Bearer").casefold() != "bearer" or not isinstance(access, str) or not 1 <= len(access) <= 16384:
                        raise ChatGPTAuthError("ChatGPT access token was invalid")
                    if refresh is not None and (not isinstance(refresh, str) or len(refresh) > 16384):
                        raise ChatGPTAuthError("ChatGPT refresh token was invalid")
                    expires_in = int(result.get("expires_in", 0))
                    if not 1 <= expires_in <= 86400:
                        raise ChatGPTAuthError("ChatGPT token lifetime was invalid")
                    profile = {"client_id": issued_client_id, "subject": claims["sub"],
                               "email": claims.get("email") if isinstance(claims.get("email"), str) else None,
                               "name": claims.get("name") if isinstance(claims.get("name"), str) else None,
                               "access_token": access, "refresh_token": refresh, "id_token": id_token,
                               "token_type": "Bearer", "expires_at": int(time.time()) + expires_in,
                               "scopes": scopes, "host_id": pending.host_id, "saved_at": int(time.time())}
                    self.server.manager._save_account(profile)  # type: ignore[attr-defined]
                    pending.account = {"client_id": issued_client_id, "email": profile["email"], "name": profile["name"],
                                       "identity_authenticated": True,
                                       "inference_authorized": "chatgpt.tokens.use.direct" in scopes,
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

    @staticmethod
    def _expire(pending: _Pending) -> None:
        if pending.status != "waiting":
            return
        pending.status, pending.message = "expired", "This sign-in attempt expired. Start again in OMNI-X."
        if pending.server:
            threading.Thread(target=_stop_loopback, args=(pending.server,), daemon=True).start()

    def _save_account(self, account: dict) -> None:
        with self._lock:
            index = self._accounts_raw()
            index[account["client_id"]] = account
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
        return [{"client_id": row["client_id"], "email": row.get("email"), "name": row.get("name"),
                 "identity_authenticated": True,
                 "inference_authorized": "chatgpt.tokens.use.direct" in row.get("scopes", []),
                 "inference_available_in_strict_free": False}
                for row in rows]

    def disconnect(self, client_id: str) -> bool:
        if not _valid_client_id(client_id):
            raise ChatGPTAuthError("ChatGPT account registration is invalid")
        with self._lock:
            accounts = self._accounts_raw()
            if client_id not in accounts:
                return False
            account = accounts[client_id]
            refresh = account.get("refresh_token")
            revoked = _revoke_refresh_token(client_id, refresh)
            del accounts[client_id]
            set_secret(ACCOUNT_INDEX, json.dumps(accounts, separators=(",", ":"), ensure_ascii=True))
        return revoked


def _revoke_refresh_token(client_id: str, refresh: object) -> bool:
    if not isinstance(refresh, str) or not refresh:
        return False
    try:
        metadata = _https_json("GET", DISCOVERY_PATH)
        endpoint = urlsplit(metadata.get("revocation_endpoint", ""))
        if endpoint.scheme != "https" or endpoint.hostname != AUTH_HOST or endpoint.path != "/api/accounts/oauth/revoke":
            return False
        payload = urlencode({"token": refresh, "token_type_hint": "refresh_token", "client_id": client_id}).encode()
        # Revocation commonly returns an empty 200 body. It has no token data.
        connection = http.client.HTTPSConnection(AUTH_HOST, timeout=10)
        try:
            connection.request("POST", endpoint.path, body=payload, headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded", "Connection": "close"})
            response = connection.getresponse()
            response.read(1024)
            return response.status == 200
        finally:
            connection.close()
    except Exception:
        # Sign-out is local-first: clear stored bearer tokens even when network
        # revocation cannot be confirmed, and report that fact.
        return False


_DEFAULT: ChatGPTOAuth | None = None
_DEFAULT_LOCK = threading.Lock()


def manager() -> ChatGPTOAuth:
    global _DEFAULT
    with _DEFAULT_LOCK:
        if _DEFAULT is None:
            _DEFAULT = ChatGPTOAuth()
        return _DEFAULT
