"""Compare full and indexed route evidence reads using a synthetic SQLite store."""
import sqlite3
import statistics
import threading
import time

from omnix.store import Store


def main():
    store = Store.__new__(Store)
    store._lock = threading.RLock()
    store.db = sqlite3.connect(":memory:")
    store.db.row_factory = sqlite3.Row
    store.db.execute("CREATE TABLE model_health(model TEXT PRIMARY KEY, tested INTEGER, "
                     "available INTEGER, tool_verified INTEGER, evidence TEXT)")
    store.db.executemany("INSERT INTO model_health VALUES (?, 1, 1, 1, ?)",
                         ((f"fixture-{i}", "synthetic evidence" * 8) for i in range(20_000)))
    models = [f"fixture-{i}" for i in (1, 500, 5000, 10000, 19999)]
    def full():
        return [store.model_health().get(model) for model in models]
    def scoped():
        return [store.model_health(model).get(model) for model in models]
    assert full() == scoped()
    samples = {"full": [], "indexed": []}
    for index in range(20):
        for label, operation in (("full", full), ("indexed", scoped))[::1 if index % 2 == 0 else -1]:
            start = time.perf_counter()
            operation()
            samples[label].append((time.perf_counter() - start) * 1000)
    print("20,000 synthetic models, five fresh checks per sample, 20 alternating samples")
    for label, values in samples.items():
        print(f"{label}: median {statistics.median(values):.3f} ms")
    selected = [f"fixture-{i}" for i in range(0, 20_000, 40)]
    def catalogue():
        rows = store.model_health()
        return {model: rows[model] for model in selected}
    def individual():
        return {model: store.model_health(model)[model] for model in selected}
    def batch():
        return store.model_health_for(selected)
    assert catalogue() == individual() == batch()
    samples = {"catalogue": [], "individual": [], "batch": []}
    operations = [("catalogue", catalogue), ("individual", individual), ("batch", batch)]
    for index in range(10):
        for label, operation in operations if index % 2 == 0 else reversed(operations):
            start = time.perf_counter()
            operation()
            samples[label].append((time.perf_counter() - start) * 1000)
    print("500 selected of 20,000 synthetic models, 10 alternating samples")
    for label, values in samples.items():
        print(f"{label}: median {statistics.median(values):.3f} ms")
    store.db.close()


if __name__ == "__main__":
    main()
