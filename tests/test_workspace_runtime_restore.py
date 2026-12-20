"""Restoring an unchanged route must work without a live provider catalogue."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.config import Settings, load_settings, save_settings
from omnix.desktop_server import Handler


@pytest.fixture
def settings_request(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(body):
        req = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/v1/settings",
            data=json.dumps(body).encode(), method="POST",
            headers={"Authorization": "Bearer fixture-token", "Origin": "tauri://localhost",
                     "Content-Type": "application/json"},
        )
        try:
            response = urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, json.loads(response.read())

    yield request
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_restore_default_route_without_gateway(settings_request, monkeypatch):
    calls = []

    def unavailable(*args):
        calls.append(args)
        raise ValueError("The gateway's free model catalogue could not be verified")

    monkeypatch.setattr("omnix.discovery.selected_free_models", unavailable)
    status, result = settings_request({"provider": "omniroute", "model": "auto/best-free",
                                      "mode": "FREE", "content_preference": "standard"})
    assert status == 200 and result["content_preference"] == "standard"
    assert not calls
    assert load_settings().model == "auto/best-free"
    # An actual route change still requires a verified catalogue.
    status, _ = settings_request({"provider": "omniroute", "model": "another-model", "mode": "FREE"})
    assert status == 400 and len(calls) == 1
    assert load_settings().model == "auto/best-free"


def test_mode_change_does_not_skip_route_validation(settings_request, monkeypatch):
    save_settings(Settings(provider="omniroute", model="fixture-model", mode="SMART"))
    calls = []

    def unavailable(*args):
        calls.append(args)
        raise ValueError("catalogue unavailable")

    monkeypatch.setattr("omnix.discovery.selected_free_models", unavailable)
    status, _ = settings_request({"provider": "omniroute", "model": "fixture-model", "mode": "FREE"})
    assert status == 400 and len(calls) == 1
    assert load_settings().mode == "SMART"


def test_unchanged_chatgpt_profile_does_not_refresh_account(settings_request, monkeypatch):
    save_settings(Settings(provider="chatgpt", model="fixture-model", mode="SMART"))

    def unexpected():
        raise AssertionError("An unchanged profile must not query an account")

    monkeypatch.setattr("omnix.chatgpt_plan.list_models", unexpected)
    status, result = settings_request({"provider": "chatgpt", "model": "fixture-model",
                                      "mode": "SMART", "content_preference": "open"})
    assert status == 200 and result["content_preference"] == "open"
    assert load_settings().provider == "chatgpt"
    # The existing prohibition still applies even when the model is unchanged.
    monkeypatch.setattr("omnix.chatgpt_plan.list_models", lambda: [{"id": "fixture-model"}])
    status, _ = settings_request({"provider": "chatgpt", "model": "fixture-model", "mode": "FREE"})
    assert status == 400 and load_settings().mode == "SMART"
