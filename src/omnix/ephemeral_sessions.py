"""Bounded, process-local transcript storage for temporary chat sessions."""

from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from typing import Any


class EphemeralSessions:
    """Keep temporary chat text in memory with explicit size and age limits."""

    MAX_SESSIONS = 10
    MAX_MESSAGES = 100
    MAX_CHARACTERS = 200_000
    IDLE_SECONDS = 30 * 60
    IDLE_OPTIONS = (5 * 60, 15 * 60, 30 * 60, 60 * 60)

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.RLock()
        self._sessions: OrderedDict[str, tuple[float, list[dict[str, str]], int, int]] = OrderedDict()
        self._timers: dict[str, threading.Timer] = {}

    def _schedule_expiry(self, session_id: str, touched: float, idle_seconds: int) -> None:
        previous = self._timers.pop(session_id, None)
        if previous:
            previous.cancel()
        timer = threading.Timer(idle_seconds, self._expire_one, args=(session_id, touched))
        timer.daemon = True
        self._timers[session_id] = timer
        timer.start()

    def _expire_one(self, session_id: str, touched: float) -> None:
        with self._lock:
            current = self._sessions.get(session_id)
            if current is None:
                return
            if current[0] != touched:
                return
            self._sessions.pop(session_id, None)
            self._timers.pop(session_id, None)

    def _expire(self) -> None:
        now = self._clock()
        for session_id, (touched, _messages, _characters, idle_seconds) in list(self._sessions.items()):
            if now - touched >= idle_seconds:
                self._sessions.pop(session_id, None)
                timer = self._timers.pop(session_id, None)
                if timer:
                    timer.cancel()

    def create(self, idle_seconds: int = IDLE_SECONDS) -> str:
        if isinstance(idle_seconds, bool) or idle_seconds not in self.IDLE_OPTIONS:
            raise ValueError("temporary conversation duration is invalid")
        with self._lock:
            self._expire()
            while len(self._sessions) >= self.MAX_SESSIONS:
                removed_id, _ = self._sessions.popitem(last=False)
                timer = self._timers.pop(removed_id, None)
                if timer:
                    timer.cancel()
            session_id = str(uuid.uuid4())
            self._sessions[session_id] = (self._clock(), [], 0, idle_seconds)
            self._schedule_expiry(session_id, self._sessions[session_id][0], idle_seconds)
            return session_id

    def clear(self, session_id: str) -> bool:
        with self._lock:
            removed = self._sessions.pop(session_id, None) is not None
            timer = self._timers.pop(session_id, None)
            if timer:
                timer.cancel()
            return removed

    def close(self) -> None:
        with self._lock:
            self._sessions.clear()
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()

    def has(self, session_id: str) -> bool:
        with self._lock:
            self._expire()
            return session_id in self._sessions

    def messages(self, session_id: str) -> list[dict[str, str]]:
        with self._lock:
            self._expire()
            entry = self._sessions.get(session_id)
            if entry is None:
                raise ValueError("temporary conversation expired or was ended")
            self._sessions.move_to_end(session_id)
            touched = self._clock()
            self._sessions[session_id] = (touched, entry[1], entry[2], entry[3])
            self._schedule_expiry(session_id, touched, entry[3])
            return [dict(item) for item in entry[1]]

    def add_message(self, session_id: str, role: str, content: str) -> None:
        if role not in {"system", "user", "assistant", "tool"} or not isinstance(content, str):
            raise ValueError("temporary conversation message is invalid")
        with self._lock:
            self._expire()
            entry = self._sessions.get(session_id)
            if entry is None:
                raise ValueError("temporary conversation expired or was ended")
            messages, characters = entry[1], entry[2]
            if len(messages) >= self.MAX_MESSAGES or characters + len(content) > self.MAX_CHARACTERS:
                raise ValueError("temporary conversation reached its in-memory size limit; start a new chat")
            messages.append({"role": role, "content": content})
            self._sessions.move_to_end(session_id)
            touched = self._clock()
            self._sessions[session_id] = (touched, messages, characters + len(content), entry[3])
            self._schedule_expiry(session_id, touched, entry[3])


class EphemeralStoreView:
    """Override transcript operations while delegating audit and usage to SQLite."""

    def __init__(self, store: Any, sessions: EphemeralSessions) -> None:
        self._store = store
        self._sessions = sessions

    def messages(self, session_id: str) -> list[dict[str, str]]:
        return self._sessions.messages(session_id)

    def add_message(self, session_id: str, role: str, content: str) -> None:
        self._sessions.add_message(session_id, role, content)

    def record_provider_failure(self, provider: str, category: str, _error: str, latency_ms: float) -> None:
        # Provider exceptions can echo request content, headers or endpoint
        # details. Keep only the bounded category in durable operational data.
        self._store.record_provider_failure(provider, category, "temporary chat provider failure", latency_ms)

    def record_provider_health(self, provider: str, healthy: bool, latency_ms: float, _error: str | None = None) -> None:
        # Health diagnostics are shared across sessions, so never attach a
        # temporary request's provider error text to that durable record.
        self._store.record_provider_health(
            provider, healthy, latency_ms,
            None if healthy else "temporary chat provider failure",
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)
