from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request

import pytest
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from omnix import chatgpt_oauth as oauth


def install_memory_secrets(monkeypatch):
    values = {}
    monkeypatch.setattr(oauth, "get_secret", lambda name: values.get(name))
    monkeypatch.setattr(oauth, "set_secret", lambda name, value: values.__setitem__(name, value))
    return values


def callback(session, params):
    server = session.server
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/auth/callback?{query}")
    try:
        return urllib.request.urlopen(request, timeout=2).status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_sign_in_url_is_identity_only_by_default_and_uses_loopback_pkce(monkeypatch):
    install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    flow = manager.start()
    pending = manager._pending[flow["flow_id"]]
    parsed = urllib.parse.urlsplit(flow["authorization_url"])
    query = urllib.parse.parse_qs(parsed.query)
    try:
        assert parsed.scheme == "https" and parsed.netloc == "auth.openai.com"
        assert query["client_id"] == ["dynamic_agent_client"]
        assert query["redirect_uri"] == [pending.redirect_uri]
        assert query["ext_agent_host_id"] == [pending.host_id]
        assert set(query["scope"][0].split()) == {"openid", "profile", "email"}
        assert "chatgpt.tokens.use.direct" not in query["scope"][0]
        assert query["code_challenge_method"] == ["S256"]
        assert query["code_challenge"] == [oauth._b64url(__import__("hashlib").sha256(pending.verifier.encode()).digest())]
    finally:
        manager._expire(pending)


def test_plan_inference_permission_is_a_separate_explicit_oauth_scope(monkeypatch):
    install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    flow = manager.start(request_plan=True)
    pending = manager._pending[flow["flow_id"]]
    try:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(flow["authorization_url"]).query)
        scopes = set(query["scope"][0].split())
        assert scopes == {"openid", "profile", "email", "offline_access", "resource.invoke", "chatgpt.tokens.use.direct"}
    finally:
        manager._expire(pending)


def test_valid_callback_saves_tokens_only_to_protected_secret_store(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    monkeypatch.setattr(oauth, "_https_json", lambda *args, **kwargs: {
        "id_token": "synthetic-signed-token", "access_token": "synthetic-access", "refresh_token": "synthetic-refresh",
        "token_type": "Bearer", "expires_in": 900, "scope": "openid profile email chatgpt.tokens.use.direct",
    })
    monkeypatch.setattr(oauth, "_validate_id_token", lambda _token, _client, nonce: {"sub": "test-subject", "email": "test@example.invalid", "name": "Local Test", "nonce": nonce})
    flow = manager.start(request_plan=True)
    pending = manager._pending[flow["flow_id"]]
    try:
        assert callback(pending, {"state": pending.state, "code": "synthetic-code", "client_id": "oaiapp_synthetic"}) == 200
        result = manager.status(flow["flow_id"])
        assert result["status"] == "complete"
        assert result["account"]["identity_authenticated"] is True
        assert result["account"]["inference_authorized"] is True
        assert result["account"]["inference_available_in_strict_free"] is False
        assert "synthetic-access" not in json.dumps(result)
        stored = json.loads(records[oauth.ACCOUNT_INDEX])
        assert stored["oaiapp_synthetic"]["access_token"] == "synthetic-access"
        assert manager.accounts() == [result["account"]]
    finally:
        timer = getattr(pending, "timer", None)
        if timer:
            timer.cancel()
        manager._expire(pending)


def test_mismatched_oauth_state_is_rejected_without_network_or_storage(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: pytest.fail("code exchange must not run"))
    flow = manager.start()
    pending = manager._pending[flow["flow_id"]]
    try:
        assert callback(pending, {"state": "wrong-state", "code": "synthetic-code", "client_id": "oaiapp_synthetic"}) == 400
        assert manager.status(flow["flow_id"])["status"] == "waiting"
        assert oauth.ACCOUNT_INDEX not in records
    finally:
        timer = getattr(pending, "timer", None)
        if timer:
            timer.cancel()
        manager._expire(pending)


def test_account_metadata_never_returns_credentials(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    manager._save_account({"client_id": "oaiapp_test", "subject": "subject", "email": None, "name": None,
                           "access_token": "never-return-this", "refresh_token": "nor-this", "id_token": "also-secret",
                           "scopes": ["openid"], "host_id": "urn:uuid:test", "saved_at": int(time.time())})
    accounts = manager.accounts()
    assert accounts[0]["identity_authenticated"] is True
    assert accounts[0]["inference_authorized"] is False
    assert accounts[0]["inference_available_in_strict_free"] is False
    assert "access_token" not in json.dumps(accounts)
    assert "never-return-this" not in json.dumps(accounts)
    assert oauth.ACCOUNT_INDEX in records


def test_id_token_is_verified_against_fixed_openai_metadata_and_claims(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": "fixture-key", "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(oauth, "_https_json", lambda method, path, *_args, **_kwargs: (
        {"issuer": oauth.ISSUER, "jwks_uri": oauth.ISSUER + "/.well-known/jwks.json"}
        if (method, path) == ("GET", oauth.DISCOVERY_PATH)
        else {"keys": [jwk]}
    ))
    claims = {"iss": oauth.ISSUER, "sub": "verified-sub", "aud": "oaiapp_fixture", "exp": int(time.time()) + 60,
              "iat": int(time.time()), "nonce": "nonce-fixture"}
    token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "fixture-key"})
    assert oauth._validate_id_token(token, "oaiapp_fixture", "nonce-fixture")["sub"] == "verified-sub"
    with pytest.raises(oauth.ChatGPTAuthError, match="verification failed|nonce"):
        oauth._validate_id_token(token, "oaiapp_other", "nonce-fixture")
    with pytest.raises(oauth.ChatGPTAuthError, match="nonce"):
        oauth._validate_id_token(token, "oaiapp_fixture", "different-nonce")


def test_disconnect_clears_local_tokens_even_if_remote_revocation_is_unavailable(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    manager._save_account({"client_id": "oaiapp_test", "subject": "subject", "email": None, "name": None,
                           "access_token": "synthetic-access", "refresh_token": "synthetic-refresh", "id_token": "synthetic-id",
                           "scopes": ["openid"], "host_id": "urn:uuid:test", "saved_at": int(time.time())})
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("synthetic offline")))
    assert manager.disconnect("oaiapp_test") is False
    assert manager.accounts() == []
    assert json.loads(records[oauth.ACCOUNT_INDEX]) == {}


