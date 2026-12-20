"""Compare authenticated health startup for two trusted local source checkouts.

Alternates fresh-data processes with bytecode caches disabled. OS caches and
host load are uncontrolled. This excludes packaged launch and WebView2.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


def summarise(rows: list[dict]) -> dict:
    if not rows:
        raise ValueError("At least one sample is required")
    return {key: round(statistics.median(row[key] for row in rows), 3) for key in rows[0]}


def sample(source: Path, directory: Path) -> dict:
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH") if key in os.environ}
    env.update({key: str(directory) for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                               "OMNIX_DATA_DIR", "OMNIX_VAULT_DIR")})
    env["OMNIX_IPC_TOKEN"] = "benchmark-only"
    child = Path(__file__).with_name("benchmark_backend_startup.py").resolve()
    start = time.perf_counter()
    result = subprocess.run([sys.executable, "-I", "-B", str(child), "--child-source", str(source)],
                            cwd=directory, env=env, capture_output=True, text=True, check=True, timeout=60)
    row = json.loads(result.stdout)
    row["process_total_ms"] = (time.perf_counter() - start) * 1000
    row["health_ready_ms"] = row["import_ms"] + row["initialisation_ms"] + row["health_ms"]
    return row


def compare(baseline: Path, candidate: Path, pairs: int) -> dict:
    if not 2 <= pairs <= 10:
        raise ValueError("Use 2–10 alternating pairs")
    sources = {"baseline": baseline.resolve(strict=True), "candidate": candidate.resolve(strict=True)}
    if not all((source / "omnix" / "desktop_server.py").is_file() for source in sources.values()):
        raise ValueError("Each source must contain omnix/desktop_server.py")
    rows: dict[str, list[dict]] = {name: [] for name in sources}
    with tempfile.TemporaryDirectory(prefix="omnix-backend-pairs-") as root:
        for index in range(pairs):
            for name in (list(sources) if index % 2 == 0 else list(reversed(sources))):
                directory = Path(root) / f"{index}-{name}"
                directory.mkdir()
                rows[name].append(sample(sources[name], directory))
    return {"samples_ms": rows, "medians_ms": {name: summarise(values) for name, values in rows.items()},
            "scope": "Fresh backend processes and data, bytecode disabled; OS caches and load uncontrolled. "
                     "Process total includes shutdown. Excludes packaged launch and WebView2."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-src", type=Path, required=True)
    parser.add_argument("--candidate-src", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=5)
    args = parser.parse_args()
    try:
        result = compare(args.baseline_src, args.candidate_src, args.pairs)
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "Backend startup comparison could not be completed.\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
