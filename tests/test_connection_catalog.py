import json
import sqlite3
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.connection_catalog import validate_connection
from omnix.desktop_server import Handler
from omnix.store import Store
from omnix.task_service import TaskService


def declaration(**changes):
    return {**{"name": "Local model", "kind": "model", "protocol": "openai-compatible", "endpoint": "http://127.0.0.1:1234/v1", "auth": "bearer", "billing": "unknown", "permissions": ["discover"]}, **changes}


@pytest.mark.parametrize("endpoint", ["http://example.com/v1", "https://user:secret@example.com/v1", "https://example.com/v1?token=secret", "https://example.com/#secret", "https://example.com:99999", "http://localhost:1234/v1", "https://example.com\\@attacker/v1"])
def test_rejects_unsafe_metadata_endpoints(endpoint):
    with pytest.raises(ValueError):
        validate_connection(declaration(endpoint=endpoint))


def test_metadata_validation_rejects_unknown_fields_and_permissions():
    with pytest.raises(ValueError):
        validate_connection(declaration(secret="not-stored"))
    with pytest.raises(ValueError):
        validate_connection(declaration(permissions=["delegate", "unrestricted"]))
    assert validate_connection(declaration(endpoint="https://example.com/v1"))[0] == "Local model"


def test_connection_policy_defaults_and_compatibility(tmp_path):
    _, metadata = validate_connection(declaration())
    assert metadata["execution_policy"] == "strict-free"
    for policy in ("strict-free", "managed", "discovery-only"):
        assert validate_connection(declaration(execution_policy=policy))[1]["execution_policy"] == policy
    assert validate_connection(declaration(kind="agent", execution_policy="external-delegation"))[1]["execution_policy"] == "external-delegation"
    for changes in ({"execution_policy": "external-delegation"}, {"kind": "agent", "execution_policy": "managed"}, {"execution_policy": "invalid"}, {"execution_policy": None}):
        with pytest.raises(ValueError):
            validate_connection(declaration(**changes))
    store = Store(tmp_path / "legacy.sqlite")
    try:
        legacy = dict(metadata)
        legacy.pop("execution_policy")
        ident = store.save_connection("Legacy", legacy)
        assert next(row for row in store.custom_connections() if row["id"] == ident)["execution_policy"] == "strict-free"
    finally:
        store.db.close()


def test_existing_database_is_backed_up_before_connection_migration(tmp_path):
    path = tmp_path / "legacy.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE legacy (value TEXT)")
    db.execute("INSERT INTO legacy VALUES ('fixture')")
    db.commit()
    db.close()
    store = Store(path)
    try:
        backups = list(tmp_path.glob("legacy.sqlite.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert backup.execute("SELECT value FROM legacy").fetchone()[0] == "fixture"
    finally:
        store.db.close()


def test_connection_api_is_authenticated_inert_and_revocable(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-connection-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = TaskService(Settings(), store=Store(tmp_path / "state.sqlite"))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/connections"
    headers = {"Authorization": "Bearer synthetic-connection-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url), timeout=5)
        assert denied.value.code == 401
        request = urllib.request.Request(url, data=json.dumps(declaration()).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=5) as response:
            ident = json.load(response)["id"]
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as response:
            row = json.load(response)["connections"][0]
        assert row["id"] == ident and row["status"] == "metadata-only" and not row["revoked"]
        request = urllib.request.Request(url + "/" + ident, data=b'{"action":"revoke"}', headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response)["revoked"] is True
        assert server.tasks.store.custom_connections()[0]["revoked"] is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        server.tasks.close()
        server.tasks.store.db.close()
