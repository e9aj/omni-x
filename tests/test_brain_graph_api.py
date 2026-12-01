import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.brain import MarkdownVault
from omnix.desktop_server import Handler


def test_graph_api_requires_auth_and_returns_repairable_local_links(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-graph-token")
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("team/index.md", "[[detail]] [[missing]]")
    vault.write("team/detail.md", "local fixture")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/brain/graph"
    try:
        with pytest.raises(urllib.error.HTTPError) as rejected:
            urllib.request.urlopen(url, timeout=5)
        assert rejected.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": "Bearer synthetic-graph-token", "Origin": "tauri://localhost"})
        with urllib.request.urlopen(request, timeout=5) as response:
            graph = json.load(response)
        assert graph["edges"] == [{"source": "team/index.md", "target": "team/detail.md"}]
        assert graph["unresolved"] == [{"source": "team/index.md", "target": "missing"}]
        assert graph["truncated"] is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_note_create_endpoint_never_replaces_existing_note(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-graph-token")
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("kept.md", "original")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/brain/notes/create"
    headers = {"Authorization": "Bearer synthetic-graph-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        request = urllib.request.Request(url, data=json.dumps({"path": "kept.md", "content": "replacement"}).encode(), headers=headers)
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(request, timeout=5)
        assert vault.read("kept.md") == "original"
        request = urllib.request.Request(url, data=json.dumps({"path": "new.md", "content": "[[kept]]"}).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response)["path"] == "new.md"
        assert {("new.md", "kept.md")} == {(e["source"], e["target"]) for e in vault.graph()["edges"]}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
