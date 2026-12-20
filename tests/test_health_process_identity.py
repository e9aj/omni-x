import os

from omnix import process_identity


def test_health_identity_matches_current_windows_process_and_is_cached():
    process_identity.health_process_creation_time.cache_clear()
    try:
        value = process_identity.health_process_creation_time()
        if os.name == "nt":
            assert type(value) is int and value > 0
            assert value == process_identity.current_windows_creation_time()
        else:
            assert value is None
        assert process_identity.health_process_creation_time() == value
    finally:
        process_identity.health_process_creation_time.cache_clear()


def test_health_identity_failure_disables_orphan_recovery(monkeypatch):
    process_identity.health_process_creation_time.cache_clear()
    monkeypatch.setattr(process_identity, "os", type("Windows", (), {"name": "nt"}))
    def unavailable():
        raise OSError("synthetic failure")
    monkeypatch.setattr(process_identity, "current_windows_creation_time", unavailable)
    try:
        assert process_identity.health_process_creation_time() is None
    finally:
        process_identity.health_process_creation_time.cache_clear()
