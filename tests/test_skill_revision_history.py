"""Local skill revision provenance and authenticated history."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from omnix.desktop_server import DesktopServer, Handler
from omnix.skill_revision_history import revision_detail, skill_revision_history
from omnix.skills_manager import SkillsManager
from omnix.store import Store


def test_revision_history_is_bounded_direct_and_metadata_only(tmp_path):
    path = tmp_path / "history.sqlite3"
    store = Store(path)
    source, revision = "a" * 64, "b" * 64
    detail = revision_detail("original", source, revision)
    for number in range(22):
        store.record_skill_event(f"revision-{number}", "revision-staged", detail)
    store.record_skill_event("unrelated", "loaded", "private synthetic text")
    history = skill_revision_history(store, "original")
    assert len(history["entries"]) == 20 and history["more"] is True
    assert history["entries"][0]["name"] == "revision-21"
    assert skill_revision_history(store, "revision-21")["entries"][0]["source_name"] == "original"
    assert skill_revision_history(store, "unrelated")["entries"] == []
    assert "private synthetic text" not in json.dumps(history)
    with pytest.raises(ValueError):
        skill_revision_history(store, "../original")
    with pytest.raises(ValueError):
        revision_detail("original", "bad", revision)
    store.db.close()
    reopened = Store(path)
    try:
        assert skill_revision_history(reopened, "original") == history
    finally:
        reopened.db.close()


def test_authenticated_revision_records_exact_digest_without_enabling(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-history-token")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    manager.create_draft("original", "Notes", "Read synthetic note.", lambda _: True)
    source_digest = manager.inspect("original")["sha256"]
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.skills = manager
    server.approvals = SimpleNamespace(request=lambda _: True)
    server.skill_payload = DesktopServer.skill_payload
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1/skills"
    headers = {"Authorization": "Bearer synthetic-history-token", "Origin": "tauri://localhost"}

    def get(name, authenticated=True):
        request = urllib.request.Request(f"{base}/{name}/revision-history", headers=headers if authenticated else {})
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            get("original", False)
        assert denied.value.code == 401
        body = {"source_name": "original", "source_sha256": source_digest, "name": "revision",
                "description": "Notes", "instructions": "Read synthetic note and summarise."}
        request = urllib.request.Request(f"{base}/draft-revision", data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.load(response)
        assert result["lineage_recorded"] and result["skill"]["enabled"] is False
        revision_digest = manager.inspect("revision")["sha256"]
        history = get("revision")
        assert history["entries"][0]["source_sha256"] == source_digest
        assert history["entries"][0]["revision_sha256"] == revision_digest
        assert "synthetic note" not in json.dumps(history)
        assert get("original")["entries"] == history["entries"]
        assert manager.inspect("original")["sha256"] == source_digest
        (workspace / ".omnix" / "skills" / "original" / "SKILL.md").write_text("changed", encoding="utf-8")
        body.update(name="another")
        request = urllib.request.Request(f"{base}/draft-revision", data=json.dumps(body).encode(), headers=headers)
        with pytest.raises(urllib.error.HTTPError) as stale:
            urllib.request.urlopen(request, timeout=5)
        assert stale.value.code == 400
        assert not (workspace / ".omnix" / "skills" / "another").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

def test_revision_history_pages_are_stable_scoped_and_fail_closed(tmp_path):
    store = Store(tmp_path / "paged-history.sqlite3")
    try:
        detail = revision_detail("original", "a" * 64, "b" * 64)
        for number in range(45):
            store.record_skill_event(f"revision-{number}", "revision-staged", detail)
        store.record_skill_event("unrelated", "revision-staged", revision_detail("other", "c" * 64, "d" * 64))
        first = skill_revision_history(store, "original")
        assert first["more"] and len(first["entries"]) == 20
        cursor = first["next_before"]
        store.record_skill_event("new-revision", "revision-staged", detail)
        second = skill_revision_history(store, "original", cursor)
        third = skill_revision_history(store, "original", second["next_before"])
        assert second["before"] == cursor and second["more"]
        assert len(third["entries"]) == 5 and not third["more"] and third["next_before"] is None
        names = [entry["name"] for page in (first, second, third) for entry in page["entries"]]
        assert names == [f"revision-{number}" for number in reversed(range(45))]
        assert len(set(names)) == 45
        other_cursor = store.db.execute("SELECT id FROM skill_events WHERE skill='unrelated'").fetchone()[0]
        for invalid in (0, -1, True, 2**53, other_cursor, 999999):
            with pytest.raises(ValueError):
                skill_revision_history(store, "original", invalid)
        store.db.execute("DELETE FROM skill_events WHERE id=?", (cursor,))
        store.db.commit()
        with pytest.raises(ValueError):
            skill_revision_history(store, "original", cursor)
    finally:
        store.db.close()
