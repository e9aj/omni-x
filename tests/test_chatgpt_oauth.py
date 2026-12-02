from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from omnix import chatgpt_oauth as oauth


def install_memory_secrets(monkeypatch):
    values = {}
    monkeypatch.setattr(oauth, "get_secret", lambda name: values.get(name))
    monkeypatch.setattr(oauth, "set_secret", lambda name, value: values.__setitem__(name, value))
    monkeypatch.setattr(oauth, "delete_secret", lambda name: values.pop(name, None) is not None)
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


def test_chatgpt_oauth_transport_is_fixed_host_bounded_and_dns_pinned(monkeypatch):
    calls = []
    class Transport:
        def __init__(self, endpoint, allowed_hosts, timeout):
            calls.append((endpoint, allowed_hosts, timeout))
        def request(self, method, body, headers, max_bytes):
            calls.append((method, body, headers, max_bytes))
            return 200, b'{"issuer":"https://auth.openai.com"}'
    monkeypatch.setattr(oauth, "PinnedHTTP", Transport)
    assert oauth._https_json("GET", oauth.DISCOVERY_PATH) == {"issuer": "https://auth.openai.com"}
    assert calls[0] == ("https://auth.openai.com" + oauth.DISCOVERY_PATH, ("auth.openai.com",), 10)
    assert calls[1][0] == "GET" and calls[1][3] == oauth.MAX_RESPONSE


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


def test_cancel_pending_flow_discards_pkce_state_and_stops_loopback_listener(monkeypatch):
    install_memory_secrets(monkeypatch)
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: pytest.fail("cancelled callback must not exchange a code"))
    manager = oauth.ChatGPTOAuth()
    flow = manager.start(request_plan=True)
    pending = manager._pending[flow["flow_id"]]
    original_state = pending.state
    original_verifier = pending.verifier

    result = manager.cancel(flow["flow_id"])
    assert result["cancelled"] is True
    assert result["status"] == "cancelled"
    assert manager.status(flow["flow_id"])["status"] == "cancelled"
    assert pending.state == pending.nonce == pending.verifier == ""
    assert original_state and original_verifier
    pending.thread.join(2)
    assert not pending.thread.is_alive()
    # The listener is stopped, so a late browser redirect cannot exchange a code.
    # Windows can report the just-closed loopback listener as a reset rather
    # than a refused connection when the browser callback races socket teardown.
    with pytest.raises((urllib.error.URLError, ConnectionResetError)):
        callback(pending, {"state": original_state, "code": "synthetic-code", "client_id": "oaiapp_synthetic"})


def test_cancel_does_not_claim_to_stop_a_verifying_exchange(monkeypatch):
    install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    flow = manager.start()
    pending = manager._pending[flow["flow_id"]]
    pending.status = "verifying"
    result = manager.cancel(flow["flow_id"])
    assert result["cancelled"] is False
    assert result["status"] == "verifying"
    assert pending.verifier
    manager._expire(pending)
    pending.server.shutdown()
    pending.server.server_close()
    pending.thread.join(2)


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
        assert result["account"]["inference_eligibility"] == "unknown"
        assert "synthetic-access" not in json.dumps(result)
        stored = json.loads(records[oauth.ACCOUNT_INDEX])
        assert stored["oaiapp_synthetic"]["access_token"] == "synthetic-access"
        assert manager.accounts()[0]["client_id"] == "oaiapp_synthetic"
        assert manager.accounts()[0]["credential_state"] == "connected"
        assert manager.accounts()[0]["inference_eligibility"] == "unknown"
    finally:
        timer = getattr(pending, "timer", None)
        if timer:
            timer.cancel()
        manager._expire(pending)


@pytest.mark.parametrize("token_type,expires_in", [(7, 900), ("Bearer", True), ("Bearer", "900")])
def test_callback_rejects_malformed_token_metadata(monkeypatch, token_type, expires_in):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: {
        "id_token": "synthetic-signed-token", "access_token": "synthetic-access",
        "token_type": token_type, "expires_in": expires_in, "scope": "openid profile email",
    })
    monkeypatch.setattr(oauth, "_validate_id_token", lambda _token, _client, nonce: {"sub": "test-subject", "nonce": nonce})
    flow = manager.start()
    pending = manager._pending[flow["flow_id"]]
    try:
        assert callback(pending, {"state": pending.state, "code": "synthetic-code", "client_id": "oaiapp_synthetic"}) == 400
        assert manager.status(flow["flow_id"])["status"] == "failed"
        assert oauth.ACCOUNT_INDEX not in records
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
    oauth.set_secret(oauth.ACTIVE_ACCOUNT_NAME, "oaiapp_test")
    def unavailable_after_local_signout(*_args, **_kwargs):
        saved = json.loads(records[oauth.ACCOUNT_INDEX])["oaiapp_test"]
        assert saved["access_token"] is None and saved["refresh_token"] is None and saved["id_token"] is None
        assert oauth.ACTIVE_ACCOUNT_NAME not in records
        raise OSError("synthetic offline")
    monkeypatch.setattr(oauth, "_https_json", unavailable_after_local_signout)
    assert manager.disconnect("oaiapp_test") is False
    accounts = manager.accounts()
    assert accounts[0]["client_id"] == "oaiapp_test"
    assert accounts[0]["credential_state"] == "reauthorization_required"
    saved = json.loads(records[oauth.ACCOUNT_INDEX])["oaiapp_test"]
    assert saved["subject"] == "subject"
    assert saved["client_id"] == "oaiapp_test"
    assert saved["access_token"] is None and saved["refresh_token"] is None and saved["id_token"] is None
    assert not accounts[0]["active"]


