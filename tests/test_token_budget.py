from concurrent.futures import ThreadPoolExecutor
import sqlite3

from omnix.store import Store


def test_token_reservations_atomic_across_connections(tmp_path):
    path = tmp_path / 'state.sqlite'
    first = Store(path)
    second = Store(path)
    try:
        first.create_token_budget('group', 70)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: (first if i % 2 else second).reserve_token_budget('group', 10), range(40)))
        assert sum(results) == 7
        first.record_token_usage('group', {'prompt_tokens': 4, 'completion_tokens': 3})
        second.record_token_usage('group', {})
        row = second.token_budget('group')
        assert (row['reserved'], row['reported'], row['unreported']) == (70, 7, 1)
    finally:
        first.db.close()
        second.db.close()


def test_token_migration_backup_preserves_existing_budget(tmp_path):
    path = tmp_path / 'state.sqlite'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE request_budgets (id TEXT PRIMARY KEY, limit_count INTEGER, used INTEGER, created REAL)')
        db.execute("INSERT INTO request_budgets VALUES ('old', 3, 1, 0)")
    store = Store(path)
    try:
        backups = list(tmp_path.glob('state.sqlite.pre-request-budget-*.bak'))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert db.execute('SELECT used FROM request_budgets WHERE id=?', ('old',)).fetchone()[0] == 1
    finally:
        store.db.close()
