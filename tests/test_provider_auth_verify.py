import json
from types import SimpleNamespace

import pytest

from omnix import cli, provider_auth


@pytest.mark.parametrize("provider,host,path,header", [
    ("openai", "api.openai.com", "/v1/models", "Authorization"),
    ("nvidia", "integrate.api.nvidia.com", "/v1/models", "Authorization"),
    ("anthropic", "api.anthropic.com", "/v1/models?limit=1", "x-api-key"),
])
def test_verify_uses_fixed_official_endpoint(monkeypatch, provider, host, path, header):
    requests = []
    monkeypatch.setattr(provider_auth, "get_secret", lambda _: "synthetic-credential")
    class Connection:
        def __init__(self, target, timeout):
            assert target == host and timeout == 5
        def request(self, method, target, headers):
            requests.append((method, target, headers))
        def getresponse(self):
            return SimpleNamespace(status=200, read=lambda limit: json.dumps({"data": []}).encode())
        def close(self):
            pass
    monkeypatch.setattr(provider_auth.http.client, "HTTPSConnection", Connection)
    provider_auth.verify_credential(provider)
    assert requests[0][0:2] == ("GET", path)
    assert "synthetic-credential" in requests[0][2][header]


def test_verification_requires_consent_before_access(monkeypatch):
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "_approve", lambda _: False)
    monkeypatch.setattr(provider_auth, "verify_credential", lambda _: pytest.fail("unexpected credential access"))
    assert cli.main(["provider-auth", "verify", "openai"]) == 1


def test_verify_sanitises_transport_errors(monkeypatch):
    monkeypatch.setattr(provider_auth, "get_secret", lambda _: "synthetic-credential")
    class Connection:
        def __init__(self, *_args, **_kwargs): pass
        def request(self, *_args, **_kwargs): raise OSError("synthetic-credential")
        def close(self): pass
    monkeypatch.setattr(provider_auth.http.client, "HTTPSConnection", Connection)
    with pytest.raises(provider_auth.CredentialCheckError) as caught:
        provider_auth.verify_credential("openai")
    assert "synthetic-credential" not in str(caught.value)
    assert caught.value.__cause__ is None


def test_verify_rejects_redirect_without_following(monkeypatch):
    connections = []
    monkeypatch.setattr(provider_auth, "get_secret", lambda _: "synthetic-credential")
    class Connection:
        def __init__(self, host, **_kwargs): connections.append(host)
        def request(self, *_args, **_kwargs): pass
        def getresponse(self): return SimpleNamespace(status=302)
        def close(self): pass
    monkeypatch.setattr(provider_auth.http.client, "HTTPSConnection", Connection)
    with pytest.raises(provider_auth.CredentialCheckError):
        provider_auth.verify_credential("openai")
    assert connections == ["api.openai.com"]
