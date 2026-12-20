"""Local-only regression checks for invalidating reviewed thinking bindings."""
import json
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager

import pytest

from omnix.config import Settings, load_settings, save_settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.providers import NVIDIA_NEMOTRON_MODEL


@contextmanager
def local_desktop():
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_route_changes_clear_only_the_old_thinking_binding(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-ipc")
    monkeypatch.setattr("omnix.providers.ModelClient.list_models", lambda *_: pytest.fail("unexpected provider call"))
    endpoint = "http://127.0.0.1:1234/v1"
    next_endpoint = "http://127.0.0.1:1235/v1"
    save_settings(Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, base_url=endpoint,
                           nemotron_local_endpoint=endpoint, mode="SMART"))
    with local_desktop() as port:
        def post(path, body):
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(),
                headers={"Authorization": "Bearer synthetic-ipc", "Origin": "tauri://localhost", "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:  # nosec B310
                return json.load(response)

        thinking = "/v1/provider/nemotron-local/thinking"
        route = "/v1/provider/nemotron-local/endpoint"
        post(thinking, {"endpoint": endpoint, "model": NVIDIA_NEMOTRON_MODEL, "thinking": "on", "confirmed": True})
        post(route, {"endpoint": endpoint, "alias": "other", "confirmed": True})
        assert load_settings().nemotron_local_thinking == "default"
        post(thinking, {"endpoint": endpoint, "model": "other", "thinking": "off", "confirmed": True})
        post(route, {"endpoint": endpoint, "alias": "other", "confirmed": True})
        assert load_settings().nemotron_local_thinking == "off"
        with pytest.raises(urllib.error.HTTPError):
            post(route, {"endpoint": endpoint, "alias": "another", "confirmed": False})
        assert load_settings().nemotron_local_thinking == "off"
        post(route, {"endpoint": next_endpoint})
        saved = load_settings()
        assert saved.nemotron_local_thinking == "default" and not saved.nemotron_local_thinking_model
        assert not saved.nemotron_local_alias and saved.nemotron_local_endpoint == next_endpoint
