"""Offline timing for unchanged context preparation on a fixed synthetic fixture.

Run at each revision with the same interpreter and host. Timing is not billing
or a guarantee of production latency.
"""
import hashlib
import json
import statistics
import time

from omnix.governor import UsageGovernor


def main() -> None:
    messages = [{"role": "tool", "name": "read_file", "tool_call_id": str(index),
                 "content": str(index) + " synthetic café data" * 1000} for index in range(16)]
    governor = UsageGovernor(context_token_budget=100_000)
    samples = []
    for _ in range(150):
        start = time.perf_counter_ns()
        decision = governor.prepare(messages)
        samples.append((time.perf_counter_ns() - start) / 1_000_000)
        assert decision.messages == messages and decision.duplicate_tool_results == 0
    print(json.dumps({"fixture_sha256": hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest(),
                      "runs": len(samples), "median_prepare_ms": round(statistics.median(samples), 3),
                      "estimated_prompt_tokens": decision.estimated_prompt_tokens,
                      "provider_reported_tokens": None}, sort_keys=True))


if __name__ == "__main__":
    main()
