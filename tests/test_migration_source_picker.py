import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.desktop_server import Handler


def test_native_workspace_root_requires_authenticated_loopback(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-picker-token")
    monkeypatch.setattr("omnix.desktop_server.workspace_dir", lambda: tmp_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/brain/import/workspace-root"
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url, timeout=5)
        assert denied.value.code == 401
        request = urllib.request.Request(url, headers={
            "Authorization": "Bearer synthetic-picker-token", "Origin": "tauri://localhost",
        })
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response) == {"workspace": str(tmp_path)}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
