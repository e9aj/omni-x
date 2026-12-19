"""Current-vault search does not reuse stale, cross-vault database entries."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.brain import MarkdownVault
from omnix.desktop_server import Handler
from omnix.semantic_index import search_current_notes
from omnix.store import Store


def test_current_search_uses_matching_notes_and_context(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("python.md", "First paragraph. " + "x " * 180 + "Python release checklist")
    vault.write("garden.md", "Tomatoes and herbs")
    results = search_current_notes(vault, "python release")
    assert [item["path"] for item in results["results"]] == ["python.md"]
    assert "Python release" in results["results"][0]["snippet"]
    assert search_current_notes(vault, "unrelated")["results"] == []
    with pytest.raises(ValueError):
        search_current_notes(vault, "!!!")


def test_authenticated_search_ignores_persisted_other_vault_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("current.md", "Current project notes")
    store = Store()
    store.upsert_embedding("other-vault.md", "brain-note-local", "project", [1.0] * 128)
    store.db.close()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/brain/semantic-search?q=project", headers={"Authorization": "Bearer synthetic-token", "Origin": "tauri://localhost"})
        with urllib.request.urlopen(req, timeout=3) as response:
            result = json.load(response)
        assert [item["path"] for item in result["results"]] == ["current.md"]
        assert result["method"] == "local-keyword-ranking"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_authenticated_universal_search_combines_vault_and_local_records(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    store = Store()
    session_id = store.new_session("Coastal planning")
    store.add_message(session_id, "user", "Searchable coastal risk discussion")
    store.db.close()
    MarkdownVault(tmp_path / "vault").write("projects/coastal/overview.md", "Searchable coastal project notes")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1/brain/universal-search?q=coastal"
        req = urllib.request.Request(url, headers={"Authorization": "Bearer synthetic-token", "Origin": "tauri://localhost"})
        with urllib.request.urlopen(req, timeout=3) as response:
            result = json.load(response)
        assert {item["entity"] for item in result["results"]} >= {"conversation", "note"}
        assert next(item for item in result["results"] if item["entity"] == "conversation")["reference"] == session_id
        assert result["method"] == "local-keyword-search"
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=3)
        assert error.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_authenticated_memory_search_detail_returns_only_the_requested_local_record(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    store = Store()
    store.remember("project / plan", "Synthetic memory value")
    store.remember("other", "must not be returned")
    store.db.close()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1/memory/item?key=project%20%2F%20plan"
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=3)
        assert error.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": "Bearer synthetic-token", "Origin": "tauri://localhost"})
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = json.load(response)
        assert payload["memory"]["key"] == "project / plan"
        assert payload["memory"]["value"] == "Synthetic memory value"
        assert "other" not in json.dumps(payload)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_current_search_reports_skipped_notes_and_scan_limit():
    class SyntheticVault:
        def list_notes(self):
            return [{"path": f"note-{index}.md"} for index in range(251)]

        def read(self, path):
            if path == "note-0.md":
                raise ValueError("note unavailable")
            return "fixture searchable text"

    result = search_current_notes(SyntheticVault(), "searchable")
    assert result["truncated"] is True
    assert result["skipped"] == 1
    assert len(result["results"]) == 20

def test_current_and_universal_search_redact_note_credentials_before_slicing(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("fixture.md", "Project release " + "x" * 180 + " api_key=synthetic-sensitive-value " + "y" * 100)
    direct = search_current_notes(vault, "project release")["results"][0]["snippet"]
    assert "synthetic-sensitive-value" not in direct
    assert "[redacted]" in direct
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1/brain/universal-search?q=project%20release"
        request = urllib.request.Request(url, headers={"Authorization": "Bearer synthetic-token", "Origin": "tauri://localhost"})
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = json.load(response)
        note = next(item for item in payload["results"] if item["entity"] == "note")
        assert "[redacted]" in note["snippet"]
        assert "synthetic-sensitive-value" not in json.dumps(payload)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
