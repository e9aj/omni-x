"""Authenticated desktop-runtime fixture contract for the native shell."""

from __future__ import annotations

import json
import threading
import urllib.request

from omnix.brain import MarkdownVault
from omnix.desktop_server import DesktopServer, Handler


def _get(base: str, path: str, token: str) -> dict:
    request = urllib.request.Request(
        f"{base}{path}",
        headers={"Authorization": f"Bearer {token}", "Origin": "tauri://localhost"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


def test_authenticated_native_fixture_counts_and_persisted_workspaces(monkeypatch, tmp_path):
    token = "native-fixture-regression-token"
    vault_root = tmp_path / "Brain"
    monkeypatch.setenv("OMNIX_IPC_TOKEN", token)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(vault_root))
    vault = MarkdownVault(vault_root)
    for index in range(1, 121):
        target = f"fixture/note-{index}.md"
        related = f" [[fixture/note-{index - 1}.md]]" if index > 1 else ""
        vault.write(target, f"# Note {index}\nSynthetic native fixture{related}")

    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        notes = _get(base, "/v1/brain/notes", token)["notes"]
        graph = _get(base, "/v1/brain/graph", token)
        assert len(notes) == 120
        assert len(graph["nodes"]) == 120
        assert len(graph["edges"]) == 119
        assert graph["unresolved"] == []

        # The same authenticated runtime must expose persisted workspace
        # collections, even when a disposable profile starts empty.
        workforce = _get(base, "/v1/workforce", token)
        workflows = _get(base, "/v1/workflows", token)
        goals = _get(base, "/v1/goals", token)
        assert isinstance(workforce.get("workforce"), list)
        assert isinstance(workflows.get("workflows"), list)
        assert isinstance(goals.get("goals"), list)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
