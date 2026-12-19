"""Measure isolated local backend initialisation without providers or owner data."""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def child() -> None:
    root = Path(os.environ.get("OMNIX_BENCHMARK_ROOT", "")).resolve()
    temp = Path(tempfile.gettempdir()).resolve()
    if (not os.environ.get("OMNIX_BENCHMARK_ROOT") or root.parent.parent != temp
            or not root.parent.name.startswith("omnix-startup-benchmark-")
            or not root.name.isdecimal() or not root.is_dir()
            or any(os.environ.get(key) != str(root / name) for key, name in (
                ("OMNIX_DATA_DIR", "data"), ("OMNIX_VAULT_DIR", "vault"), ("OMNIX_SKILLS_DIR", "skills")))):
        raise RuntimeError("A disposable synthetic benchmark directory is required")
    start = time.perf_counter_ns()
    from omnix.desktop_server import DesktopServer, Handler
    imported = time.perf_counter_ns()
    server = DesktopServer(("127.0.0.1", 0), Handler)
    ready = time.perf_counter_ns()
    server.server_close()
    print(json.dumps({"import_ms": (imported - start) / 1e6, "construct_ms": (ready - imported) / 1e6,
                      "total_ms": (ready - start) / 1e6}))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        child()
        return
    if not 1 <= args.runs <= 20:
        parser.error("runs must be between 1 and 20")
    samples = []
    with tempfile.TemporaryDirectory(prefix="omnix-startup-benchmark-") as root:
        for index in range(args.runs):
            fixture = Path(root) / str(index)
            fixture.mkdir()
            env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "COMSPEC") if key in os.environ}
            env.update({"OMNIX_BENCHMARK_ROOT": str(fixture), "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
                        "PYTHONNOUSERSITE": "1", "OMNIX_DATA_DIR": str(fixture / "data"),
                        "OMNIX_VAULT_DIR": str(fixture / "vault"), "OMNIX_SKILLS_DIR": str(fixture / "skills"),
                        "HOME": str(fixture), "USERPROFILE": str(fixture),
                        "APPDATA": str(fixture / "appdata"), "LOCALAPPDATA": str(fixture / "localappdata")})
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child"], env=env,
                                    capture_output=True, text=True, timeout=60, check=True)
            samples.append(json.loads(result.stdout))
    print(json.dumps({"runs": len(samples), "median_ms": {key: round(statistics.median(row[key] for row in samples), 3)
          for key in samples[0]}, "scope": "fresh Python process and fresh synthetic data; OS caches uncontrolled"}, sort_keys=True))


if __name__ == "__main__":
    main()
