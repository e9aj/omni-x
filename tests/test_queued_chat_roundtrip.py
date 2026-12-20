"""A claimed chat queue head can reach a bounded local provider fixture."""
from __future__ import annotations

import json
import secrets
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.config import Settings, save_settings
from omnix.desktop_server import DesktopServer, Handler


@pytest.mark.skipif(
    __import__("os").environ.get("OMNIX_RUN_PROVIDER_PROCESS_TESTS") != "1",
    reason="requires authorised subprocess and loopback fixture execution",
)
def test_claimed_fifo_chat_reaches_local_provider_and_completes(tmp_path, monkeypatch):
    token = secrets.token_urlsafe(32)
    monkeypatch.setenv("OMNIX_IPC_TOKEN", token)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    accepted = threading.Event()
    release = threading.Event()

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/v1/models":
                self.send_error(404)
                return
            body = b'{"data":[{"id":"fixture-free","free":true,"capabilities":{"tool_calling":true}}]}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert body["model"] == "fixture-free" and body["stream"] is True
            accepted.set()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b'data: {"model":"fixture-free","choices":[{"index":0,"delta":{"content":"fixture "}}]}\n\n')
            self.wfile.flush()
            if release.wait(10):
                self.wfile.write(b'data: {"model":"fixture-free","choices":[{"index":0,"delta":{"content":"response"}}]}\n\n')
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

        def log_message(self, *_args):
            pass

    fixture = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    fixture.daemon_threads = True
    fixture_thread = threading.Thread(target=fixture.serve_forever, daemon=True)
    fixture_thread.start()
    server = DesktopServer(("127.0.0.1", 0), Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": f"Bearer {token}", "Origin": "tauri://localhost", "Content-Type": "application/json"}

    def post(path, body):
        request = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())

    try:
        # Match packaged acceptance: update provider settings after backend
        # startup, then claim the saved head before invoking foreground chat.
        save_settings(Settings(provider="omniroute", model="fixture-free", mode="FREE", allow_paid=False,
                               max_cost_usd=0, free_models=["fixture-free"],
                               base_url=f"http://127.0.0.1:{fixture.server_port}/v1"))
        session_id = server.tasks.store.new_session("Synthetic FIFO fixture")
        path = f"/v1/sessions/{session_id}/queue"
        first = post(path, {"action": "add", "content": "Synthetic queued follow-up"})["item"]
        post(path, {"action": "add", "content": "Second queued follow-up"})
        claimed = post(path, {"action": "claim", "id": first["id"], "content": first["content"]})
        assert claimed["claimed"] is True
        result = []

        def chat():
            try:
                result.append(post("/v1/chat", {"prompt": first["content"], "session_id": session_id,
                                                "stream_id": "fixture-stream", "plan_usage_confirmed": False,
                                                "plan_account_id": None, "communication_preference": "balanced",
                                                "writing_style": {"version": 1, "sentence_length": "short",
                                                                  "formatting": "bullets", "voice": "first-person",
                                                                  "contractions": "some"},
                                                "reasoning_effort": None,
                                                "ephemeral_session": False}))
            except Exception as exc:
                result.append(exc)

        chat_thread = threading.Thread(target=chat)
        chat_thread.start()
        assert accepted.wait(10), "claimed foreground chat did not reach the local fixture"
        with server.tasks.store._lock:
            task = server.tasks.store.db.execute("SELECT state FROM tasks WHERE session_id=?", (session_id,)).fetchone()
        assert task is not None and task["state"] == "running"
        release.set()
        chat_thread.join(15)
        assert not chat_thread.is_alive() and len(result) == 1
        assert isinstance(result[0], dict), result[0]
        assert result[0]["answer"] == "fixture response"
        completed = post(path, {"action": "complete", "id": first["id"]})
        assert completed["removed"] is True
        assert [item["content"] for item in completed["queue"]] == ["Second queued follow-up"]
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        server_thread.join(5)
        fixture.shutdown()
        fixture.server_close()
        fixture_thread.join(5)
