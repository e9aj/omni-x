import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from omnix.voice import VoiceService, VoiceUnavailable


def test_speech_file_requires_separate_permission_and_never_overwrites(tmp_path, monkeypatch):
    target = tmp_path / "speech.wav"
    target.write_bytes(b"existing owner data")
    permissions = []
    service = VoiceService(permission=lambda action: permissions.append(action) or True)
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _: object())
    with pytest.raises(ValueError, match="new WAV"):
        service.speak("fixture", output_path=target)
    assert target.read_bytes() == b"existing owner data"
    assert permissions == ["audio.output", "audio.save"]


@pytest.mark.parametrize("race", [False, True])
def test_speech_output_is_created_exclusively_after_generation(tmp_path, monkeypatch, race):
    target = tmp_path / "speech.wav"

    class Engine:
        def save_to_file(self, text, path):
            assert text == "fixture" and Path(path) != target
            with wave.open(path, "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16000)
                audio.writeframes(b"\x00\x00" * 16)
            if race:
                target.write_bytes(b"owner data")

        def runAndWait(self):
            pass

    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _: object())
    monkeypatch.setitem(sys.modules, "pyttsx3", SimpleNamespace(init=Engine))
    service = VoiceService(permission=lambda _: True)
    if race:
        with pytest.raises(ValueError, match="new WAV"):
            service.speak("fixture", output_path=target)
        assert target.read_bytes() == b"owner data"
    else:
        assert service.speak("fixture", output_path=target) == str(target)
        with wave.open(str(target), "rb") as audio:
            assert audio.getnframes() == 16


def test_invalid_engine_output_never_creates_destination(tmp_path, monkeypatch):
    class Engine:
        def save_to_file(self, _text, path):
            Path(path).write_bytes(b"invalid")

        def runAndWait(self):
            pass

    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _: object())
    monkeypatch.setitem(sys.modules, "pyttsx3", SimpleNamespace(init=Engine))
    target = tmp_path / "speech.wav"
    with pytest.raises(VoiceUnavailable, match="supported WAV"):
        VoiceService(permission=lambda _: True).speak("fixture", output_path=target)
    assert not target.exists()
