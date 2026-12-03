"""Conversation branches are bounded local copies with authenticated access."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.desktop_server import Handler
from omnix.config import Settings
from omnix.runtime import AgentRuntime, SYSTEM
from omnix.store import Store


def test_branch_copies_conversation_without_system_instructions(tmp_path):
    store = Store(tmp_path / "branch.sqlite3")
    source = store.new_session("Design notes")
    store.add_message(source, "system", "Old system instructions")
    store.add_message(source, "user", "Create a project outline")
    store.add_message(source, "assistant", "Here is an initial outline")
    store.add_message(source, "error", "Transient provider detail")

    branch = store.branch_session(source)
    assert branch != source
    assert store.messages(branch) == [
        {"role": "user", "content": "Create a project outline"},
        {"role": "assistant", "content": "Here is an initial outline"},
    ]
    assert store.messages(source)[0] == {"role": "system", "content": "Old system instructions"}
    branch_title = next(item["title"] for item in store.recent_sessions() if item["id"] == branch)
    assert branch_title == "Branch of Design notes"

    store.add_message(branch, "user", "Now change the outline")
    assert len(store.messages(source)) == 4
    assert len(store.messages(branch)) == 3
    store.db.close()


def test_branch_rejects_oversized_transcript_without_creating_session(tmp_path):
    store = Store(tmp_path / "branch-limit.sqlite3")
    source = store.new_session("Large conversation")
    store.add_message(source, "user", "x" * 2_000_001)
    with pytest.raises(ValueError, match="too large"):
        store.branch_session(source)
    assert [item["id"] for item in store.recent_sessions()] == [source]
    store.db.close()


def test_branch_runtime_adds_current_system_policy_before_continuing(monkeypatch, tmp_path):
    observed = []

    class FakeRouter:
        def __init__(self, *_args): pass
        def complete(self, messages, *_args, **_kwargs):
            observed.extend(messages)
            return {"choices": [{"message": {"content": "Continued safely"}}]}, type("Route", (), {"provider": "test", "model": "test"})()

    monkeypatch.setattr("omnix.runtime.Router", FakeRouter)
    store = Store(tmp_path / "branch-policy.sqlite3")
    source = store.new_session("Policy test")
    store.add_message(source, "user", "First request")
    store.add_message(source, "assistant", "First answer")
    branch = store.branch_session(source)
    assert all(item["role"] != "system" for item in store.messages(branch))

    assert AgentRuntime(Settings(), store, tmp_path).run("Continue", branch)[0] == "Continued safely"
    assert observed[0]["role"] == "system"
    assert observed[0]["content"].startswith(SYSTEM)
    store.db.close()


def test_session_branch_api_requires_auth_and_returns_new_id(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-branch-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    store = Store()
    source = store.new_session("Synthetic conversation")
    store.add_message(source, "user", "Only local copy")
    store.add_message(source, "assistant", "No provider request")
    store.db.close()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/sessions/{source}/branch"
    try:
        request = urllib.request.Request(
            url, data=b"{}", method="POST",
            headers={"Authorization": "Bearer synthetic-branch-token", "Origin": "tauri://localhost"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            result = json.load(response)
            assert response.status == 201
        assert result["branched_from"] == source
        assert result["session_id"] != source
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(urllib.request.Request(url, data=b"{}", method="POST"), timeout=3)
        assert error.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
