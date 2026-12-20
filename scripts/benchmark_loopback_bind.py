"""Compare desktop and standard HTTP binds using a synthetic resolver.

Only ephemeral IPv4 loopback sockets are opened. No DNS queries are made.
This measures socket binding, not backend or WebView startup.
"""
from __future__ import annotations

import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import socket
import statistics
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from omnix.desktop_server import DesktopServer, Handler


def measure(samples: int, delay_ms: int) -> dict:
    calls = {"standard": 0, "desktop": 0}
    elapsed = {"standard": [], "desktop": []}
    current = "standard"

    def resolver(host):
        calls[current] += 1
        if delay_ms:
            time.sleep(delay_ms / 1000)
        return host

    # Use the real desktop bind implementation without starting the database,
    # task service or HTTP handlers. Both paths use the same socket constructor.
    class DesktopBind(DesktopServer):
        def __init__(self):
            ThreadingHTTPServer.__init__(self, ("127.0.0.1", 0), Handler)

    with patch.object(socket, "getfqdn", resolver):
        for index in range(samples):
            order = ("standard", "desktop") if index % 2 == 0 else ("desktop", "standard")
            for current in order:
                start = time.perf_counter()
                server = (ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                          if current == "standard" else DesktopBind())
                elapsed[current].append((time.perf_counter() - start) * 1000)
                ThreadingHTTPServer.server_close(server)
    return {"resolver_delay_ms": delay_ms, "resolver_calls": calls,
            "median_bind_ms": {key: statistics.median(values) for key, values in elapsed.items()}}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=int, choices=range(1, 51), default=20)
    args = parser.parse_args()
    print(json.dumps({"scope": "Loopback socket bind only, synthetic resolver, no DNS or WebView",
                      "samples_per_variant": args.samples,
                      "results": [measure(args.samples, delay) for delay in (0, 20)]}, indent=2))


if __name__ == "__main__":
    main()
