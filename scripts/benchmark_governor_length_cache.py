"""Compare exact request accounting on a synthetic multi-step task, offline."""
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from omnix.governor import UsageGovernor


class FullEncodingGovernor(UsageGovernor):
    def _request_characters(self, messages, additional_context):
        return len(json.dumps({"messages": messages, "additional_context": additional_context},
                              ensure_ascii=False, separators=(",", ":")))


def main():
    messages = [{"role": "user", "content": f"{index}: synthetic café \\\"quoted\\\"\n" * 600}
                for index in range(8)]
    schemas = [{"name": "read", "description": "synthetic schema"}]
    governors = [FullEncodingGovernor(1_000_000), UsageGovernor(1_000_000)]
    samples = [[], []]
    expected = governors[0].prepare(messages, schemas)
    assert governors[1].prepare(messages, schemas) == expected
    for iteration in range(100):
        for index in ((0, 1) if iteration % 2 == 0 else (1, 0)):
            start = time.perf_counter_ns()
            result = governors[index].prepare(messages, schemas)
            samples[index].append((time.perf_counter_ns() - start) / 1_000_000)
            assert result == expected
    print(json.dumps({"fixture_sha256": hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest(),
                      "runs": 100, "full_encoding_median_ms": round(statistics.median(samples[0]), 3),
                      "cached_median_ms": round(statistics.median(samples[1]), 3),
                      "estimated_prompt_tokens": expected.estimated_prompt_tokens,
                      "provider_reported_tokens": None}, sort_keys=True))


if __name__ == "__main__":
    main()
