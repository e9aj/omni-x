"""Measure isolated desktop backend startup without accessing owner data or providers."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


def sample(source: Path) -> dict:
    import http.client
    import socket
    import threading

    # The only permitted connection is the synthetic loopback health request.
    connect = socket.socket.connect
    getaddrinfo = socket.getaddrinfo

    def loopback_resolve(host, *args, **kwargs):
        if host != "127.0.0.1":
            raise PermissionError("benchmark permits IPv4 loopback only")
        return getaddrinfo(host, *args, **kwargs)

    def loopback_connect(sock, address):
        if not isinstance(address, tuple) or address[0] != "127.0.0.1":
            raise PermissionError("benchmark permits IPv4 loopback only")
        return connect(sock, address)

    socket.socket.connect = loopback_connect
    socket.getaddrinfo = loopback_resolve
    # Read no existing bytecode caches and write none under the -B child.
    sys.pycache_prefix = str(Path(os.environ["OMNIX_DATA_DIR"]) / "unused-bytecode")
    sys.path.insert(0, str(source))
    start = time.perf_counter()
    from omnix.desktop_server import DesktopServer, Handler
    imported = time.perf_counter()
    server = DesktopServer(("127.0.0.1", 0), Handler)
    initialised = time.perf_counter()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        try:
            connection.request("GET", "/v1/health", headers={
                "Authorization": "Bearer benchmark-only", "Origin": "tauri://localhost"})
            response = connection.getresponse()
            if response.status != 200 or json.loads(response.read(4096)).get("status") != "ok":
                raise RuntimeError("benchmark health check failed")
        finally:
            connection.close()
        healthy = time.perf_counter()
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
    stopped = time.perf_counter()
    return {"import_ms": (imported - start) * 1000,
            "initialisation_ms": (initialised - imported) * 1000,
            "health_ms": (healthy - initialised) * 1000,
            "shutdown_ms": (stopped - healthy) * 1000}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=int, default=5, choices=range(1, 11))
    parser.add_argument("--child-source", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child_source:
        print(json.dumps(sample(args.child_source)))
        return
    source = Path(__file__).resolve().parents[1] / "src"
    def run_profile(directory):
        env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH") if key in os.environ}
        env.update({key: str(directory) for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "OMNIX_DATA_DIR", "OMNIX_VAULT_DIR")})
        env["OMNIX_IPC_TOKEN"] = "benchmark-only"
        started = time.perf_counter()
        child = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--child-source", str(source)],
                               cwd=directory, env=env, capture_output=True, text=True, check=True, timeout=60)
        row = json.loads(child.stdout)
        row["process_total_ms"] = (time.perf_counter() - started) * 1000
        return row

    rows = {"fresh_data": [], "reused_data": []}
    with tempfile.TemporaryDirectory(prefix="omnix-backend-benchmark-") as directory:
        root = Path(directory)
        reused = root / "reused"
        reused.mkdir()
        run_profile(reused)  # Seed the reused profile outside the measured samples.
        for index in range(args.samples):
            fresh = root / f"fresh-{index}"
            fresh.mkdir()
            order = (("fresh_data", fresh), ("reused_data", reused))
            for name, path in order if index % 2 == 0 else reversed(order):
                rows[name].append(run_profile(path))
    medians = {name: {key: statistics.median(row[key] for row in samples) for key in samples[0]}
               for name, samples in rows.items()}
    print(json.dumps({"samples": rows, "medians_ms": medians,
                      "scope": "Fresh backend processes with fresh or reused temporary data and bytecode caches disabled. OS caches are uncontrolled. Process total includes shutdown. Excludes WebView2 and packaged startup."}, indent=2))


if __name__ == "__main__":
    main()
