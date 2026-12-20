from dataclasses import replace
import json
import threading
import urllib.error
import urllib.request

import pytest

from omnix.config import Settings, save_settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.queue_policy import queue_policy_sha256, validate_queue_policy


def test_queue_policy_binds_route_permissions_and_limits():
    settings = Settings(provider="omniroute", model="auto/best-free", mode="FREE",
                        base_url="http://127.0.0.1:20128/v1")
    digest = queue_policy_sha256(settings)
    validate_queue_policy(settings, digest)
    for change in ({"tool_policy": "deny"}, {"allow_paid": True}, {"max_steps": 9},
                   {"base_url": "http://127.0.0.1:20129/v1"}, {"model": "other"},
                   {"context_token_budget": 8000}, {"mode": "SMART"}, {"content_preference": "factual"},
                   {"child_task_timeout_seconds": 10}, {"parent_orchestration_timeout_seconds": 10}):
        with pytest.raises(ValueError):
            validate_queue_policy(replace(settings, **change), digest)
    for invalid in (None, "", "A" * 64, "0" * 64):
        with pytest.raises(ValueError):
            validate_queue_policy(settings, invalid)


@pytest.mark.parametrize("changes", [{"tool_policy": "deny"}, {"content_preference": "factual"},
                                     {"child_task_timeout_seconds": 10}, {"parent_orchestration_timeout_seconds": 10}])
def test_chat_rejects_changed_queue_policy_before_runtime(monkeypatch, changes):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-only-ipc")
    settings = Settings(provider="omniroute", model="auto/best-free", mode="FREE",
                        base_url="http://127.0.0.1:20128/v1")
    save_settings(settings)
    digest = queue_policy_sha256(settings)
    save_settings(replace(settings, **changes))
    monkeypatch.setattr("omnix.desktop_server.AgentRuntime", lambda *a, **kw: pytest.fail("runtime started"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/chat",  # nosec B310
            data=json.dumps({"prompt": "synthetic", "queue_policy_sha256": digest}).encode(),
            headers={"Authorization": "Bearer test-only-ipc", "Origin": "tauri://localhost",
                     "Content-Type": "application/json"}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=5)  # nosec B310
        assert error.value.code == 409
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
