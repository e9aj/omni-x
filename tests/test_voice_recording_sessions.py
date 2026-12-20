import json
import threading
import urllib.error
import urllib.request
import uuid

import pytest

from omnix.desktop_server import DesktopServer, Handler
from omnix.voice import VoiceService
from omnix.voice_recording_sessions import VoiceRecordingSessions


def test_stop_is_bound_to_active_session_and_never_opens_a_microphone():
    sessions = VoiceRecordingSessions()
    ident, other = str(uuid.uuid4()), str(uuid.uuid4())
    started, finished = threading.Event(), threading.Event()
    results = []

    class Fake:
        def __init__(self, stop):
            self.stop = stop

        def record(self, path, **kwargs):
            assert kwargs["duration_seconds"] == 120
            started.set()
            assert self.stop.wait(5)
            return path

    def run():
        results.append(sessions.record(Fake, "fixture.wav", 120, session_id=ident))
        finished.set()

    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert started.wait(5)
        assert not sessions.stop(other)
        with pytest.raises(ValueError, match="already"):
            sessions.record(Fake, "other.wav", 5, session_id=other)
        assert sessions.stop(ident)
        assert finished.wait(5)
        assert results == ["fixture.wav"] and not sessions.stop(ident)
    finally:
        sessions.stop(ident)
        thread.join(timeout=5)


def test_stopped_approval_cannot_open_audio(tmp_path, monkeypatch):
    sessions = VoiceRecordingSessions()
    ident = str(uuid.uuid4())
    approving = threading.Event()
    errors = []
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _: pytest.fail("audio accessed"))

    def factory(stop):
        def approve(_action):
            approving.set()
            assert stop.wait(5)
            return True
        return VoiceService(permission=approve)

    def run():
        try:
            sessions.record(factory, tmp_path / "fixture.wav", 30, session_id=ident)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    assert approving.wait(5)
    assert sessions.stop(ident)
    thread.join(timeout=5)
    assert errors and not (tmp_path / "fixture.wav").exists()


@pytest.mark.parametrize("duration", [0, 301, float("nan"), True, 5.5])
def test_session_rejects_invalid_limits_before_recording(duration):
    with pytest.raises(ValueError):
        VoiceRecordingSessions().record(lambda _: pytest.fail("recording started"), "fixture.wav", duration,
                                        session_id=str(uuid.uuid4()))


def test_authenticated_stop_route_never_targets_another_session(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-voice-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1/voice/record/stop"
        def send(token, session):
            request = urllib.request.Request(url, json.dumps({"session_id": session}).encode(), method="POST", headers={
                "Authorization": "Bearer " + token, "Origin": "tauri://localhost", "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)
        with pytest.raises(urllib.error.HTTPError):
            send("wrong", str(uuid.uuid4()))
        assert send("synthetic-voice-token", str(uuid.uuid4())) == {"stopped": False}
        with pytest.raises(urllib.error.HTTPError):
            send("synthetic-voice-token", "invalid")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_record_route_stops_only_the_requested_session_without_audio(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-voice-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    started = threading.Event()
    ident = str(uuid.uuid4())
    results = []

    def fake_record(self, path, *, stop_event, **kwargs):
        assert kwargs["duration_seconds"] == 60
        started.set()
        assert stop_event.wait(5)
        return str(path)

    monkeypatch.setattr(VoiceService, "record", fake_record)
    server = DesktopServer(("127.0.0.1", 0), Handler)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()

    def post(route, body):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{route}",
            json.dumps(body).encode(), method="POST", headers={"Authorization": "Bearer synthetic-voice-token",
            "Origin": "tauri://localhost", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.load(response)

    def record():
        results.append(post("/v1/voice/record", {"path": "voice-notes/fixture.wav", "duration_seconds": 60,
                                               "device": None, "session_id": ident}))

    recording = threading.Thread(target=record, daemon=True)
    recording.start()
    try:
        assert started.wait(5)
        assert post("/v1/voice/record/stop", {"session_id": str(uuid.uuid4())}) == {"stopped": False}
        assert post("/v1/voice/record/stop", {"session_id": ident}) == {"stopped": True}
        recording.join(timeout=5)
        assert len(results) == 1
        assert not (tmp_path / "data" / "voice-notes" / "fixture.wav").exists()
    finally:
        server.shutdown()
        serving.join(timeout=5)
        server.server_close()