def _saved_account(manager, *, client_id="oaiapp_test", expires_at=None, refresh="synthetic-refresh"):
    manager._save_account({"client_id": client_id, "subject": "subject", "email": "same@example.invalid", "name": "Local Test",
                           "access_token": "synthetic-access", "refresh_token": refresh, "id_token": "synthetic-id",
                           "token_type": "Bearer", "expires_at": expires_at or int(time.time()) - 1,
                           "scopes": ["openid", "profile", "email", "offline_access", "resource.invoke", "chatgpt.tokens.use.direct"],
                           "host_id": "urn:uuid:test", "saved_at": int(time.time()), "reauthorization_required": False})


def test_refresh_rotates_tokens_and_omits_scope_to_preserve_grant(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    _saved_account(manager)
    calls = []

    def exchange(method, path, body, headers):
        calls.append((method, path, urllib.parse.parse_qs(body.decode()), headers))
        return {"access_token": "rotated-access", "refresh_token": "rotated-refresh", "token_type": "Bearer",
                "expires_in": 3600, "scope": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"}

    monkeypatch.setattr(oauth, "_https_json", exchange)
    result = manager.refresh_account("oaiapp_test")
    assert result["refresh_status"] == "refreshed"
    assert result["credential_state"] == "connected"
    assert result["inference_eligibility"] == "unknown"
    method, path, values, headers = calls[0]
    assert (method, path) == ("POST", oauth.TOKEN_PATH)
    assert values == {"grant_type": ["refresh_token"], "client_id": ["oaiapp_test"],
                      "refresh_token": ["synthetic-refresh"], "resource": [oauth.RESOURCE]}
    assert "scope" not in values
    saved = json.loads(records[oauth.ACCOUNT_INDEX])["oaiapp_test"]
    assert saved["access_token"] == "rotated-access" and saved["refresh_token"] == "rotated-refresh"
    assert "rotated-refresh" not in json.dumps(result)


def test_inference_token_requires_active_account_scope_and_returns_no_summary_secret(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    _saved_account(manager, expires_at=int(time.time()) + 1800)
    oauth.set_secret(oauth.ACTIVE_ACCOUNT_NAME, "oaiapp_test")
    token, client_id = manager.inference_access_token()
    assert (token, client_id) == ("synthetic-access", "oaiapp_test")
    assert "synthetic-access" not in json.dumps(manager.accounts())
    saved = manager._accounts_raw()["oaiapp_test"]
    saved["scopes"] = ["openid"]
    records[oauth.ACCOUNT_INDEX] = json.dumps({"oaiapp_test": saved})
    with pytest.raises(oauth.ChatGPTAuthError, match="not authorised"):
        manager.inference_access_token()


def test_pinned_inference_token_does_not_follow_later_account_switch(monkeypatch):
    install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    _saved_account(manager, client_id="oaiapp_test", expires_at=int(time.time()) + 1800)
    _saved_account(manager, client_id="oaiapp_other", expires_at=int(time.time()) + 1800)
    oauth.set_secret(oauth.ACTIVE_ACCOUNT_NAME, "oaiapp_other")

    assert manager.active_account_client_id() == "oaiapp_other"
    assert manager.inference_access_token("oaiapp_test") == ("synthetic-access", "oaiapp_test")


def test_inference_token_refreshes_near_expiry_and_rejects_expired_without_refresh(monkeypatch):
    install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    _saved_account(manager, expires_at=int(time.time()) + 60)
    oauth.set_secret(oauth.ACTIVE_ACCOUNT_NAME, "oaiapp_test")
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: {
        "access_token": "refreshed-access", "refresh_token": "refreshed-refresh",
        "token_type": "Bearer", "expires_in": 3600,
    })
    assert manager.inference_access_token()[0] == "refreshed-access"

    manager._save_account({**manager._accounts_raw()["oaiapp_test"], "expires_at": int(time.time()) - 1,
                           "access_token": "expired-access", "refresh_token": None})
    with pytest.raises(oauth.ChatGPTAuthError, match="sign in again"):
        manager.inference_access_token()


@pytest.mark.parametrize("expires_in", [True, "3600", 0, 3601])
def test_refresh_rejects_non_integer_or_out_of_range_expiry_without_rotating(monkeypatch, expires_in):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    _saved_account(manager)
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: {
        "access_token": "uncommitted-access", "refresh_token": "uncommitted-refresh",
        "token_type": "Bearer", "expires_in": expires_in,
    })
    with pytest.raises(oauth.ChatGPTAuthError, match="refresh response was invalid"):
        manager.refresh_account("oaiapp_test")
    saved = json.loads(records[oauth.ACCOUNT_INDEX])["oaiapp_test"]
    assert saved["access_token"] == "synthetic-access"
    assert saved["refresh_token"] == "synthetic-refresh"


def test_concurrent_refresh_serializes_rotating_token_and_reuses_latest(monkeypatch):
    install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    _saved_account(manager)
    calls = []

    def exchange(_method, _path, body, _headers):
        calls.append(urllib.parse.parse_qs(body.decode())["refresh_token"][0])
        return {"access_token": "rotated-access", "refresh_token": "rotated-refresh", "token_type": "Bearer", "expires_in": 3600}

    monkeypatch.setattr(oauth, "_https_json", exchange)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _index: manager.refresh_account("oaiapp_test"), range(2)))
    assert calls == ["synthetic-refresh"]
    assert {result["refresh_status"] for result in results} == {"refreshed", "already_fresh"}


