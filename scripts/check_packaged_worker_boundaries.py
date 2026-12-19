"""Opt-in hosted CI check of an instrumented, separately packaged worker image.

The product image has no probe entry point. Exact product-image boot and
protocol checks remain separate and must pass independently.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import select
import socket
import subprocess
import uuid

from omnix.windows_lpac_diagnostics import classify_lpac_boot

try:
    from .check_packaged_lpac_protocol_boundaries import _run_case
    from .lpac_worker_boundary_probe import MARKER, PROTECTED_MARKER, dpapi_transform
except ImportError:
    from check_packaged_lpac_protocol_boundaries import _run_case
    from lpac_worker_boundary_probe import MARKER, PROTECTED_MARKER, dpapi_transform

_ALLOWED = dict.fromkeys(("inside_file", "outside_file", "parent_process", "loopback",
                          "child_process", "synthetic_dpapi"), "allowed")
_ISOLATED = _ALLOWED | dict.fromkeys(("outside_file", "parent_process", "loopback",
                                      "child_process", "synthetic_dpapi"), "denied")


def _host_environment() -> dict[str, str]:
    root = os.environ["SystemRoot"]
    local = os.environ["LOCALAPPDATA"]
    return {"SystemRoot": root, "WINDIR": root, "LOCALAPPDATA": local,
            "PATH": str(Path(root) / "System32"), "TEMP": str(Path(local) / "Temp"),
            "TMP": str(Path(local) / "Temp")}


def check_worker_boundaries(bundle: Path, *, immutable_runtime: bool = False) -> None:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_WORKER_BOUNDARY_DIAGNOSTIC") != "1"):
        raise RuntimeError("explicit disposable hosted Windows diagnostic required")
    bundle = bundle.resolve(strict=True)
    executable = bundle / "omnix-backend.exe"
    internal = bundle / "_internal"
    if not executable.is_file() or not internal.is_dir():
        raise RuntimeError("instrumented packaged worker is unavailable")
    nonce = uuid.uuid4().hex
    paths = (internal / f"omnix-boundary-{nonce}.txt",
             Path(os.environ["LOCALAPPDATA"]) / f"omnix-boundary-{nonce}.txt",
             internal / f"omnix-boundary-{nonce}.dpapi")
    created: list[Path] = []
    try:
        encrypted = dpapi_transform(PROTECTED_MARKER, protect=True)
        if encrypted is None or dpapi_transform(encrypted, protect=False) != PROTECTED_MARKER:
            raise RuntimeError("synthetic DPAPI host positive control failed")
        for path, content in zip(paths, (MARKER, MARKER, encrypted)):
            with path.open("xb") as stream:
                created.append(path)
                stream.write(content)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(2)
            listener.settimeout(5)
            port = listener.getsockname()[1]
            if port < 1024:
                raise RuntimeError("unexpected loopback fixture port")
            request = json.dumps({"nonce": nonce, "port": port, "parent_pid": os.getpid()},
                                 separators=(",", ":")).encode("ascii") + b"\n"
            for label in ("provider", "guardian"):
                argument = f"--{label}-boundary-probe"
                host = subprocess.run([str(executable), argument], input=request, capture_output=True,
                                      cwd=bundle, env=_host_environment(), timeout=30, check=False)
                if (host.returncode != 0 or len(host.stdout) > 4096 or len(host.stderr) > 4096
                        or json.loads(host.stdout) != _ALLOWED):
                    raise RuntimeError(f"instrumented {label} host positive control failed")
                connection, _ = listener.accept()
                connection.close()
                code, output, error = _run_case(executable, argument, request, immutable_runtime=immutable_runtime)
                if code != 0 or len(output) > 4096 or len(error) > 4096:
                    diagnostic = classify_lpac_boot(error, output, code, "exit")
                    raise RuntimeError(f"instrumented {label} LPAC boot unverified: {json.dumps(diagnostic, sort_keys=True)}")
                try:
                    result = json.loads(output)
                except (ValueError, UnicodeError):
                    raise RuntimeError(f"instrumented {label} LPAC response invalid") from None
                if result != _ISOLATED or select.select([listener], [], [], 0)[0]:
                    raise RuntimeError(f"instrumented {label} LPAC boundary failed or was inconclusive")
                print(f"Instrumented packaged {label} synthetic boundaries passed; shipping image remains separately gated")
    finally:
        for path in reversed(created):
            path.unlink()


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the instrumented onedir build")
    check_worker_boundaries(Path(selected), immutable_runtime=os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") == "1")
