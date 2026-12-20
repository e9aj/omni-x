"""Local-first voice capability and execution boundary.

Optional engines are detected, never installed implicitly, and receive audio
only after the caller's microphone/filesystem permission callback approves it.
"""

from __future__ import annotations

import importlib.util
import math
import wave
import threading
import time
import tempfile
import shutil
from pathlib import Path
from typing import Any, Callable


class VoiceUnavailable(RuntimeError):
    pass


class VoiceService:
    def __init__(self, *, permission: Callable[[str], bool] | None = None,
                 audit: Callable[[str, str], None] | None = None,
                 device_identity: dict[str, Any] | None = None):
        self.permission, self.audit = permission, audit
        self.device_identity = device_identity

    def _allow(self, action: str) -> None:
        if self.permission is None:
            self._record("denied", action)
            raise PermissionError("voice permission authoriser is unavailable")
        if not self.permission(action):
            self._record("denied", action)
            raise PermissionError("voice permission denied")

    def _record(self, event: str, detail: str = "") -> None:
        if self.audit:
            self.audit(event, detail[:200])

    def capabilities(self) -> dict[str, Any]:
        return {"local_stt": importlib.util.find_spec("faster_whisper") is not None,
                "local_tts": importlib.util.find_spec("pyttsx3") is not None,
                "audio_devices": importlib.util.find_spec("sounddevice") is not None,
                "wake_word": False, "remote_upload": False}

    def devices(self) -> list[dict[str, Any]]:
        self._allow("microphone.devices")
        if importlib.util.find_spec("sounddevice") is None:
            raise VoiceUnavailable("local audio device support is not installed")
        import sounddevice  # type: ignore[import-not-found]
        return [{"name": str(item.get("name", ""))[:200], "index": index,
                 "hostapi": item.get("hostapi"), "max_input_channels": item.get("max_input_channels", 0)}
                for index, item in enumerate(sounddevice.query_devices()) if item.get("max_input_channels", 0) > 0]

    def record(self, output_path: Path, *, duration_seconds: float = 5.0,
               stop_event: threading.Event | None = None, device: int | None = None) -> str:
        """Record a bounded local WAV after explicit microphone approval."""
        self._allow("microphone.record")
        if stop_event and stop_event.is_set():
            raise VoiceUnavailable("Recording stopped before microphone access.")
        if (isinstance(duration_seconds, bool) or not isinstance(duration_seconds, (int, float))
                or not math.isfinite(duration_seconds) or not 0 < duration_seconds <= 300):
            raise ValueError("recording duration must be between 0 and 300 seconds")
        if device is not None and (type(device) is not int or device < 0):
            raise ValueError("recording device must be a non-negative index")
        identity = self.device_identity
        if identity is not None and (device is None or not isinstance(identity, dict)
                or set(identity) != {"name", "hostapi"} or not isinstance(identity["name"], str)
                or not identity["name"].strip() or len(identity["name"]) > 200
                or type(identity["hostapi"]) is not int or identity["hostapi"] < 0):
            raise ValueError("recording device identity is invalid")
        if device is not None and identity is None:
            raise ValueError("selected recording device requires an identity")
        output_path = output_path.expanduser().resolve()
        if output_path.suffix.lower() != ".wav":
            raise ValueError("recording output must be a WAV file")
        if output_path.exists():
            raise ValueError("recording already exists; choose a new WAV path")
        if importlib.util.find_spec("sounddevice") is None:
            raise VoiceUnavailable("sounddevice is not installed; no microphone was accessed")
        import sounddevice  # type: ignore[import-not-found]
        if identity is not None:
            # Re-enumerate after approval, immediately before opening the stream.
            # Device indices can be reassigned when hardware is unplugged.
            try:
                actual = sounddevice.query_devices(device, "input")
            except Exception as exc:
                raise VoiceUnavailable("selected input device is unavailable; list devices again") from exc
            if (str(actual.get("name", "")) != identity["name"] or actual.get("hostapi") != identity["hostapi"]
                    or actual.get("max_input_channels", 0) < 1):
                raise VoiceUnavailable("selected input device changed; list devices again")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        sample_rate, channels = 16_000, 1
        chunks: list[bytes] = []
        def callback(indata, _frames, _time, status):
            if status:
                self._record("record_status", str(status))
            chunks.append(bytes(indata))
        try:
            if stop_event and stop_event.is_set():
                raise VoiceUnavailable("Recording stopped before microphone access.")
            with sounddevice.RawInputStream(samplerate=sample_rate, blocksize=800, device=device,
                                            channels=channels, dtype="int16", callback=callback):
                deadline = time.monotonic() + duration_seconds
                while time.monotonic() < deadline and not (stop_event and stop_event.is_set()):
                    time.sleep(0.05)
        except Exception as exc:
            raise VoiceUnavailable("local microphone recording failed") from exc
        # Exclusive creation also protects against a file appearing while recording.
        try:
            with output_path.open("xb") as output, wave.open(output, "wb") as handle:
                handle.setnchannels(channels); handle.setsampwidth(2); handle.setframerate(sample_rate)
                handle.writeframes(b"".join(chunks))
        except FileExistsError:
            raise ValueError("recording already exists; choose a new WAV path") from None
        self._record("recorded", "local")
        return str(output_path)

    def transcribe(self, audio_path: Path, *, model: str = "base") -> str:
        return self.transcribe_review(audio_path, model=model)["text"]

    def transcribe_review(self, audio_path: Path, *, model: str = "base") -> dict:
        """Return local text and bounded, approximate Whisper segment times for review."""
        self._allow("microphone.transcribe")
        audio_path = audio_path.expanduser().resolve()
        if not audio_path.is_file() or audio_path.stat().st_size > 50_000_000:
            raise ValueError("audio file is missing or exceeds the 50 MB limit")
        if audio_path.suffix.lower() != ".wav":
            raise ValueError("voice input must be a WAV file for the local-first boundary")
        try:
            with wave.open(str(audio_path), "rb") as handle:
                if handle.getnchannels() < 1 or handle.getsampwidth() < 1 or handle.getframerate() < 1:
                    raise ValueError("WAV audio metadata is invalid")
                if handle.getnframes() > handle.getframerate() * 1800:
                    raise ValueError("audio exceeds the 30 minute limit")
                duration = handle.getnframes() / handle.getframerate()
        except (wave.Error, EOFError) as exc:
            raise ValueError("audio is not a valid WAV file") from exc
        if importlib.util.find_spec("faster_whisper") is None:
            raise VoiceUnavailable("faster-whisper is not installed; no audio was uploaded")
        model_path = Path(model).expanduser().resolve()
        if not model_path.is_dir():
            raise VoiceUnavailable("a local faster-whisper model directory is required; no download was attempted")
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        engine = WhisperModel(str(model_path), device="cpu", compute_type="int8", local_files_only=True)
        segments, _ = engine.transcribe(str(audio_path), vad_filter=True)
        parts: list[str] = []
        timed: list[dict] | None = []
        size = 0
        previous_start = 0.0
        for index, segment in enumerate(segments):
            if index >= 100_000 or not isinstance(getattr(segment, "text", None), str):
                raise VoiceUnavailable("local transcription returned invalid text")
            text = segment.text.strip()
            if not text:
                continue
            size += len(text) + (1 if parts else 0)
            if size > 100_000 or len(parts) >= 100_000:
                raise VoiceUnavailable("local transcription exceeds the review limit")
            parts.append(text)
            if timed is not None:
                start, end = getattr(segment, "start", None), getattr(segment, "end", None)
                if (len(timed) >= 2000 or type(start) not in (int, float) or type(end) not in (int, float)
                        or not math.isfinite(start) or not math.isfinite(end)
                        or start < previous_start or start < 0 or end < start or end > duration + 0.1):
                    timed = None
                else:
                    previous_start = start
                    timed.append({"start": min(start, duration), "end": min(end, duration), "text": text})
        result = " ".join(parts).strip()
        self._record("transcribed", "local")
        return {"text": result, "segments": timed}

    def speak(self, text: str, *, output_path: Path | None = None) -> str | None:
        self._allow("audio.output")
        if not isinstance(text, str) or not text.strip() or len(text) > 20_000:
            raise ValueError("speech text is invalid")
        if importlib.util.find_spec("pyttsx3") is None:
            raise VoiceUnavailable("pyttsx3 is not installed; no audio was generated")
        if output_path is not None:
            self._allow("audio.save")
            output_path = output_path.expanduser().resolve()
            if output_path.suffix.lower() != ".wav" or output_path.exists():
                raise ValueError("choose a new WAV output path")
        import pyttsx3  # type: ignore[import-not-found]
        engine = pyttsx3.init()
        if output_path is not None:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            # The speech engine accepts a filename and may overwrite it. Keep
            # its output private, then create the owner's destination exclusively.
            with tempfile.TemporaryDirectory(prefix=".omnix-speech-", dir=output_path.parent) as temporary:
                generated = Path(temporary) / "speech.wav"
                engine.save_to_file(text, str(generated))
                engine.runAndWait()
                if not generated.is_file() or generated.stat().st_size > 50_000_000:
                    raise VoiceUnavailable("local speech output is missing or exceeds the size limit")
                try:
                    with wave.open(str(generated), "rb") as audio:
                        if audio.getnframes() < 1 or audio.getframerate() < 1:
                            raise VoiceUnavailable("local speech output is empty")
                except (wave.Error, EOFError) as exc:
                    raise VoiceUnavailable("local speech output is not a supported WAV") from exc
                try:
                    with generated.open("rb") as source, output_path.open("xb") as destination:
                        shutil.copyfileobj(source, destination)
                except FileExistsError:
                    raise ValueError("choose a new WAV output path") from None
        else:
            engine.say(text)
            engine.runAndWait()
        self._record("spoken", "local")
        return str(output_path) if output_path else None
