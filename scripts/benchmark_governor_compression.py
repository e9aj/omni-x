"""Measure local request compression on deterministic synthetic tool output.

Run with python scripts/benchmark_governor_compression.py. No provider calls
are made. Byte counts and character-based estimates are not billed tokens.
"""
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from omnix.governor import UsageGovernor


def main():
    payload = 'synthetic quoted "fixture" café\n' * 180
    messages = [{"role": "tool", "name": "read", "tool_call_id": f"call-{i}",
                 "content": payload if i % 3 else payload + f"variant {i % 4}"} for i in range(24)]
    schemas = [{"name": "read", "description": "Synthetic fixture"}]

    def encode(items):
        return json.dumps({"messages": items, "additional_context": schemas},
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def baseline():
        return encode(messages)

    def governed():
        decision = UsageGovernor(context_token_budget=1_000_000).prepare(messages, schemas)
        return encode(decision.messages)

    original, compressed = baseline(), governed()
    decision = UsageGovernor(context_token_budget=1_000_000).prepare(messages, schemas)
    assert len(compressed) < len(original) and decision.duplicate_tool_results > 0
    samples = {baseline: [], governed: []}
    for i in range(100):
        for operation in ((baseline, governed) if i % 2 == 0 else (governed, baseline)):
            started = time.perf_counter_ns()
            operation()
            samples[operation].append((time.perf_counter_ns() - started) / 1_000_000)
    print(json.dumps({"iterations_per_variant": 100, "original_utf8_bytes": len(original),
                      "governed_utf8_bytes": len(compressed), "duplicate_results": decision.duplicate_tool_results,
                      "estimated_tokens_saved": decision.estimated_tokens_saved,
                      "baseline_median_ms": round(statistics.median(samples[baseline]), 3),
                      "governed_median_ms": round(statistics.median(samples[governed]), 3),
                      "scope": "synthetic local serialisation; no provider token or billing measurement"}, indent=2))


if __name__ == "__main__":
    main()