def test_authenticated_desktop_routes_keep_account_tokens_server_side(monkeypatch, tmp_path):
    import threading
    from omnix.desktop_server import DesktopServer, Handler

    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-desktop-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))

    class FakeOAuth:
        def accounts(self):
            return [{"client_id": "oaiapp_synthetic", "identity_authenticated": True,
                     "inference_authorized": False, "inference_available_in_strict_free": False}]

        def start(self, *, request_plan, client_id):
            assert request_plan is False and client_id is None
            return {"flow_id": "synthetic-flow", "authorization_url": "https://auth.openai.com/fixture", "message": "fixture"}

        def status(self, flow_id):
            assert flow_id == "synthetic-flow"
            return {"flow_id": flow_id, "status": "waiting", "message": "fixture"}

        def disconnect(self, client_id):
            assert client_id == "oaiapp_synthetic"
            return False

    monkeypatch.setattr("webbrowser.open", lambda url, **_kwargs: url.startswith("https://auth.openai.com/"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    server.chatgpt_oauth = FakeOAuth()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": "Bearer synthetic-desktop-token", "Origin": "tauri://localhost"}

    def request(path, body=None):
        payload = json.dumps(body).encode() if body is not None else None
        req_headers = {**headers, "Content-Type": "application/json"} if payload is not None else headers
        request_obj = urllib.request.Request(base + path, data=payload, headers=req_headers, method="POST" if payload is not None else "GET")
        with urllib.request.urlopen(request_obj, timeout=3) as response:
            return json.loads(response.read())

    try:
        assert request("/v1/chatgpt/accounts")["accounts"][0]["client_id"] == "oaiapp_synthetic"
        assert request("/v1/chatgpt/auth/start", {"request_plan": False, "client_id": None})["flow_id"] == "synthetic-flow"
        assert request("/v1/chatgpt/auth/status?flow_id=synthetic-flow")["status"] == "waiting"
        assert request("/v1/chatgpt/disconnect", {"client_id": "oaiapp_synthetic"}) == {"disconnected": True, "remote_revoked": False}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)