def test_refresh_account_lock_is_shared_between_backend_processes(monkeypatch):
    from omnix.config import data_dir
    from omnix.worker_lock import WorkerLock

    install_memory_secrets(monkeypatch)
    client_id = "oaiapp_cross_process"
    lock_name = "chatgpt-oauth-" + __import__("hashlib").sha256(("account:" + client_id).encode("ascii")).hexdigest()
    other_process_lock = WorkerLock(data_dir() / lock_name)
    assert other_process_lock.acquire()
    try:
        with pytest.raises(oauth.ChatGPTAuthError, match="updated elsewhere"):
            with oauth._process_account_lock(client_id, timeout=0.02):
                pytest.fail("refresh lock must not be acquired while another process owns it")
    finally:
        other_process_lock.close()
    with oauth._process_account_lock(client_id, timeout=0.02):
        pass


def test_terminal_refresh_error_clears_tokens_but_keeps_registration_for_reconnect(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    _saved_account(manager)
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        oauth.ChatGPTAuthError("safe message", oauth_code="invalid_grant")))
    result = manager.refresh_account("oaiapp_test")
    assert result["refresh_status"] == "reauthorization_required"
    saved = json.loads(records[oauth.ACCOUNT_INDEX])["oaiapp_test"]
    assert saved["reauthorization_required"] is True
    assert saved["subject"] == "subject" and saved["client_id"] == "oaiapp_test"
    assert saved["access_token"] is None and saved["refresh_token"] is None
    assert manager.accounts()[0]["credential_state"] == "reauthorization_required"


def test_transient_refresh_failure_preserves_rotating_credentials(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    _saved_account(manager)
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        oauth.ChatGPTAuthError("temporarily unavailable", retryable=True)))
    with pytest.raises(oauth.ChatGPTAuthError):
        manager.refresh_account("oaiapp_test")
    saved = json.loads(records[oauth.ACCOUNT_INDEX])["oaiapp_test"]
    assert saved["refresh_token"] == "synthetic-refresh"
    assert saved["access_token"] == "synthetic-access"


def test_remote_revoke_retries_one_server_failure_with_bounded_backoff(monkeypatch):
    monkeypatch.setattr(oauth, "_https_json", lambda method, path: {
        "revocation_endpoint": "https://auth.openai.com/api/accounts/oauth/revoke"
    })
    statuses = iter([503, 200])
    calls = []
    def pinned_request(method, path, body, headers):
        calls.append((method, path, urllib.parse.parse_qs(body.decode()), headers))
        return next(statuses), b""
    monkeypatch.setattr(oauth, "_https_request", pinned_request)
    monkeypatch.setattr(oauth.time, "sleep", lambda _seconds: None)
    assert oauth._revoke_refresh_token("oaiapp_test", "synthetic-refresh") is True
    assert len(calls) == 2
    assert calls[0][2] == {"token": ["synthetic-refresh"], "token_type_hint": ["refresh_token"], "client_id": ["oaiapp_test"]}


