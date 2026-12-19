import json
import threading
import urllib.error
import urllib.request

import pytest

from omnix.desktop_server import DesktopServer, Handler
from omnix.integration_catalog import register_researched_integrations
from omnix.integration_history import integration_history
from omnix.integrations import IntegrationRegistry, IntegrationSpec
from omnix.store import Store


def test_history_is_scoped_paginated_and_never_checks_health(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    calls = []
    registry = IntegrationRegistry(store)
    registry.register(IntegrationSpec("fixture", "test", health_check=lambda: calls.append(1) or {}))
    registry.register(IntegrationSpec("other", "test"))
    for number in range(53):
        store.record_integration_event("fixture", "enabled", f"private fixture detail {number}")
        store.record_integration_event("other", "revoked", "private other detail")
    store.record_integration_event("fixture", "unknown-private-event", "private detail")
    first = integration_history(registry, "fixture")
    second = integration_history(registry, "fixture", first["next_before"])
    third = integration_history(registry, "fixture", second["next_before"])
    assert [len(page["events"]) for page in (first, second, third)] == [25, 25, 3]
    assert third["next_before"] is None
    events = first["events"] + second["events"] + third["events"]
    assert len({item["id"] for item in events}) == 53
    assert all(item["event"] == "enabled" and set(item) == {"id", "event", "created"} for item in events)
    assert "private" not in json.dumps(first) and calls == []
    for cursor in ("", "0", "-1", "1e3", "9223372036854775808", "1 OR 1=1"):
        with pytest.raises(ValueError):
            integration_history(registry, "fixture", cursor)
    with pytest.raises(KeyError):
        integration_history(registry, "unknown")
    with pytest.raises(ValueError):
        integration_history(registry, "../fixture")
    store.db.close()


def test_lifecycle_history_desktop_journey_is_authenticated(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "unit-test-token")
    server = DesktopServer(("127.0.0.1", 0), Handler)
    server.integrations.install("openwhispr")
    server.integrations.enable("openwhispr")
    server.integrations.revoke("openwhispr")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1/integrations"
    headers = {"Origin": "tauri://localhost", "Authorization": "Bearer unit-test-token"}
    def request(path, auth=True):
        req = urllib.request.Request(base + path, headers=headers if auth else {})
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            request("/openwhispr/history", False)
        assert denied.value.code == 401
        page = request("/openwhispr/history")
        assert page["name"] == "openwhispr" and page["next_before"] is None
        assert [item["event"] for item in page["events"]] == ["revoked", "enabled", "installed"]
        for path, status in (("/missing/history", 404), ("/openwhispr/history?before=0", 400),
                             ("/openwhispr/history?before=1&before=2", 400),
                             ("/openwhispr/history?other=1", 400)):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                request(path)
            assert invalid.value.code == status
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
