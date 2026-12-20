import hashlib
import json
import threading
import urllib.error
import urllib.request

import pytest

from omnix.config import Settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.goal_handoff_preview import goal_handoff_preview, goal_step_prompt_parts
from omnix.goal_handoff_text import reviewed_goal_handoff_text
from omnix.store import Store
from omnix.task_service import TaskService
from test_goal_transitive_handoff import completed_chain


def test_exact_handoff_is_explicit_and_read_only(tmp_path):
    path = tmp_path / "handoff.sqlite"
    ident, jobs = completed_chain(path)
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    try:
        goal = store.set_goal_state(ident, "paused")
        metadata = goal_handoff_preview(service, goal)
        _, _, _, expected = goal_step_prompt_parts(service, goal, goal["current_step"])
        events = store.db.execute("SELECT count(*) FROM events").fetchone()[0]
        before = store.get_goal(ident)
        result = reviewed_goal_handoff_text(service, ident, metadata["handoff_sha256"])
        assert result["text"] == expected
        assert result["handoff_sha256"] == hashlib.sha256(expected.encode()).hexdigest()
        assert result["step_id"] == goal["steps"][goal["current_step"]]["id"]
        assert store.get_goal(ident) == before
        assert store.db.execute("SELECT count(*) FROM jobs").fetchone()[0] == len(jobs)
        assert store.db.execute("SELECT count(*) FROM events").fetchone()[0] == events
        with pytest.raises(ValueError):
            reviewed_goal_handoff_text(service, ident, "b" * 64)
        with pytest.raises(ValueError):
            reviewed_goal_handoff_text(service, ident, "")
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", jobs[0]))
        with pytest.raises(ValueError):
            reviewed_goal_handoff_text(service, ident, metadata["handoff_sha256"])
    finally:
        service.close()
        store.db.close()


def test_active_or_unavailable_goal_cannot_reveal(tmp_path):
    path = tmp_path / "handoff.sqlite"
    ident, _ = completed_chain(path)
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    try:
        goal = store.set_goal_state(ident, "paused")
        digest = goal_handoff_preview(service, goal)["handoff_sha256"]
        store.set_goal_state(ident, "active")
        with pytest.raises(ValueError):
            reviewed_goal_handoff_text(service, ident, digest)
        with pytest.raises(ValueError):
            reviewed_goal_handoff_text(service, "not-an-id", digest)
    finally:
        service.close()
        store.db.close()


def test_handoff_endpoint_requires_authentication_and_exact_opt_in(monkeypatch, tmp_path):
    data = tmp_path / "data"
    ident, jobs = completed_chain(data / "omnix.sqlite3")
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "handoff-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(data))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        server.tasks.store.set_goal_state(ident, "paused")
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{ident}/execution-preview"
        headers = {"Authorization": "Bearer handoff-fixture-token", "Origin": "tauri://localhost"}
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url + "?handoff_sha256=" + "a" * 64, timeout=2)
        assert denied.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=2) as response:
            preview = json.load(response)["preview"]
        assert "Synthetic result" not in json.dumps(preview)
        sha = preview["handoff"]["handoff_sha256"]
        with urllib.request.urlopen(urllib.request.Request(url + "?handoff_sha256=" + sha, headers=headers), timeout=2) as response:
            handoff = json.load(response)["handoff"]
        assert "Synthetic result" in handoff["text"]
        for query in ("?handoff_sha256=invalid", "?handoff_sha256=" + sha + "&extra=1"):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                urllib.request.urlopen(urllib.request.Request(url + query, headers=headers), timeout=2)
            assert invalid.value.code == 409
        assert server.tasks.store.db.execute("SELECT count(*) FROM jobs").fetchone()[0] == len(jobs)
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
