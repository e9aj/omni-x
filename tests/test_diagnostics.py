"""On-demand diagnostics must remain authenticated and content-free."""

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.desktop_server import Handler
from omnix.store import Store


def test_diagnostics_are_authenticated_and_exclude_private_content(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-diagnostics-token")
    store = Store()
    session = store.new_session("private fixture")
    store.add_message(session, "user", "synthetic-private-message")
    queued = store.add_queued_message(session, "synthetic-private-follow-up")
    store.claim_queued_message(session, queued["id"], queued["content"])
    store.mark_queued_message_for_review(session, queued["id"])
    store.db.execute("INSERT INTO jobs(id,prompt,state,created,updated,error) VALUES (?,?,?,?,?,?)",
                     ("synthetic-job", "synthetic-private-prompt", "queued", time.time(), time.time(), "synthetic-private-error"))
    store.db.commit()
    store.db.close()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/diagnostics"
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url, timeout=3)
        assert denied.value.code == 401
        headers = {"Authorization": "Bearer synthetic-diagnostics-token", "Origin": "tauri://localhost"}
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=3) as response:
            payload = json.load(response)
        assert payload["diagnostics"]["database_check"] == "passed"
        assert payload["diagnostics"]["queued_jobs"] == 1
        assert payload["diagnostics"]["queue_items_needing_review"] == 1
        assert set(payload["diagnostics"]) == {"version", "captured_at", "database_check", "queued_jobs", "running_jobs", "active_goals", "queue_items_needing_review"}
        assert "synthetic-private" not in json.dumps(payload)
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=3)
