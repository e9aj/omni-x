import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest

from omnix import cli, openrouter_oauth as oauth


def test_pkce_challenge_is_s256_and_verifier_is_not_in_url():
    verifier, url = oauth.new_authorisation()
    query = parse_qs(urlsplit(url).query)
    assert verifier not in url
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"] == [base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()]
    assert "callback_url" not in query


def test_exchange_uses_fixed_origin_and_never_follows_redirect(monkeypatch):
    calls = []
    class Transport:
        def __init__(self, endpoint, allowed_hosts, timeout):
            calls.append((endpoint, allowed_hosts, timeout))
        def request(self, method, body, headers, max_bytes):
            calls.append((method, body, headers, max_bytes))
            return 302, b"must not follow or parse redirect"
    monkeypatch.setattr(oauth, "PinnedHTTP", Transport)
    with pytest.raises(oauth.OAuthError, match="exchange failed"):
        oauth.exchange_code("synthetic-code", "x" * 43)
    assert calls[0] == ("https://openrouter.ai/api/v1/auth/keys", ("openrouter.ai",), 10)
    assert calls[1][0] == "POST"
    assert b'"code_challenge_method": "S256"' in calls[1][1]
    assert calls[1][2] == {"Content-Type": "application/json", "Accept": "application/json"}
    assert calls[1][3] == 65536


def test_exchange_validates_bounded_success_response(monkeypatch):
    class Transport:
        def __init__(self, *_args, **_kwargs): pass
        def request(self, method, body, headers, max_bytes):
            assert method == "POST"
            assert b'synthetic-code' in body
            assert headers["Accept"] == "application/json"
            assert max_bytes == 65536
            return 200, b'{"key":"synthetic-key"}'
    monkeypatch.setattr(oauth, "PinnedHTTP", Transport)
    assert oauth.exchange_code("synthetic-code", "v" * 43) == "synthetic-key"


def test_exchange_suppresses_pinned_transport_errors(monkeypatch):
    class Transport:
        def __init__(self, *_args, **_kwargs): pass
        def request(self, *_args, **_kwargs):
            raise oauth.PinnedTransportError("synthetic DNS details")
    monkeypatch.setattr(oauth, "PinnedHTTP", Transport)
    with pytest.raises(oauth.OAuthError, match="exchange failed") as captured:
        oauth.exchange_code("synthetic-code", "v" * 43)
    assert "synthetic DNS details" not in str(captured.value)


def test_oauth_cli_approval_hidden_code_and_scoped_storage(monkeypatch, capsys):
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "_approve", lambda _: True)
    monkeypatch.setattr(cli, "_hidden_secret", lambda _: "synthetic-code")
    monkeypatch.setattr(oauth, "new_authorisation", lambda: ("x" * 43, "https://openrouter.ai/auth?fixture=1"))
    monkeypatch.setattr(oauth, "exchange_code", lambda code, verifier: "synthetic-key")
    stored = []
    monkeypatch.setattr(cli, "set_secret", lambda name, value: stored.append((name, value)))
    assert cli.main(["provider-auth", "oauth", "openrouter"]) == 0
    assert stored == [("OPENROUTER_API_KEY", "synthetic-key")]
    output = capsys.readouterr()
    assert "synthetic-code" not in output.out and "synthetic-key" not in output.out
    assert "credits" in output.out


def test_oauth_declined_does_not_create_or_exchange(monkeypatch):
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "_approve", lambda _: False)
    monkeypatch.setattr(oauth, "new_authorisation", lambda: pytest.fail("authorisation started"))
    assert cli.main(["provider-auth", "oauth", "openrouter"]) == 1


