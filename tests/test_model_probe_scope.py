from dataclasses import replace
import sqlite3

import pytest

from omnix.config import Settings
from omnix.model_evidence import model_probe_evidence
from omnix.model_probe_scope import gateway_probe_scope
from omnix.model_tool_routes import tool_probe_state
from omnix.routing import Route, Router
from omnix.providers import ProviderError
from omnix.store import Store


def test_gateway_identity_normalises_only_equivalent_endpoints():
    settings = Settings(provider="omniroute", base_url="https://EXAMPLE.test/v1/")
    assert gateway_probe_scope(settings) == gateway_probe_scope(replace(settings, base_url="https://example.test:443/v1"))
    assert gateway_probe_scope(settings) != gateway_probe_scope(replace(settings, base_url="https://example.test/v2"))
    for url in ("https://user:secret@example.test/v1", "https://example.test/v1?key=secret", "file:///v1", "https://example.test:bad/v1"):
        assert gateway_probe_scope(replace(settings, base_url=url)) is None
    assert gateway_probe_scope(replace(settings, provider="nvidia")) is None


def test_probe_cannot_authorise_a_different_gateway_or_legacy_row(tmp_path, monkeypatch):
    original = Settings(provider="omniroute", model="free", mode="FREE", base_url="http://127.0.0.1:20128/v1")
    changed = replace(original, base_url="http://127.0.0.1:20129/v1")
    store = Store(tmp_path / "scope.sqlite")
    route = Route("omniroute", "free")
    try:
        store.record_model_probe({"model": "free", "available": True, "tool_verified": True,
                                  "tool_probe_scope": gateway_probe_scope(original)})
        health = store.model_health("free")
        assert tool_probe_state(route, health, original) == "verified"
        assert tool_probe_state(route, health, changed) == "unverified"
        assert model_probe_evidence(health["free"], changed)["tool_verified"] is False
        monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider accessed"))
        with pytest.raises(ProviderError, match="tool calling is not verified"):
            Router(changed, model_health_lookup=store.model_health).complete([], requires_tools=True)
        store.record_model_probe({"model": "free", "available": False, "tool_failures": 1,
                                  "tool_probe_scope": gateway_probe_scope(changed)})
        assert tool_probe_state(route, store.model_health("free"), original) == "unverified"
        assert tool_probe_state(route, store.model_health("free"), changed) == "probe_rejected"
    finally:
        store.db.close()


def test_legacy_scope_migration_preserves_history_and_creates_backup(tmp_path):
    path = tmp_path / "legacy.sqlite"
    store = Store(path)
    store.record_model_probe({"model": "free", "available": True, "tool_verified": True})
    store.db.execute("ALTER TABLE model_health DROP COLUMN tool_probe_scope")
    store.db.commit(); store.db.close()
    reopened = Store(path)
    try:
        row = reopened.model_health("free")["free"]
        assert row["tool_probe_verified"] == 1 and row["tool_probe_scope"] is None
        assert tool_probe_state(Route("omniroute", "free"), {"free": row}, Settings(provider="omniroute")) == "unverified"
        backups = list(tmp_path.glob("legacy.sqlite.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert "tool_probe_scope" not in {col[1] for col in backup.execute("PRAGMA table_info(model_health)")}
    finally:
        reopened.db.close()
