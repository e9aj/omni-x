import os
import sys
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.backup_review import verify_backup_stage
from omnix.brain import MarkdownVault
from omnix.desktop_server import Handler
from omnix.portable_backup import create_encrypted_export, stage_encrypted_export
from omnix.store import Store


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private staging requires Windows Python 3.13")
def test_reverify_existing_stage_is_exact_read_only_and_rejects_tampering(tmp_path):
    database = tmp_path / "source.sqlite3"
    store = Store(database)
    store.new_session("Synthetic session")
    store.db.close()
    vault = MarkdownVault(tmp_path / "Brain")
    vault.create("project/note.md", "Synthetic note")
    archive, stage = tmp_path / "export.omx", tmp_path / "stage"
    password = "synthetic stage passphrase"
    create_encrypted_export(database, vault.root, archive, password)
    stage_encrypted_export(archive, stage, password)
    body = {"archive": str(archive), "stage": str(stage), "passphrase": password}
    def snapshot():
        return {str(path.relative_to(tmp_path)): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in tmp_path.rglob("*") if path.is_file()}
    before = snapshot()
    result = verify_backup_stage(body)
    assert result["stage_verified"] and not result["writes_performed"] and not result["live_cutover_supported"]
    assert result["notes"] == 1 and result["database_bytes"] > 0
    assert snapshot() == before
    with pytest.raises(ValueError, match="could not be verified") as denied:
        verify_backup_stage({**body, "passphrase": "incorrect stage passphrase"})
    assert password not in str(denied.value) and snapshot() == before
    (stage / "Brain" / "project" / "note.md").write_text("Changed synthetic note", encoding="utf-8")
    tampered = snapshot()
    with pytest.raises(ValueError, match="could not be verified"):
        verify_backup_stage(body)
    assert snapshot() == tampered
    (stage / "Brain" / "project" / "note.md").write_text("Synthetic note", encoding="utf-8")
    (stage / "omnix.sqlite3").write_bytes(b"tampered database")
    with pytest.raises(ValueError, match="could not be verified"):
        verify_backup_stage(body)


@pytest.mark.parametrize("changes", [
    {"archive": "relative.omx"}, {"stage": "//server/share"}, {"passphrase": "short"}, {"confirmed": True},
])
def test_invalid_verify_request_fails_before_reading(tmp_path, changes):
    body = {"archive": str(tmp_path / "export.omx"), "stage": str(tmp_path / "stage"), "passphrase": "synthetic passphrase"}
    with pytest.raises(ValueError, match="invalid"):
        verify_backup_stage({**body, **changes})


def test_verify_stage_desktop_route_requires_authentication(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "unit-test-token")
    calls = []
    monkeypatch.setattr("omnix.backup_review.verify_backup_stage", lambda body: calls.append(body) or {"stage_verified": True})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/backup/verify-stage"
    body = {"archive": str(tmp_path / "archive"), "stage": str(tmp_path / "stage"), "passphrase": "synthetic passphrase"}
    try:
        denied = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(denied, timeout=3)
        assert error.value.code == 401 and calls == []
        allowed = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
            "Origin": "tauri://localhost", "Authorization": "Bearer unit-test-token", "Content-Type": "application/json"})
        with urllib.request.urlopen(allowed, timeout=3) as response:
            assert json.load(response) == {"stage_verified": True}
        assert calls == [body]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)
