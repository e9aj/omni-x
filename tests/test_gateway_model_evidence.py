import json
import sqlite3
from dataclasses import replace

import pytest

from omnix.config import Settings
from omnix.gateway_model_evidence import decode_gateway_probe
from omnix.model_probe_scope import gateway_probe_scope
from omnix.model_tool_routes import tool_probe_state
from omnix.routing import Route
from omnix.runtime import AgentRuntime
from omnix.store import Store


def record(store, settings, model, *, available, latency, tool=False, tool_failure=False):
    scope = gateway_probe_scope(settings)
    store.record_model_probe({"model": model, "gateway_scope": scope, "free": True, "available": available,
        "successes": int(available), "timeouts": int(not available), "latency_ms": latency,
        "tool_verified": tool, "tool_probe_scope": scope if tool or tool_failure else None,
        "tool_failures": int(tool_failure), "tool_successes": int(tool)})


def test_gateway_availability_latency_and_tools_are_isolated_from_legacy(tmp_path, monkeypatch):
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("unexpected provider request"))
    a = Settings(provider="omniroute", base_url="http://127.0.0.1:20128/v1", mode="FREE",
                 model="same", free_models=["same", "fallback"], tool_policy="deny")
    b = replace(a, base_url="http://127.0.0.1:20129/v1")
    sa, sb = gateway_probe_scope(a), gateway_probe_scope(b)
    store = Store(tmp_path / "evidence.sqlite")
    try:
        store.record_model_probe({"model": "legacy", "available": True, "tool_verified": True, "latency_ms": 1})
        record(store, a, "same", available=False, latency=900)
        record(store, a, "fallback", available=True, latency=70, tool=True)
        record(store, b, "same", available=True, latency=12, tool=True)
        record(store, b, "same", available=True, latency=20)
        ha, hb = store.gateway_model_health(sa), store.gateway_model_health(sb)
        assert "legacy" not in ha and "legacy" not in hb
        assert ha["same"]["available"] == 0 and ha["same"]["p95_latency_ms"] == 900
        assert hb["same"]["available"] == 1 and hb["same"]["p95_latency_ms"] == 20
        assert hb["same"]["successes"] == 2 and hb["same"]["timeouts"] == 0
        assert tool_probe_state(Route("omniroute", "same"), ha, a) != "verified"
        assert tool_probe_state(Route("omniroute", "same"), hb, b) == "verified"
        assert [r.model for r in AgentRuntime(a, store, tmp_path).router.routes] == ["fallback"]
        assert [r.model for r in AgentRuntime(b, store, tmp_path).router.routes] == ["same", "fallback"]
        record(store, b, "same", available=False, latency=100, tool_failure=True)
        assert tool_probe_state(Route("omniroute", "same"), store.gateway_model_health(sb), b) != "verified"
        assert store.gateway_model_health(sa, ["same"]) == {"same": ha["same"]}
        assert store.model_health("legacy")["legacy"]["available"] == 1
    finally:
        store.db.close()


def test_additive_migration_preserves_legacy_and_creates_checked_backup(tmp_path):
    path = tmp_path / "old.sqlite"
    old = Store(path)
    old.record_model_probe({"model": "legacy", "available": True, "latency_ms": 15})
    old.db.execute("DROP TABLE gateway_model_health")
    old.db.commit(); old.db.close()
    reopened = Store(path)
    try:
        assert reopened.model_health("legacy")["legacy"]["available"] == 1
        assert reopened.gateway_model_health("a" * 64) == {}
        backups = list(tmp_path.glob("old.sqlite.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not backup.execute("SELECT 1 FROM sqlite_master WHERE name='gateway_model_health'").fetchone()
    finally:
        reopened.db.close()


def test_corrupt_scoped_evidence_never_grants_routing_or_leaks_fields(tmp_path):
    settings = Settings(provider="omniroute")
    scope = gateway_probe_scope(settings)
    store = Store(tmp_path / "corrupt.sqlite")
    try:
        record(store, settings, "free", available=True, latency=12, tool=True)
        raw = store.db.execute("SELECT evidence_json FROM gateway_model_health").fetchone()[0]
        row = json.loads(raw)
        assert decode_gateway_probe(raw, scope, "free") is not None
        row["secret"] = "synthetic private value"
        store.db.execute("UPDATE gateway_model_health SET evidence_json=?", (json.dumps(row),))
        store.db.commit()
        assert store.gateway_model_health(scope) == {}
        assert store.gateway_model_health(None) == {}
        with pytest.raises(ValueError):
            record(store, settings, "free", available=True, latency=10)
        assert store.gateway_model_health(scope) == {}
    finally:
        store.db.close()