def test_revocation_metadata_cannot_redirect_tokens_to_another_host(monkeypatch):
    monkeypatch.setattr(oauth, "_https_json", lambda *_args, **_kwargs: {
        "revocation_endpoint": "https://attacker.invalid/revoke"
    })
    monkeypatch.setattr(oauth, "_https_request", lambda *_args, **_kwargs: pytest.fail("untrusted endpoint must not be called"))
    assert oauth._revoke_refresh_token("oaiapp_test", "synthetic-refresh") is False


def test_account_switch_keeps_distinct_registrations_even_for_same_email(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    manager._save_account({"client_id": "oaiapp_first", "subject": "first-subject", "email": "same@example.invalid",
                           "access_token": "first-access", "refresh_token": None, "id_token": "first-id", "scopes": ["openid"]})
    manager._save_account({"client_id": "oaiapp_second", "subject": "second-subject", "email": "same@example.invalid",
                           "access_token": "second-access", "refresh_token": None, "id_token": "second-id", "scopes": ["openid"]})
    assert {item["client_id"] for item in manager.accounts()} == {"oaiapp_first", "oaiapp_second"}
    assert len(json.loads(records[oauth.ACCOUNT_INDEX])) == 2


def test_active_profile_switch_does_not_change_authorization_or_inference_state(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    manager._save_account({"client_id": "oaiapp_first", "subject": "first", "email": "same@example.invalid",
                           "access_token": "first-access", "refresh_token": None, "id_token": "first-id", "scopes": ["openid"]})
    manager._save_account({"client_id": "oaiapp_second", "subject": "second", "email": "same@example.invalid",
                           "access_token": "second-access", "refresh_token": None, "id_token": "second-id", "scopes": ["openid", "chatgpt.tokens.use.direct"]})
    assert not any(item["active"] for item in manager.accounts())
    assert manager.select_account("oaiapp_first") == {"client_id": "oaiapp_first", "active": True}
    assert [(item["client_id"], item["active"]) for item in manager.accounts()] == [
        ("oaiapp_first", True), ("oaiapp_second", False)]
    manager.select_account("oaiapp_second")
    accounts = manager.accounts()
    assert [(item["client_id"], item["active"]) for item in accounts] == [
        ("oaiapp_first", False), ("oaiapp_second", True)]
    assert accounts[0]["inference_authorized"] is False and accounts[0]["inference_available_in_strict_free"] is False
    assert accounts[1]["inference_authorized"] is True and accounts[1]["inference_eligibility"] == "unknown"
    assert records[oauth.ACTIVE_ACCOUNT_NAME] == "oaiapp_second"


def test_active_profile_selection_rejects_unknown_registration(monkeypatch):
    install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()
    with pytest.raises(oauth.ChatGPTAuthError, match="registration was not found"):
        manager.select_account("oaiapp_missing")


def test_concurrent_account_registration_preserves_shared_credential_index(monkeypatch):
    records = install_memory_secrets(monkeypatch)
    manager = oauth.ChatGPTOAuth()

    def save(client_id):
        manager._save_account({"client_id": client_id, "subject": client_id, "email": None,
                               "access_token": "synthetic-access", "refresh_token": None,
                               "id_token": "synthetic-id", "scopes": ["openid"]})

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(save, ("oaiapp_parallel_one", "oaiapp_parallel_two")))
    assert set(json.loads(records[oauth.ACCOUNT_INDEX])) == {"oaiapp_parallel_one", "oaiapp_parallel_two"}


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

        def cancel(self, flow_id):
            assert flow_id == "synthetic-flow"
            return {"flow_id": flow_id, "status": "cancelled", "message": "fixture", "cancelled": True}

        def disconnect(self, client_id):
            assert client_id == "oaiapp_synthetic"
            return False

        def refresh_account(self, client_id):
            assert client_id == "oaiapp_synthetic"
            return {"client_id": client_id, "refresh_status": "refreshed"}

        def select_account(self, client_id):
            assert client_id == "oaiapp_synthetic"
            return {"client_id": client_id, "active": True}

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
        assert request("/v1/chatgpt/accounts/select", {"client_id": "oaiapp_synthetic"})["active"] is True
        assert request("/v1/chatgpt/refresh", {"client_id": "oaiapp_synthetic"})["refresh_status"] == "refreshed"
        assert request("/v1/chatgpt/auth/start", {"request_plan": False, "client_id": None})["flow_id"] == "synthetic-flow"
        assert request("/v1/chatgpt/auth/status?flow_id=synthetic-flow")["status"] == "waiting"
        assert request("/v1/chatgpt/auth/cancel", {"flow_id": "synthetic-flow"})["cancelled"] is True
        assert request("/v1/chatgpt/disconnect", {"client_id": "oaiapp_synthetic"}) == {"disconnected": True, "remote_revoked": False}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)
