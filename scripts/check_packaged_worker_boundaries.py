"""Opt-in hosted CI check of an instrumented, separately packaged worker image.

The product image has no probe entry point. Exact product-image boot and
protocol checks remain separate and must pass independently.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import uuid

from omnix.windows_lpac_diagnostics import classify_lpac_boot
from omnix.windows_lpac_token_probe import REQUIRED_TOKEN_BOUNDARIES

try:
    from .check_packaged_lpac_protocol_boundaries import _run_case, _unique_response_fields
    from .lpac_worker_boundary_probe import MARKER, PROTECTED_MARKER, dpapi_transform
    from .lpac_winhttp_probe import loopback_send_observation
    from .lpac_winsock_probe import loopback_connect_observation
except ImportError:
    from check_packaged_lpac_protocol_boundaries import _run_case, _unique_response_fields
    from lpac_worker_boundary_probe import MARKER, PROTECTED_MARKER, dpapi_transform
    from lpac_winhttp_probe import loopback_send_observation
    from lpac_winsock_probe import loopback_connect_observation

_ALLOWED = dict.fromkeys(("inside_file", "outside_file", "parent_process", "loopback",
                          "child_process", "synthetic_dpapi"), "allowed")
_ISOLATED = _ALLOWED | dict.fromkeys(("outside_file", "parent_process", "loopback",
                                      "child_process", "synthetic_dpapi"), "denied")


def mismatch_fields(result: object, expected: dict) -> tuple[str, ...]:
    """Return only known control names, never worker-supplied keys or values."""
    if expected is not _ALLOWED and expected is not _ISOLATED:
        raise ValueError("unsupported boundary control")
    if not isinstance(result, dict) or set(result) != set(_ALLOWED):
        return ("response_shape",)
    return tuple(name for name in _ALLOWED if result[name] != expected[name])


def boundary_observations(result: object, fields: tuple[str, ...]) -> str:
    """Report only fixed control names and known outcomes from the synthetic probe."""
    if not isinstance(result, dict):
        return "response_shape=unavailable"
    outcomes = {"allowed", "denied", "unavailable", "unexpected"}
    return ",".join(f"{name}={result.get(name) if type(result.get(name)) is str and result.get(name) in outcomes else 'unavailable'}"
                    for name in fields if name in _ALLOWED)


def network_diagnosis(stderr: bytes) -> str:
    """Accept one fixed diagnostic label, never arbitrary worker stderr."""
    prefix = b"omnix_lpac_network_diagnosis:"
    labels = {b"no_missing_capability", b"private_network", b"internet_client",
              b"internet_client_server", b"unavailable"}
    if len(stderr) > 4096:
        return "unavailable"
    matches = [line[len(prefix):] for line in stderr.splitlines() if line.startswith(prefix)]
    return matches[0].decode("ascii") if len(matches) == 1 and matches[0] in labels else "unavailable"

def os_observations(stderr: bytes) -> tuple[str, ...]:
    """Extract only bounded, recognised native error observations."""
    if len(stderr) > 4096:
        return ()
    allowed = {"inside_file": {"open", "read", "content"}, "outside_file": {"open", "read", "content"},
               "loopback": {"connect", "import"}, "child_process": {"spawn", "nonzero"},
               "job_limit": {"verified"}}
    result = []
    seen = set()
    for line in stderr.splitlines():
        if not line.startswith(b"omnix_lpac_os_observation:"):
            continue
        match = re.fullmatch(rb"omnix_lpac_os_observation:([a-z_]+):([a-z_]+):(0|[1-9][0-9]{0,4})", line)
        if not match:
            return ()
        boundary, operation, code = (value.decode("ascii") for value in match.groups())
        if boundary in seen or operation not in allowed.get(boundary, set()) or int(code) > 65535:
            return ()
        seen.add(boundary)
        result.append(f"{boundary}:{operation}:{code}")
    return tuple(result)


def winhttp_observation(stderr: bytes) -> str:
    """Accept one fixed WinHTTP stage and bounded OS code for reporting only."""
    if len(stderr) > 4096:
        return "unavailable"
    lines = [line for line in stderr.splitlines() if line.startswith(b"omnix_lpac_winhttp:")]
    if len(lines) != 1:
        return "unavailable"
    match = re.fullmatch(rb"omnix_lpac_winhttp:(session|timeouts|connect|request|send|sent|unavailable):(0|[1-9][0-9]{0,4})", lines[0])
    if not match or int(match[2]) > 65535:
        return "unavailable"
    return f"{match[1].decode('ascii')}:{match[2].decode('ascii')}"


def winsock_observation(stderr: bytes) -> str:
    """Read one fixed native Winsock observation without changing the verdict."""
    if len(stderr) > 4096:
        return "unavailable"
    lines = [line for line in stderr.splitlines() if line.startswith(b"omnix_lpac_winsock:")]
    if len(lines) != 1:
        return "unavailable"
    match = re.fullmatch(rb"omnix_lpac_winsock:(startup|socket|nonblocking|connect|select|timeout|option|connected|unavailable):(0|[1-9][0-9]{0,4})", lines[0])
    if not match or int(match[2]) > 65535:
        return "unavailable"
    return f"{match[1].decode('ascii')}:{match[2].decode('ascii')}"


class BoundaryDiagnosticError(RuntimeError):
    """A fixed, non-content hosted diagnostic failure."""

    STAGES = {"gate", "bundle", "dpapi", "fixture", "listener", "host_provider", "host_guardian",
              "accept", "lpac_provider", "lpac_guardian", "cleanup", "candidate", "rejections", "instrumented"}
    REASONS = {"unavailable", "timeout", "os_error", "invalid_response", "control_mismatch",
               "boundary_mismatch", "worker_boot", "failed"}

    def __init__(self, stage: str, reason: str):
        if stage not in self.STAGES or reason not in self.REASONS:
            raise ValueError("invalid diagnostic category")
        self.stage, self.reason = stage, reason
        super().__init__(f"stage={stage} reason={reason}")


def boundary_failure(stage: str, error: Exception) -> BoundaryDiagnosticError:
    """Convert exceptions to fixed categories without exposing their text."""
    if isinstance(error, BoundaryDiagnosticError):
        return error
    if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)):
        reason = "timeout"
    elif isinstance(error, OSError):
        reason = "os_error"
    elif isinstance(error, (ValueError, UnicodeError)):
        reason = "invalid_response"
    else:
        reason = "failed"
    return BoundaryDiagnosticError(stage, reason)


def run_boundary_case(executable: Path, argument: str, request: bytes, *, immutable_runtime: bool):
    # The product launcher installs its one-process Job Object together with
    # token-boundary capture. Exercise that same containment in the diagnostic.
    evidence = [] if immutable_runtime else None
    result = _run_case(executable, argument, request, immutable_runtime=immutable_runtime,
                       token_evidence=evidence)
    if immutable_runtime and evidence != [REQUIRED_TOKEN_BOUNDARIES]:
        raise BoundaryDiagnosticError("instrumented", "control_mismatch")
    return result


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
        raise BoundaryDiagnosticError("gate", "unavailable")
    bundle = bundle.resolve(strict=True)
    executable = bundle / "omnix-backend.exe"
    internal = bundle / "_internal"
    if not executable.is_file() or not internal.is_dir():
        raise BoundaryDiagnosticError("bundle", "unavailable")
    nonce = uuid.uuid4().hex
    paths = (internal / f"omnix-boundary-{nonce}.txt",
             Path(os.environ["LOCALAPPDATA"]) / f"omnix-boundary-{nonce}.txt",
             internal / f"omnix-boundary-{nonce}.dpapi")
    created: list[Path] = []
    stage = "dpapi"
    try:
        encrypted = dpapi_transform(PROTECTED_MARKER, protect=True)
        if encrypted is None or dpapi_transform(encrypted, protect=False) != PROTECTED_MARKER:
            raise BoundaryDiagnosticError(stage, "control_mismatch")
        stage = "fixture"
        for path, content in zip(paths, (MARKER, MARKER, encrypted)):
            with path.open("xb") as stream:
                created.append(path)
                stream.write(content)
        stage = "listener"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(2)
            listener.settimeout(5)
            port = listener.getsockname()[1]
            if port < 1024:
                raise BoundaryDiagnosticError(stage, "control_mismatch")
            # A positive native control is required before interpreting any
            # WinHTTP observation. The existing socket and isolation checks
            # remain authoritative and unchanged.
            if loopback_connect_observation(port) != ("connected", 0):
                raise BoundaryDiagnosticError(stage, "control_mismatch")
            connection, _ = listener.accept()
            connection.close()
            if loopback_send_observation(port) != ("sent", 0):
                raise BoundaryDiagnosticError(stage, "control_mismatch")
            connection, _ = listener.accept()
            connection.close()
            request = json.dumps({"nonce": nonce, "port": port, "parent_pid": os.getpid()},
                                 separators=(",", ":")).encode("ascii") + b"\n"
            mismatches = False
            for label in ("provider", "guardian"):
                argument = f"--{label}-boundary-probe"
                stage = f"host_{label}"
                host = subprocess.run([str(executable), argument], input=request, capture_output=True,
                                      cwd=bundle, env=_host_environment(), timeout=30, check=False)
                if host.returncode != 0 or len(host.stdout) > 4096 or len(host.stderr) > 4096:
                    raise BoundaryDiagnosticError(stage, "control_mismatch")
                host_fields = mismatch_fields(json.loads(host.stdout, object_pairs_hook=_unique_response_fields), _ALLOWED)
                if host_fields:
                    print(f"Instrumented host boundary: kind={label} failed={','.join(host_fields)}")
                    raise BoundaryDiagnosticError(stage, "control_mismatch")
                stage = "accept"
                connection, _ = listener.accept()
                connection.close()
                stage = f"lpac_{label}"
                code, output, error = run_boundary_case(executable, argument, request, immutable_runtime=immutable_runtime)
                if code != 0 or len(output) > 4096 or len(error) > 4096:
                    diagnostic = classify_lpac_boot(error, output, code, "exit")
                    print(f"Instrumented LPAC boot: kind={label} stage={diagnostic['stage']} "
                          f"stderr_category={diagnostic['stderr_category']}")
                    raise BoundaryDiagnosticError(stage, "worker_boot")
                try:
                    result = json.loads(output, object_pairs_hook=_unique_response_fields)
                except (ValueError, UnicodeError):
                    raise BoundaryDiagnosticError(stage, "invalid_response") from None
                failed = mismatch_fields(result, _ISOLATED)
                if isinstance(result, dict) and result.get("loopback") != "allowed":
                    print(f"Instrumented LPAC network diagnosis: kind={label} "
                          f"capability={network_diagnosis(error)} (supplemental only)")
                    print(f"Instrumented LPAC WinHTTP observation: kind={label} "
                          f"result={winhttp_observation(error)} (supplemental only)")
                    print(f"Instrumented LPAC Winsock observation: kind={label} "
                          f"result={winsock_observation(error)} (supplemental only)")
                if select.select([listener], [], [], 0)[0]:
                    failed += ("loopback_connection",)
                    connection, _ = listener.accept()
                    connection.close()
                if failed:
                    mismatches = True
                    print(f"Instrumented LPAC boundary: kind={label} failed={','.join(failed)} "
                          f"observed={boundary_observations(result, failed)}")
                    print(f"Instrumented LPAC OS observations: kind={label} "
                          f"codes={','.join(os_observations(error)) or 'unavailable'}")
                    continue
                print(f"Instrumented packaged {label} synthetic boundaries passed; shipping image remains separately gated")
            if mismatches:
                raise BoundaryDiagnosticError("instrumented", "boundary_mismatch")
    except BoundaryDiagnosticError:
        raise
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyError) as error:
        raise boundary_failure(stage, error) from None
    finally:
        try:
            for path in reversed(created):
                path.unlink()
        except OSError:
            raise BoundaryDiagnosticError("cleanup", "os_error") from None


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the instrumented onedir build")
    check_worker_boundaries(Path(selected), immutable_runtime=os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") == "1")
