"""Compare router option resolution locally without invoking any provider."""
import inspect
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from omnix.agent_backend import _router_option_names


def main():
    def complete(messages, schemas, recorder, *, deadline=None, **options):
        raise AssertionError("benchmark must not invoke a provider")

    options = {"deadline": 1, "cancel_event": None, "parameters": {"max_tokens": 512}}
    def baseline():
        signature = inspect.signature(complete)
        extra = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values())
        supported = {k: v for k, v in options.items() if extra or k in signature.parameters}
        signature.bind(None, None, None, **supported)
        return supported

    def resolved():
        names = _router_option_names(complete, options)
        return {k: v for k, v in options.items() if k in names}

    assert baseline() == resolved() == options
    names = _router_option_names(complete, options)
    def reused():
        return {k: v for k, v in options.items() if k in names}
    assert reused() == baseline()
    samples = {baseline: [], reused: []}
    for i in range(7):
        for operation in ((baseline, reused) if i % 2 == 0 else (reused, baseline)):
            started = time.perf_counter_ns()
            for _ in range(10_000):
                operation()
            samples[operation].append((time.perf_counter_ns() - started) / 1_000_000)
    print(json.dumps({"iterations_per_round": 10_000, "rounds": 7,
                      "baseline_median_ms": round(statistics.median(samples[baseline]), 3),
                      "reused_median_ms": round(statistics.median(samples[reused]), 3),
                      "scope": "local option resolution only; no provider requests"}, indent=2))


if __name__ == "__main__":
    main()
