import json
import threading
import urllib.error
import urllib.request

import pytest

from omnix.desktop_server import DesktopServer, Handler


def test_authenticated_workspace_html_review(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-test-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "page.html").write_text(
        '<h2>Fixture</h2><form action="https://private.invalid"><input value="hidden-value"></form>',
        encoding="utf-8")
    monkeypatch.setattr("omnix.desktop_server.workspace_dir", lambda: workspace)
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/browser/local-html/review"
    headers = {"Authorization": "Bearer synthetic-test-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        def request(body, auth):
            return urllib.request.urlopen(urllib.request.Request(
                url, data=json.dumps(body).encode(), headers=auth, method="POST"), timeout=3)

        with pytest.raises(urllib.error.HTTPError) as unauthenticated:
            request({"path": "page.html"}, {"Content-Type": "application/json"})
        assert unauthenticated.value.code == 401
        for invalid in ({"path": "../page.html"}, {"path": "page.html", "submit": True}):
            with pytest.raises(urllib.error.HTTPError) as rejected:
                request(invalid, headers)
            assert rejected.value.code == 400
        with request({"path": "page.html"}, headers) as response:
            result = json.loads(response.read())
        assert result["outline"] == [{"type": "heading", "label": "Fixture", "level": 2}]
        assert "hidden-value" not in str(result) and "private.invalid" not in str(result)
        assert not server.approvals.list()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
