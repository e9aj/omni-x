from concurrent.futures import ThreadPoolExecutor
import sqlite3

from omnix.store import Store


def test_inference_admission_reserves_request_and_tokens_together_across_connections(tmp_path):
    path = tmp_path / 'shared-admission.sqlite'
    first, second = Store(path), Store(path)
    try:
        first.create_request_budget('shared', 3)
        first.create_token_budget('shared', 70)
        with ThreadPoolExecutor(max_workers=8) as pool:
            admitted = list(pool.map(lambda i: (first if i % 2 else second).reserve_inference_budget('shared', 10), range(40)))
        assert sum(admitted) == 3
        assert second.request_budget('shared')['used'] == 3
        assert second.token_budget('shared')['reserved'] == 30

        first.create_request_budget('token-limited', 5)
        first.create_token_budget('token-limited', 100)
        assert first.reserve_inference_budget('token-limited', 90)
        assert not second.reserve_inference_budget('token-limited', 20)
        assert second.request_budget('token-limited')['used'] == 1
        assert second.token_budget('token-limited')['reserved'] == 90
        assert not first.reserve_inference_budget('missing', 10)
    finally:
        first.db.close()
        second.db.close()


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


def test_reported_overages_are_charged_without_refunding_other_attempts(tmp_path):
    path = tmp_path / "reconciled.sqlite"
    first, second = Store(path), Store(path)
    try:
        first.create_request_budget("shared", 10)
        first.create_token_budget("shared", 100)
        assert first.reserve_inference_budget("shared", 40)
        assert second.reserve_inference_budget("shared", 40)
        first.record_token_usage("shared", {"input_tokens": 10, "output_tokens": 10}, 40)
        second.record_token_usage("shared", {"input_tokens": 45, "output_tokens": 15}, 40)
        budget = first.token_budget("shared")
        assert (budget["reserved"], budget["reported"], budget["unreported"]) == (100, 80, 0)
        assert not second.reserve_inference_budget("shared", 1)
        assert first.request_budget("shared")["used"] == 2
        second.record_token_usage("shared", {}, 40)
        assert first.token_budget("shared")["reserved"] == 100
        assert first.token_budget("shared")["unreported"] == 1
    finally:
        first.db.close(); second.db.close()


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
