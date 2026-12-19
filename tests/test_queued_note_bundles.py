"""Controlled queue bundle persistence and authenticated re-verification."""
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.brain import MarkdownVault
from omnix.desktop_server import Handler
from omnix.queued_attachments import queued_note_references, resolve_queued_notes, verify_queued_notes
from omnix.store import Store


def test_bundle_validation_and_legacy_reference():
    def reference(path):
        return {"path": path, "sha256": "a" * 64, "bytes": 4000}

    single = resolve_queued_notes(["one.md"], reference)
    assert queued_note_references(single) == [single]
    bundle = resolve_queued_notes(["one.md", "two.md"], reference)
    assert bundle == {"version": 2, "notes": [reference("one.md"), reference("two.md")]}
    for paths in ([], ["a", "A"], ["a", "b", "c", "d"], ["a", "b", "c"], [None]):
        with pytest.raises(ValueError):
            resolve_queued_notes(paths, reference)
    for invalid in ({**single, "extra": True}, {**single, "bytes": True},
                    {"version": True, "notes": [single, single]},
                    {"version": 2, "notes": [single]}, {**single, "sha256": "bad"}):
        with pytest.raises(ValueError):
            queued_note_references(invalid)
    with pytest.raises(ValueError, match="changed"):
        verify_queued_notes(bundle, lambda path: {**reference(path), "sha256": "b" * 64})


def test_bundle_api_restart_stale_second_note_and_retry(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-bundle-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("one.md", "First synthetic café note")
    vault.write("two.md", "Second synthetic note")
    store = Store()
    session = store.new_session("Bundle fixture")
    store.db.close()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/sessions/{session}/queue"
    headers = {"Authorization": "Bearer synthetic-bundle-token", "Origin": "tauri://localhost"}

    def post(body, authenticated=True):
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers=headers if authenticated else {}, method="POST")
        with urllib.request.urlopen(req, timeout=3) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            post({"action": "add", "content": "Review", "attachment_paths": ["one.md", "two.md"]}, False)
        assert denied.value.code == 401
        denied.value.close()
        for paths in (["one.md", "../outside.md"], ["one.md", "one.md"], [], ["missing.md"]):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                post({"action": "add", "content": "Review", "attachment_paths": paths})
            assert invalid.value.code == 400
            invalid.value.close()
        item = post({"action": "add", "content": "Review both", "attachment_paths": ["two.md", "one.md"]})["item"]
        assert [note["path"] for note in item["attachment"]["notes"]] == ["two.md", "one.md"]
        with sqlite3.connect(tmp_path / "data" / "omnix.sqlite3") as db:
            raw = db.execute("SELECT attachment_json FROM session_message_queue WHERE id=?", (item["id"],)).fetchone()[0]
            assert "synthetic" not in raw and "café" not in raw
        vault.write("one.md", "Changed second selected note")
        with pytest.raises(urllib.error.HTTPError) as stale:
            post({"action": "claim", "id": item["id"], "content": item["content"]})
        assert stale.value.code == 400
        stale.value.close()
        assert post({"action": "remove", "id": item["id"]})["removed"]
        fresh = post({"action": "add", "content": "Review both", "attachment_paths": ["two.md", "one.md"]})["item"]
        assert post({"action": "claim", "id": fresh["id"], "content": fresh["content"]})["claimed"]
        assert post({"action": "review", "id": fresh["id"]})["updated"]
        vault.write("two.md", "Changed before retry")
        with pytest.raises(urllib.error.HTTPError) as retry:
            post({"action": "retry", "id": fresh["id"], "content": fresh["content"]})
        assert retry.value.code == 400
        retry.value.close()
        # Restore only this synthetic fixture so the subsequent restart check can claim it.
        vault.write("two.md", "Second synthetic note")
        assert post({"action": "retry", "id": fresh["id"], "content": fresh["content"]})["claimed"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    reopened = Store(tmp_path / "data" / "omnix.sqlite3")
    try:
        assert reopened.queued_messages(session)[0]["attachment"] == fresh["attachment"]
        assert reopened.recover_interrupted_queue_dispatches() == 1
        assert reopened.queued_messages(session)[0]["dispatch_state"] == "review"
    finally:
        reopened.db.close()
