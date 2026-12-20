from pathlib import Path
import wave

import pytest

from omnix.voice import VoiceService, VoiceUnavailable


def test_voice_capability_detection_is_local_first():
    service = VoiceService()
    capabilities = service.capabilities()
    assert capabilities["remote_upload"] is False
    assert capabilities["wake_word"] is False
    assert set(capabilities) == {"local_stt", "local_tts", "audio_devices", "wake_word", "remote_upload"}


def test_voice_requires_permission_before_transcription(tmp_path: Path):
    source = tmp_path / "sample.wav"
    source.write_bytes(b"not-a-real-audio-file")
    service = VoiceService(permission=lambda action: False)
    with pytest.raises(PermissionError):
        service.transcribe(source)


@pytest.mark.parametrize("operation", ["devices", "record", "transcribe", "speak"])
def test_voice_operations_fail_closed_without_authoriser(operation: str, tmp_path: Path):
    service = VoiceService()
    with pytest.raises(PermissionError, match="authoriser is unavailable"):
        if operation == "devices":
            service.devices()
        elif operation == "record":
            service.record(tmp_path / "recording.wav", duration_seconds=1)
        elif operation == "transcribe":
            service.transcribe(tmp_path / "recording.wav")
        else:
            service.speak("synthetic test")


def test_voice_reports_missing_local_engine_without_upload(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.wav"
    with wave.open(str(source), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16_000)
        handle.writeframes(b"\x00\x00" * 160)
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda name: None)
    with pytest.raises(VoiceUnavailable, match="not installed"):
        VoiceService(permission=lambda _action: True).transcribe(source)


def test_voice_rejects_non_wav_before_optional_engine_lookup(tmp_path: Path):
    source = tmp_path / "sample.mp3"
    source.write_bytes(b"audio")
    with pytest.raises(ValueError, match="WAV"):
        VoiceService(permission=lambda _action: True).transcribe(source)


def test_record_requires_permission_before_optional_microphone(tmp_path: Path):
    service = VoiceService(permission=lambda action: False)
    with pytest.raises(PermissionError):
        service.record(tmp_path / "voice-note.wav", duration_seconds=1)


def test_record_reports_missing_audio_engine_without_access(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda name: None)
    with pytest.raises(VoiceUnavailable, match="sounddevice"):
        VoiceService(permission=lambda _action: True).record(tmp_path / "voice-note.wav", duration_seconds=1)


@pytest.mark.parametrize("duration", [float("nan"), float("inf"), True, -1, 301])
def test_record_rejects_invalid_duration_before_microphone(tmp_path, duration, monkeypatch):
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _name: pytest.fail("audio accessed"))
    with pytest.raises(ValueError, match="duration"):
        VoiceService(permission=lambda _action: True).record(tmp_path / "note.wav", duration_seconds=duration)


def test_record_preserves_existing_files_before_microphone(tmp_path, monkeypatch):
    destination = tmp_path / "note.wav"
    destination.write_bytes(b"existing user data")
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _name: pytest.fail("audio accessed"))
    with pytest.raises(ValueError, match="already exists"):
        VoiceService(permission=lambda _action: True).record(destination)
    assert destination.read_bytes() == b"existing user data"


def test_record_does_not_overwrite_a_file_created_during_capture(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    destination = tmp_path / "note.wav"

    class Stream:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            destination.write_bytes(b"other writer")
            stopped.set()

        def __exit__(self, *_args):
            return False

    import threading
    stopped = threading.Event()
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _name: object())
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=Stream))
    with pytest.raises(ValueError, match="already exists"):
        VoiceService(permission=lambda _action: True).record(destination, stop_event=stopped)
    assert destination.read_bytes() == b"other writer"


def test_record_writes_a_local_wav_with_exclusive_creation(tmp_path, monkeypatch):
    import sys
    import threading
    from types import SimpleNamespace

    class Stream:
        def __init__(self, **kwargs):
            self.callback = kwargs["callback"]

        def __enter__(self):
            self.callback(b"\x01\x00" * 16, 16, None, None)
            stopped.set()

        def __exit__(self, *_args):
            return False

    stopped = threading.Event()
    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _name: object())
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=Stream))
    destination = tmp_path / "new.wav"
    assert VoiceService(permission=lambda _action: True).record(destination, stop_event=stopped) == str(destination)
    with wave.open(str(destination), "rb") as audio:
        assert audio.getframerate() == 16_000
        assert audio.readframes(16) == b"\x01\x00" * 16
