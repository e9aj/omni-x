import json
import zipfile
from types import SimpleNamespace

import pytest

from scripts import check_packaged_isolated_worker_host as host
from scripts.verify_packaged_isolated_worker import verify_network_bundle


def make_bundle(tmp_path, entries=()):
    internal = tmp_path / "_internal"
    internal.mkdir()
    with zipfile.ZipFile(internal / "base_library.zip", "w") as archive:
        for name in entries:
            archive.writestr(name, b"synthetic")
    return internal


def test_network_bundle_accepts_unrelated_modules(tmp_path):
    make_bundle(tmp_path, ("encodings/__init__.pyc", "json/__init__.pyc"))
    verify_network_bundle(tmp_path)


@pytest.mark.parametrize("name", ["socket.pyc", "socketserver.pyc", "ssl.pyc", "http/client.pyc", "urllib/request.pyc"])
def test_network_bundle_rejects_base_library_network_modules(tmp_path, name):
    make_bundle(tmp_path, (name,))
    with pytest.raises(ValueError, match="network module"):
        verify_network_bundle(tmp_path)


@pytest.mark.parametrize("name", ["_socket.pyd", "_ssl.cp313-win_amd64.pyd"])
def test_network_bundle_rejects_native_network_extensions(tmp_path, name):
    internal = make_bundle(tmp_path)
    (internal / name).write_bytes(b"synthetic")
    with pytest.raises(ValueError, match="network extension"):
        verify_network_bundle(tmp_path)


def test_host_controls_require_all_exact_responses(tmp_path, monkeypatch):
    (tmp_path / "omnix-isolated-worker.exe").write_bytes(b"synthetic")
    calls = []
    monkeypatch.setattr("omnix.process_identity.current_windows_creation_time", lambda: 123)
    monkeypatch.setattr(host, "_host_broker", lambda executable, created: calls.append(("broker", created)))
    monkeypatch.setattr(host, "_host_environment", lambda: {})

    def run(command, **kwargs):
        calls.append(command[-1])
        if command[-1] == "--provider-worker":
            return SimpleNamespace(returncode=2, stdout=b"", stderr=b"")
        payload = json.loads(kwargs["input"])
        if "path" in payload:
            return SimpleNamespace(returncode=1, stdout=b'{"error":"Guardian isolated review failed"}', stderr=b"")
        import hashlib
        response = {"version": 1, "sha256": hashlib.sha256(payload["source"].encode()).hexdigest(),
                    "line_count": 1, "lines": [1]}
        return SimpleNamespace(returncode=0, stdout=json.dumps(response).encode(), stderr=b"")

    monkeypatch.setattr(host.subprocess, "run", run)
    host.check_host_controls(tmp_path)
    assert calls == ["--guardian-secret-worker", "--guardian-secret-worker", ("broker", 123), "--provider-worker"]
    monkeypatch.setattr(host.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=b"{}", stderr=b""))
    with pytest.raises(ValueError, match="Guardian host control"):
        host.check_host_controls(tmp_path)
