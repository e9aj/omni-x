import sqlite3
import threading

import pytest

from omnix.config import Settings
from omnix.routing import Router
from omnix.store import Store


def test_model_health_batch_matches_indexed_reads_and_rejects_unbounded_input():
    store = Store.__new__(Store)
    store._lock = threading.RLock()
    store.db = sqlite3.connect(":memory:")
    store.db.row_factory = sqlite3.Row
    try:
        store.db.execute("CREATE TABLE model_health(model TEXT PRIMARY KEY, tested INTEGER)")
        store.db.executemany("INSERT INTO model_health VALUES (?, 1)", [("a",), ("b",), ("c",)])
        assert store.model_health_for(["a", "c", "missing", "a"]) == {
            **store.model_health("a"), **store.model_health("c")}
        assert store.model_health_for([]) == {}
        for invalid in (["a"] * 2002, [None], "a", [""]):
            with pytest.raises(ValueError):
                store.model_health_for(invalid)
    finally:
        store.db.close()


def test_large_route_ranking_uses_batch_and_keeps_fresh_single_checks():
    calls = []
    models = [f"model-{i}" for i in range(5)]
    router = Router(Settings(provider="omniroute", model=models[0], mode="FREE", free_models=models),
                    model_health_provider=lambda: pytest.fail("full catalogue read"),
                    model_health_lookup=lambda model: calls.append(model) or {},
                    model_health_batch=lambda selected: calls.append(selected) or {})
    assert len(router.routes) == 5
    assert calls == [models]
