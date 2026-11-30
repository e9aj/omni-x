import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.store import Store
from omnix.task_service import TaskService


def test_swarm_persists_free_policy_and_shared_request_budget(tmp_path):
    store = Store(tmp_path / "state.sqlite")
    service = TaskService(Settings(allow_paid=True), store=store)
    service.start = lambda: None
    try:
        ident = service.start_swarm([{"role": "reviewer", "prompt": "Review fixture"}], 4)
        status = service.swarm_status(ident)
        policy = json.loads(status["job"]["policy_json"])
        assert policy["mode"] == "FREE" and policy["allow_paid"] is False
        assert policy["max_cost_usd"] == 0
        assert status["budget"]["limit_count"] == 4
        with pytest.raises(ValueError):
            service.start_swarm([{"role": "reviewer", "prompt": "fixture"}], True)
        with pytest.raises(ValueError):
            service.start_swarm([{"role": "", "prompt": "fixture"}], 4)
    finally:
        service.close()
        store.db.close()


def test_swarm_endpoint_requires_token_and_validates_input(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-swarm-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = TaskService(Settings(), store=Store(tmp_path / "state.sqlite"))
    server.tasks.start = lambda: None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/swarms"
    data = json.dumps({"tasks": [{"role": "analyst", "prompt": "fixture"}], "request_limit": 2}).encode()
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5)
        assert denied.value.code == 401
        headers = {"Authorization": "Bearer test-swarm-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=5) as response:
            ident = json.load(response)["task_id"]
        with urllib.request.urlopen(urllib.request.Request(url + "/" + ident, headers=headers), timeout=5) as response:
            assert json.load(response)["budget"]["limit_count"] == 2
        invalid = json.dumps({"tasks": [], "request_limit": 2}).encode()
        with pytest.raises(urllib.error.HTTPError) as rejected:
            urllib.request.urlopen(urllib.request.Request(url, data=invalid, headers=headers), timeout=5)
        assert rejected.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        server.tasks.close()
        server.tasks.store.db.close()
