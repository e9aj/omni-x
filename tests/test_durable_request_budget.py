import sqlite3
from concurrent.futures import ThreadPoolExecutor

from omnix.store import Store
from omnix.routing import Router, Route
from omnix.config import Settings
from omnix.providers import ProviderError
import pytest


def test_existing_database_is_backed_up_before_budget_migration(tmp_path):
    path = tmp_path / 'old.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE existing (value TEXT)')
        db.execute("INSERT INTO existing VALUES ('preserved')")
    store = Store(path)
    backups = list(tmp_path.glob('old.sqlite3.pre-request-budget-*.bak'))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as backup:
        assert backup.execute('SELECT value FROM existing').fetchone()[0] == 'preserved'
        assert backup.execute("SELECT count(*) FROM sqlite_master WHERE name='request_budgets'").fetchone()[0] == 0
    assert store.db.execute('SELECT value FROM existing').fetchone()[0] == 'preserved'
    store.db.close()


def test_each_fallback_consumes_a_reservation(tmp_path, monkeypatch):
    store = Store(tmp_path / 'db.sqlite3')
    store.create_request_budget('swarm', 1)
    attempts = []
    class Client:
        def __init__(self, settings):
            attempts.append(settings.model)
        def complete(self, *_args):
            raise ProviderError('fixture failure')
    monkeypatch.setattr('omnix.routing.ModelClient', Client)
    router = Router(Settings(provider='omniroute', mode='FREE', model='one-free', free_models=['one-free', 'two-free']))
    router.routes = [Route('omniroute', 'one-free'), Route('omniroute', 'two-free')]
    router.reserve_attempt = lambda: store.reserve_request_budget('swarm')
    with pytest.raises(ProviderError, match='budget exhausted'):
        router.complete([])
    assert attempts == ['one-free']
    assert store.request_budget('swarm')['used'] == 1
    store.db.close()


def test_reservations_are_atomic_across_independent_connections(tmp_path):
    path = tmp_path / 'db.sqlite3'
    store = Store(path)
    store.create_request_budget('swarm', 7)
    def reserve(_):
        peer = Store(path)
        try:
            return peer.reserve_request_budget('swarm')
        finally:
            peer.db.close()
    with ThreadPoolExecutor(max_workers=12) as pool:
        assert sum(pool.map(reserve, range(40))) == 7
    assert store.request_budget('swarm')['used'] == 7
    store.db.close()
