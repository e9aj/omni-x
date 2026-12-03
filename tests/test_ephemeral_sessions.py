import time

import pytest

from omnix.ephemeral_sessions import EphemeralSessions, EphemeralStoreView
from omnix.store import Store


def test_temporary_transcripts_are_bounded_and_cleared():
    sessions = EphemeralSessions()
    ident = sessions.create()
    sessions.add_message(ident, "user", "private fixture")
    assert sessions.messages(ident) == [{"role": "user", "content": "private fixture"}]
    assert sessions.clear(ident)
    assert not sessions.has(ident)
    with pytest.raises(ValueError, match="expired or was ended"):
        sessions.messages(ident)
    assert not sessions.clear(ident)


def test_temporary_session_expires_after_idle_timeout(monkeypatch):
    monkeypatch.setattr(EphemeralSessions, "IDLE_OPTIONS", (0.05,))
    monkeypatch.setattr(EphemeralSessions, "IDLE_SECONDS", 0.05)
    sessions = EphemeralSessions()
    ident = sessions.create(0.05)
    sessions.add_message(ident, "user", "temporary")
    time.sleep(0.1)
    assert not sessions.has(ident)


def test_temporary_session_uses_selected_bounded_idle_duration():
    now = [0.0]
    sessions = EphemeralSessions(clock=lambda: now[0])
    ident = sessions.create(900)
    now[0] = 899
    assert sessions.has(ident)
    sessions.add_message(ident, "user", "bounded fixture")
    now[0] = 1798
    assert sessions.has(ident)
    now[0] = 1799
    assert not sessions.has(ident)
    with pytest.raises(ValueError, match="duration is invalid"):
        sessions.create(1801)
    sessions.close()


def test_temporary_transcript_view_does_not_write_messages_to_sqlite(tmp_path):
    store = Store(tmp_path / "temporary.sqlite3")
    sessions = EphemeralSessions()
    ident = sessions.create()
    view = EphemeralStoreView(store, sessions)
    view.add_message(ident, "user", "private synthetic text")
    assert view.messages(ident) == [{"role": "user", "content": "private synthetic text"}]
    assert store.db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    assert store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    # Non-transcript task/audit accounting remains the underlying Store.
    assert view.db is store.db
    sessions.close()
    store.db.close()
