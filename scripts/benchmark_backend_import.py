"""Compare source-only desktop import cost without starting services or reading user data."""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


def sample(source: Path, cache: Path) -> dict:
    code = ("import json,sys,time; sys.path.insert(0,sys.argv[1]); sys.pycache_prefix=sys.argv[2]; "
            "start=time.perf_counter(); import omnix.desktop_server; "
            "print(json.dumps({'import_ms':(time.perf_counter()-start)*1000, "
            "'runtime_loaded':'omnix.runtime' in sys.modules}))")
    start = time.perf_counter()
    result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(source), str(cache)],
                            capture_output=True, text=True, check=True, timeout=30)
    value = json.loads(result.stdout)
    value["process_ms"] = (time.perf_counter() - start) * 1000
    return value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before-src", type=Path, required=True)
    parser.add_argument("--after-src", type=Path, required=True)
    args = parser.parse_args()
    sources = [args.before_src.resolve(strict=True), args.after_src.resolve(strict=True)]
    results = [[], []]
    with tempfile.TemporaryDirectory(prefix="omnix-import-benchmark-") as directory:
        for round_index in range(5):
            for side in ((0, 1) if round_index % 2 == 0 else (1, 0)):
                results[side].append(sample(sources[side], Path(directory) / "uncached"))
    report = {}
    for name, rows in zip(("before", "after"), results):
        report[name] = {"samples": rows, "median_import_ms": statistics.median(r["import_ms"] for r in rows),
                        "median_process_ms": statistics.median(r["process_ms"] for r in rows)}
    report["scope"] = "Source imports with bytecode cache disabled. Excludes service initialisation, WebView2 and OS-cold startup."
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
