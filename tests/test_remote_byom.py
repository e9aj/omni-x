import json

import pytest
from types import SimpleNamespace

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


def test_managed_inference_requires_global_policy_and_exact_approval(monkeypatch):
    store = Store()
    store.row.update(execution_policy="managed", permissions=["inference"])
    settings = SimpleNamespace(mode="FREE", allow_paid=False, max_cost_usd=0)
    monkeypatch.setattr(remote_byom, "get_secret", lambda _: pytest.fail("secret read under strict free"))
    with pytest.raises(remote_byom.RemoteModelError, match="paid access"):
        remote_byom.infer(store, store.row["id"], "model", "private fixture", lambda _: True, lambda: settings, lambda *_: None)
    settings.mode, settings.allow_paid, settings.max_cost_usd = "SMART", True, 1.0
    with pytest.raises(remote_byom.RemoteModelError, match="denied"):
        remote_byom.infer(store, store.row["id"], "model", "private fixture", lambda _: False, lambda: settings, lambda *_: None)
    store.row.pop("execution_policy")
    with pytest.raises(remote_byom.RemoteModelError, match="Managed"):
        remote_byom.infer(store, store.row["id"], "model", "private fixture", lambda _: True, lambda: settings, lambda *_: None)


def test_managed_inference_scopes_credential_and_audits_before_dispatch(monkeypatch):
    store = Store()
    store.row.update(execution_policy="managed", permissions=["inference"])
    settings = SimpleNamespace(mode="SMART", allow_paid=True, max_cost_usd=1.0)
    calls = []
    monkeypatch.setattr(remote_byom, "get_secret", lambda _: "synthetic-secret")
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            assert endpoint == "https://models.example/v1/chat/completions" and hosts == ("models.example",)
        def request(self, method, body, headers, max_bytes):
            assert calls == ["audit"] and method == "POST"
            assert headers["Authorization"] == "Bearer synthetic-secret"
            payload = json.loads(body)
            assert payload["max_tokens"] == 256 and "tools" not in payload
            return 200, json.dumps({"choices": [{"message": {"content": "fixture answer"}}], "usage": {"prompt_tokens": 4, "completion_tokens": 2}}).encode()
    monkeypatch.setattr(remote_byom, "PinnedHTTP", Transport)
    prompts = []
    result = remote_byom.infer(store, store.row["id"], "model", "private fixture", lambda action: prompts.append(action) or True,
                                lambda: settings, lambda event, detail: calls.append("audit"))
    assert result["answer"] == "fixture answer" and result["usage"]["prompt_tokens"] == 4
    assert "private fixture" not in prompts[0] and "cannot enforce" in prompts[0]
    assert "synthetic-secret" not in str(result)


def test_managed_inference_rechecks_global_policy_and_requires_audit(monkeypatch):
    store = Store()
    store.row.update(execution_policy="managed", permissions=["inference"])
    settings = SimpleNamespace(mode="SMART", allow_paid=True, max_cost_usd=1.0)
    monkeypatch.setattr(remote_byom, "get_secret", lambda _: "synthetic-secret")
    monkeypatch.setattr(remote_byom, "PinnedHTTP", lambda *_args, **_kwargs: pytest.fail("dispatch preparation reached"))
    def revoke(_action):
        settings.allow_paid = False
        return True
    with pytest.raises(remote_byom.RemoteModelError, match="paid access"):
        remote_byom.infer(store, store.row["id"], "model", "fixture", revoke, lambda: settings, lambda *_: None)

    settings.allow_paid = True
    class Transport:
        def __init__(self, *_args, **_kwargs): pass
        def request(self, *_args, **_kwargs): pytest.fail("dispatched without audit")
    monkeypatch.setattr(remote_byom, "PinnedHTTP", Transport)
    def fail_audit(*_args):
        raise OSError("audit unavailable")
    with pytest.raises(OSError, match="audit unavailable"):
        remote_byom.infer(store, store.row["id"], "model", "fixture", lambda _: True, lambda: settings, fail_audit)


def test_managed_inference_revoked_during_approval_never_reads_credential(monkeypatch):
    store = Store()
    store.row.update(execution_policy="managed", permissions=["inference"])
    settings = SimpleNamespace(mode="SMART", allow_paid=True, max_cost_usd=1.0)
    monkeypatch.setattr(remote_byom, "get_secret", lambda _: pytest.fail("secret read after revocation"))
    def revoke(_action):
        store.row["revoked"] = True
        return True
    with pytest.raises(remote_byom.RemoteModelError, match="revoked"):
        remote_byom.infer(store, store.row["id"], "model", "fixture", revoke, lambda: settings, lambda *_: None)
