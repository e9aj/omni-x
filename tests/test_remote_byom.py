import json

import pytest

from omnix import remote_byom


class Store:
    def __init__(self):
        self.row = {"id": "1234-abcd", "name": "fixture", "kind": "model", "protocol": "openai-compatible", "endpoint": "https://models.example/v1", "auth": "bearer", "billing": "unknown", "permissions": ["discover"], "revoked": False}

    def custom_connections(self):
        return [self.row.copy()]


def test_scoped_binding_and_approved_discovery(monkeypatch):
    store = Store()
    keys = {}
    monkeypatch.setattr(remote_byom, "set_secret", lambda key, value: keys.__setitem__(key, value))
    monkeypatch.setattr(remote_byom, "get_secret", lambda key: keys.get(key))
    remote_byom.bind(store, store.row["id"], "synthetic-secret")
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            assert endpoint == "https://models.example/v1/models"
            assert hosts == ("models.example",)
        def request(self, method, headers, max_bytes):
            assert method == "GET" and headers["Authorization"] == "Bearer synthetic-secret"
            assert max_bytes == 65536
            return 200, json.dumps({"data": [{"id": "fixture-model"}]}).encode()
    monkeypatch.setattr(remote_byom, "PinnedHTTP", Transport)
    result = remote_byom.health(store, store.row["id"], lambda _: True)
    assert result["models"] == ["fixture-model"]
    assert "synthetic-secret" not in str(result)
    store.row["endpoint"] = "https://other.example/v1"
    with pytest.raises(remote_byom.RemoteModelError, match="credential unavailable"):
        remote_byom.health(store, store.row["id"], lambda _: True)


def test_denial_or_revocation_prevents_secret_read_and_dispatch(monkeypatch):
    store = Store()
    monkeypatch.setattr(remote_byom, "get_secret", lambda _: pytest.fail("secret read"))
    monkeypatch.setattr(remote_byom, "PinnedHTTP", lambda *a, **kw: pytest.fail("network dispatched"))
    with pytest.raises(remote_byom.RemoteModelError, match="denied"):
        remote_byom.health(store, store.row["id"], lambda _: False)
    def revoke(_):
        store.row["revoked"] = True
        return True
    with pytest.raises(remote_byom.RemoteModelError, match="revoked"):
        remote_byom.health(store, store.row["id"], revoke)


@pytest.mark.parametrize("endpoint", ["http://example.com/v1", "https://example.com/v1?key=x", "https://user:pass@example.com/v1", "https://example.com/other"])
def test_binding_rejects_unscoped_endpoint(monkeypatch, endpoint):
    store = Store()
    store.row["endpoint"] = endpoint
    monkeypatch.setattr(remote_byom, "set_secret", lambda *a: pytest.fail("secret stored"))
    with pytest.raises(remote_byom.RemoteModelError):
        remote_byom.bind(store, store.row["id"], "synthetic")
