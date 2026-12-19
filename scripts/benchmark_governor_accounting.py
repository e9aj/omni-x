"""Compare exact JSON token accounting strategies on synthetic requests.

Run with ``python scripts/benchmark_governor_accounting.py``. This measures
accounting only, excluding model execution, network traffic and tokenisation.
"""
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from omnix.governor import UsageGovernor


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def main():
    messages = [{"role": "tool", "name": "read", "tool_call_id": str(i),
                 "content": 'synthetic "quoted" data\n' * 180} for i in range(24)]
    schemas = [{"name": f"tool{i}", "description": "schema detail " * 100} for i in range(45)]
    prepared = UsageGovernor(context_token_budget=1_000_000).prepare(messages, schemas).messages
    original_chars = len(encoded({"messages": messages, "additional_context": schemas}))

    def full():
        return (len(encoded({"messages": prepared, "additional_context": schemas})) + 3) // 4

    def delta():
        sizes = {}
        removed = 0
        for a, b in zip(messages, prepared):
            pair = a["content"], b["content"]
            if pair[0] == pair[1]:
                continue
            if pair not in sizes:
                sizes[pair] = (len(json.dumps(pair[0], ensure_ascii=False))
                               - len(json.dumps(pair[1], ensure_ascii=False)))
            removed += sizes[pair]
        return (original_chars - removed + 3) // 4

    assert full() == delta()
    samples = {full: [], delta: []}
    for i in range(100):
        for operation in ((full, delta) if i % 2 == 0 else (delta, full)):
            started = time.perf_counter_ns()
            operation()
            samples[operation].append((time.perf_counter_ns() - started) / 1_000_000)
    for operation in (full, delta):
        print(f"{operation.__name__}: median {statistics.median(samples[operation]):.3f} ms")


if __name__ == "__main__":
    main()
