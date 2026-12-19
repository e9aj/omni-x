"""Compare repeated local searches on disposable synthetic files.

Run with `python -m scripts.benchmark_search_cache` from the project root.
No provider, network or owner files are used.
"""
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from omnix.tools import ToolRegistry
from omnix.search_index import search_lines


class UncachedPreparation:
    def matches(self, raw: bytes, needle: str):
        return search_lines(raw, needle)


def main():
    # Three distinct queries are repeated, including their initial cold pass.
    queries = ("missing-1", "missing-2", "payload-119") * 3
    timings = {"uncached": [], "cached": []}
    with TemporaryDirectory(prefix="omnix-search-benchmark-") as directory:
        root = Path(directory)
        for number in range(120):
            text = "\n".join(f"synthetic line {line} for file {number}" for line in range(399))
            (root / f"{number:03}.txt").write_text(f"{text}\npayload-{number}\n", encoding="utf-8")
        for iteration in range(5):
            expected = None
            for mode in (("uncached", "cached") if iteration % 2 == 0 else ("cached", "uncached")):
                registry = ToolRegistry(root)
                if mode == "uncached":
                    registry._search_text_cache = UncachedPreparation()
                start = perf_counter()
                results = [registry.search_text(query) for query in queries]
                timings[mode].append((perf_counter() - start) * 1000)
                if expected is None:
                    expected = results
                elif results != expected:
                    raise RuntimeError("cached and uncached results differ")
    for mode, samples in timings.items():
        print(f"{mode}: median {median(samples):.1f} ms across {len(samples)} runs")


if __name__ == "__main__":
    main()