def test_desktop_oauth_manager_replaces_key_only_after_success(monkeypatch):
    manager = oauth.OpenRouterOAuthManager()
    monkeypatch.setattr(oauth, "has_secret", lambda _name: False)
    monkeypatch.setattr(oauth, "new_authorisation", lambda: ("v" * 43, "https://openrouter.ai/auth?fixture=1"))
    monkeypatch.setattr(oauth, "exchange_code", lambda code, verifier: "synthetic-new-key" if code == "synthetic-code" and verifier == "v" * 43 else pytest.fail("wrong PKCE exchange data"))
    stored = []
    monkeypatch.setattr(oauth, "set_secret", lambda name, value: stored.append((name, value)))
    flow = manager.start()
    assert manager.status()["credential_state"] == "not_connected"
    result = manager.complete(flow["flow_id"], "synthetic-code")
    assert result["connected"] is True
    assert result["inference_eligibility"] == "unknown"
    assert stored == [("OPENROUTER_API_KEY", "synthetic-new-key")]
    with pytest.raises(oauth.OAuthError, match="expired or was already used"):
        manager.complete(flow["flow_id"], "synthetic-code")


def test_desktop_oauth_manager_requires_explicit_account_replacement(monkeypatch):
    monkeypatch.setattr(oauth, "has_secret", lambda _name: True)
    monkeypatch.setattr(oauth, "new_authorisation", lambda: pytest.fail("replacement confirmation was required"))
    manager = oauth.OpenRouterOAuthManager()
    with pytest.raises(oauth.OAuthError, match="confirm replacement"):
        manager.start()
    monkeypatch.setattr(oauth, "new_authorisation", lambda: ("v" * 43, "https://openrouter.ai/auth?fixture=1"))
    flow = manager.start(replace_existing=True)
    assert manager.cancel(flow["flow_id"]) is True
    assert manager.cancel(flow["flow_id"]) is False


def test_desktop_oauth_expiration_does_not_exchange_code(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(oauth, "time", type("Clock", (), {"time": staticmethod(lambda: clock[0])})())
    monkeypatch.setattr(oauth, "has_secret", lambda _name: False)
    monkeypatch.setattr(oauth, "new_authorisation", lambda: ("v" * 43, "https://openrouter.ai/auth?fixture=1"))
    monkeypatch.setattr(oauth, "exchange_code", lambda *_args: pytest.fail("expired flow reached provider"))
    manager = oauth.OpenRouterOAuthManager()
    flow = manager.start()
    clock[0] += 601
    with pytest.raises(oauth.OAuthError, match="expired or was already used"):
        manager.complete(flow["flow_id"], "synthetic-code")


def test_desktop_oauth_status_and_signout_disclose_environment_and_remote_state(monkeypatch):
    manager = oauth.OpenRouterOAuthManager()
    monkeypatch.setattr(oauth, "has_secret", lambda _name: True)
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-env-key")
    status = manager.status()
    assert status == {
        "credential_state": "connected",
        "local_credential_present": True,
        "environment_credential_present": True,
        "inference_eligibility": "unknown",
    }
    monkeypatch.setattr(oauth, "delete_secret", lambda name: name == "OPENROUTER_API_KEY")
    result = manager.disconnect()
    assert result == {"local_credential_removed": True, "environment_credential_remains": True, "remote_revoked": False}


def test_desktop_oauth_storage_failure_never_returns_or_logs_new_key(monkeypatch, capsys):
    manager = oauth.OpenRouterOAuthManager()
    monkeypatch.setattr(oauth, "has_secret", lambda _name: False)
    monkeypatch.setattr(oauth, "new_authorisation", lambda: ("v" * 43, "https://openrouter.ai/auth?fixture=1"))
    monkeypatch.setattr(oauth, "exchange_code", lambda *_args: "synthetic-secret-key")
    monkeypatch.setattr(oauth, "set_secret", lambda *_args: (_ for _ in ()).throw(OSError("synthetic disk failure")))
    flow = manager.start()
    with pytest.raises(oauth.OAuthError, match="revoke it in OpenRouter") as captured:
        manager.complete(flow["flow_id"], "synthetic-code")
    assert "synthetic-secret-key" not in str(captured.value)
    assert "synthetic-secret-key" not in capsys.readouterr().out
