"""Bounded, explicitly requested local recording sessions."""
import math
import threading
import uuid



class VoiceRecordingSessions:
    def __init__(self):
        self._lock = threading.Lock()
        self._active = None

    @staticmethod
    def _id(value):
        if not isinstance(value, str):
            raise ValueError("Recording session identifier is invalid.")
        try:
            parsed = uuid.UUID(value)
        except ValueError:
            raise ValueError("Recording session identifier is invalid.") from None
        if parsed.version != 4 or str(parsed) != value:
            raise ValueError("Recording session identifier is invalid.")
        return value

    def record(self, service_factory, path, duration, device=None, session_id=None):
        if (type(duration) not in (int, float) or not 0 < duration <= 300 or not math.isfinite(duration)
                or session_id is not None and type(duration) is not int):
            raise ValueError("Recording duration must be within the local limit.")
        if device is not None and (type(device) is not int or device < 0):
            raise ValueError("Recording device must be a non-negative index.")
        ident = self._id(session_id) if session_id is not None else str(uuid.uuid4())
        stop = threading.Event()
        with self._lock:
            if self._active is not None:
                raise ValueError("A local recording is already in progress.")
            self._active = (ident, stop)
        try:
            return service_factory(stop).record(path, duration_seconds=duration, stop_event=stop, device=device)
        finally:
            with self._lock:
                self._active = None

    def stop(self, session_id):
        ident = self._id(session_id)
        with self._lock:
            if self._active is None or self._active[0] != ident:
                return False
            self._active[1].set()
            return True
