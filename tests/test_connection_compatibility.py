"""Local-only compatibility review must never contact services or read secrets."""
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from omnix import a2a_discovery, local_byom, remote_byom
from omnix.connection_compatibility import connection_compatibility
from omnix.store import Store


def settings(mode="FREE", paid=False, limit=0):
    return SimpleNamespace(mode=mode, allow_paid=paid, max_cost_usd=limit)


def save(store, **changes):
    return store.save_connection("Fixture", {
        "kind": "model", "protocol": "openai-compatible", "endpoint": "http://127.0.0.1:1234/v1",
        "auth": "none", "billing": "free", "permissions": ["discover", "inference"],
        "execution_policy": "strict-free", **changes,
    })


def test_transport_review_is_local_and_reflects_policy(tmp_path, monkeypatch):
    store = Store(tmp_path / "fixture.sqlite")
    def forbidden(*args, **kwargs):
        pytest.fail("secret or network access during compatibility review")
    monkeypatch.setattr(local_byom, "_request", forbidden)
    monkeypatch.setattr(remote_byom, "get_secret", forbidden)
    monkeypatch.setattr(remote_byom, "PinnedHTTP", forbidden)
    monkeypatch.setattr(a2a_discovery, "get_secret", forbidden)
    monkeypatch.setattr(a2a_discovery, "PinnedHTTP", forbidden)
    try:
        local = save(store)
        review = connection_compatibility(store, local, settings())
        assert review["operations"]["infer"]["state"] == "approval_required"
        assert review["operations"]["delegate"]["state"] == "unsupported"
        assert not any(review[key] for key in ("credential_checked", "remote_verified", "approval_granted"))
        restricted = save(store, execution_policy="discovery-only")
        assert connection_compatibility(store, restricted, settings())["operations"]["infer"]["reason"] == "discovery_only"
        with pytest.raises(local_byom.LocalModelError, match="policy"):
            local_byom.infer(store, restricted, "fixture", "fixture", forbidden)
        remote = save(store, endpoint="https://models.example/v1", auth="bearer",
                      billing="api", execution_policy="managed")
        assert connection_compatibility(store, remote, settings())["operations"]["infer"]["reason"] == "paid_mode_required"
        assert connection_compatibility(store, remote, settings("SMART", True, 1))["operations"]["infer"]["state"] == "approval_required"
        assert connection_compatibility(store, remote, settings("SMART", True, float("nan")))["operations"]["infer"]["state"] == "blocked"
        unsupported = save(store, endpoint="http://127.0.0.1:1234/other")
        assert connection_compatibility(store, unsupported, settings())["operations"]["discover"]["reason"] == "transport_configuration"
        private = save(store, endpoint="https://192.168.0.1/v1", auth="bearer", billing="api")
        assert connection_compatibility(store, private, settings())["operations"]["discover"]["reason"] == "transport_configuration"
        agent = save(store, kind="agent", protocol="a2a", endpoint="https://agent.example/card",
                     auth="bearer", permissions=["discover", "delegate"], execution_policy="external-delegation")
        assert connection_compatibility(store, agent, settings())["operations"]["delegate"]["reason"] == "nonfree_mode_required"
        assert connection_compatibility(store, agent, settings("SMART"))["operations"]["delegate"]["state"] == "approval_required"
        store.revoke_connection(agent)
        assert connection_compatibility(store, agent, settings())["operations"]["discover"]["reason"] == "revoked"
        with pytest.raises(ValueError):
            connection_compatibility(store, "../bad", settings())
    finally:
        store.db.close()


def test_compatibility_endpoint_requires_authentication(monkeypatch, tmp_path):
    from omnix.desktop_server import DesktopServer, Handler
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "compatibility-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    ident = save(server.tasks.store)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/connections/{ident}/compatibility"
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url, timeout=3)
        assert denied.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": "Bearer compatibility-fixture-token",
                                                       "Origin": "tauri://localhost"})
        with urllib.request.urlopen(request, timeout=3) as response:
            result = json.load(response)
        assert result["connection_id"] == ident and result["remote_verified"] is False
        assert result["operations"]["discover"]["state"] == "approval_required"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
