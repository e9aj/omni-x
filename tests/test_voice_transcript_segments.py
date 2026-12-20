import sys
import wave
from types import SimpleNamespace

import pytest

from omnix.voice import VoiceService, VoiceUnavailable


def setup_engine(tmp_path, monkeypatch, segments):
    audio = tmp_path / "synthetic.wav"
    with wave.open(str(audio), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b"\x00\x00" * 16000)
    model = tmp_path / "model"
    model.mkdir()
    calls = []

    class Engine:
        def __init__(self, path, **kwargs):
            calls.append((path, kwargs))

        def transcribe(self, path, **kwargs):
            return iter(segments), None

    monkeypatch.setattr("omnix.voice.importlib.util.find_spec", lambda _name: object())
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Engine))
    permissions = []
    service = VoiceService(permission=lambda action: permissions.append(action) or True)
    return service, audio, model, calls, permissions


def test_local_segment_review_preserves_text_and_uses_local_model_only(tmp_path, monkeypatch):
    segments = [SimpleNamespace(start=0.0, end=0.4, text=" First "),
                SimpleNamespace(start=0.4, end=1.0, text="Second")]
    service, audio, model, calls, permissions = setup_engine(tmp_path, monkeypatch, segments)
    result = service.transcribe_review(audio, model=str(model))
    assert result == {"text": "First Second", "segments": [
        {"start": 0.0, "end": 0.4, "text": "First"}, {"start": 0.4, "end": 1.0, "text": "Second"}]}
    assert permissions == ["microphone.transcribe"]
    assert calls[0][1]["local_files_only"] is True


@pytest.mark.parametrize("start,end", [(float("nan"), 1), (0.8, 0.2), (-1, 0), (0, 2)])
def test_invalid_cues_are_not_reported_as_timestamps(tmp_path, monkeypatch, start, end):
    service, audio, model, _, _ = setup_engine(tmp_path, monkeypatch, [
        SimpleNamespace(start=start, end=end, text="Local text")])
    assert service.transcribe_review(audio, model=str(model)) == {"text": "Local text", "segments": None}


def test_segment_limit_preserves_text_and_drops_timestamps(tmp_path, monkeypatch):
    segments = [SimpleNamespace(start=0, end=1, text="x") for _ in range(2001)]
    service, audio, model, _, _ = setup_engine(tmp_path, monkeypatch, segments)
    result = service.transcribe_review(audio, model=str(model))
    assert result["segments"] is None and len(result["text"].split()) == 2001


def test_excessive_text_fails_without_returning_partial_transcript(tmp_path, monkeypatch):
    service, audio, model, _, _ = setup_engine(tmp_path, monkeypatch, [
        SimpleNamespace(start=0, end=1, text="x" * 100001)])
    with pytest.raises(VoiceUnavailable, match="review limit"):
        service.transcribe_review(audio, model=str(model))
