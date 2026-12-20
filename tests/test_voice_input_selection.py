"""Synthetic audio-device selection checks. No microphone is opened."""
import sys
import threading
from types import SimpleNamespace

import pytest

from omnix.voice import VoiceService, VoiceUnavailable


@pytest.fixture
def audio_fixture(monkeypatch):
    calls = []
    inputs = [
        {"name": "Output", "hostapi": 0, "max_input_channels": 0},
        {"name": "Desk microphone", "hostapi": 2, "max_input_channels": 1},
    ]
    stop = threading.Event()

    def query(index=None, kind=None):
        calls.append(("query", index, kind))
        return inputs if index is None else inputs[index]

    class Stream:
        def __init__(self, **kwargs):
            calls.append(("stream", kwargs["device"]))
            self.callback = kwargs["callback"]

        def __enter__(self):
            self.callback(b"\x00\x00", 1, None, None)
            stop.set()
            return self

        def __exit__(self, *_):
            return False

    fake = SimpleNamespace(query_devices=query, RawInputStream=Stream)
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _: object())
    return calls, inputs, stop


def test_list_preserves_real_indices_and_requires_approval(audio_fixture):
    calls, _, _ = audio_fixture
    with pytest.raises(PermissionError):
        VoiceService(permission=lambda _: False).devices()
    assert not calls
    devices = VoiceService(permission=lambda _: True).devices()
    assert devices == [{"name": "Desk microphone", "index": 1, "hostapi": 2, "max_input_channels": 1}]


def test_selected_device_is_rechecked_after_consent(tmp_path, audio_fixture):
    calls, _, stop = audio_fixture
    def approve(action):
        calls.append(("approve", action))
        return True
    service = VoiceService(permission=approve, device_identity={"name": "Desk microphone", "hostapi": 2})
    service.record(tmp_path / "recording.wav", device=1, stop_event=stop)
    assert calls == [("approve", "microphone.record"), ("query", 1, "input"), ("stream", 1)]
    assert (tmp_path / "recording.wav").is_file()


@pytest.mark.parametrize("change", [{"name": "Replacement"}, {"hostapi": 3}, {"max_input_channels": 0}])
def test_changed_device_never_opens_stream(tmp_path, audio_fixture, change):
    calls, inputs, stop = audio_fixture
    inputs[1].update(change)
    service = VoiceService(permission=lambda _: True, device_identity={"name": "Desk microphone", "hostapi": 2})
    with pytest.raises(VoiceUnavailable, match="changed"):
        service.record(tmp_path / "recording.wav", device=1, stop_event=stop)
    assert calls == [("query", 1, "input")]
    assert not (tmp_path / "recording.wav").exists()


def test_denied_or_unbound_device_never_queries(tmp_path, audio_fixture):
    calls, _, stop = audio_fixture
    with pytest.raises(PermissionError):
        VoiceService(permission=lambda _: False, device_identity={"name": "Desk microphone", "hostapi": 2}).record(
            tmp_path / "recording.wav", device=1, stop_event=stop)
    with pytest.raises(ValueError, match="requires an identity"):
        VoiceService(permission=lambda _: True).record(tmp_path / "recording.wav", device=1, stop_event=stop)
    assert not calls
