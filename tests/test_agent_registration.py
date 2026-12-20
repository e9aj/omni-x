import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor

import pytest

from omnix.agent_registration import register_reviewed_agent
from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.task_service import TaskService
from omnix.connection_catalog import validate_reviewed_agent_registration
from omnix.store import Store


def candidate(**changes):
    return {"name": "Example agent", "endpoint": "https://example.com/.well-known/agent-card.json",
            "kind": "agent", "protocol": "a2a", "auth": "none", "billing": "unknown",
            "execution_policy": "discovery-only", "permissions": ["discover"], **changes}


@pytest.mark.parametrize("changes", [
    {"endpoint": "http://127.0.0.1/card"}, {"endpoint": "https://user:secret@example.com/card"},
    {"endpoint": "https://example.com/card?"}, {"endpoint": "https://example.com/card#"},
    {"endpoint": "https://example.com/card?key=secret"}, {"endpoint": "https://example.com/#fragment"},
    {"endpoint": "https://example.com/password=example"}, {"name": "password=example"},
    {"name": "name\u202e"}, {"permissions": ["discover", "delegate"]},
    {"execution_policy": "external-delegation"}, {"billing": "free"}, {"protocol": "mcp"},
])
def test_reviewed_registration_rejects_unsafe_or_authoritative_metadata(changes):
    with pytest.raises(ValueError):
        validate_reviewed_agent_registration(candidate(**changes))


def test_registration_is_local_and_rejects_existing_normalised_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: pytest.fail("network lookup"))
    store = Store(tmp_path / "catalogue.sqlite")
    try:
        ident = register_reviewed_agent(store, candidate(endpoint="https://EXAMPLE.com:443/.well-known/agent-card.json"))
        row = store.custom_connections()[0]
        assert row["id"] == ident and row["endpoint"] == candidate()["endpoint"]
        with pytest.raises(ValueError, match="already uses"):
            register_reviewed_agent(store, candidate(name="Other"))
        with pytest.raises(ValueError, match="already uses"):
            register_reviewed_agent(store, candidate(name="EXAMPLE AGENT", endpoint="https://other.example/card"))
        assert store.revoke_connection(ident)
        assert register_reviewed_agent(store, candidate()) != ident
    finally:
        store.db.close()


def test_concurrent_reviewed_registrations_cannot_duplicate(tmp_path):
    path = tmp_path / "concurrent.sqlite"
    stores = [Store(path), Store(path)]
    barrier = threading.Barrier(2)

    def register(store):
        barrier.wait(timeout=5)
        try:
            return register_reviewed_agent(store, candidate())
        except ValueError:
            return None

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(register, stores))
        assert sum(result is not None for result in results) == 1
        assert len(stores[0].custom_connections()) == 1
    finally:
        for store in stores:
            store.db.close()


def test_malformed_existing_metadata_fails_closed(tmp_path):
    store = Store(tmp_path / "malformed.sqlite")
    try:
        store.save_connection("Existing", {"endpoint": "https://user:secret@example.com"})
        with pytest.raises(ValueError, match="could not be verified"):
            register_reviewed_agent(store, candidate())
    finally:
        store.db.close()


def test_reviewed_registration_api_requires_auth_and_rejects_duplicate(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-registration-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = TaskService(Settings(), store=Store(tmp_path / "api.sqlite"))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/connections"
    data = json.dumps({"reviewed_agent_registration": candidate()}).encode()
    headers = {"Authorization": "Bearer synthetic-registration-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5)
        assert denied.value.code == 401
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=5) as response:
            ident = json.load(response)["id"]
        with pytest.raises(urllib.error.HTTPError) as duplicate:
            urllib.request.urlopen(request, timeout=5)
        assert duplicate.value.code == 400
        assert [row["id"] for row in server.tasks.store.custom_connections()] == [ident]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        server.tasks.close()
        server.tasks.store.db.close()
