import base64
import hashlib
import json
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
    class Response:
        status = 302
        def read(self, _size):
            pytest.fail("redirect response was read")
    class Connection:
        def __init__(self, host, timeout):
            calls.append((host, timeout))
        def request(self, method, path, body, headers):
            calls.append((method, path, json.loads(body)))
        def getresponse(self):
            return Response()
        def close(self):
            pass
    monkeypatch.setattr(oauth.http.client, "HTTPSConnection", Connection)
    with pytest.raises(oauth.OAuthError, match="exchange failed"):
        oauth.exchange_code("synthetic-code", "x" * 43)
    assert calls[0] == ("openrouter.ai", 10)
    assert calls[1][0:2] == ("POST", "/api/v1/auth/keys")
    assert calls[1][2]["code_challenge_method"] == "S256"


def test_exchange_validates_bounded_success_response(monkeypatch):
    class Response:
        status = 200
        def read(self, limit):
            assert limit == 65537
            return b'{"key":"synthetic-key"}'
    class Connection:
        def __init__(self, *_args, **_kwargs): pass
        def request(self, *_args, **_kwargs): pass
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr(oauth.http.client, "HTTPSConnection", Connection)
    assert oauth.exchange_code("synthetic-code", "v" * 43) == "synthetic-key"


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
