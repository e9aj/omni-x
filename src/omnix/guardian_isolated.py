"""Gated Guardian LPAC broker: host reads approved files, worker sees content only.

The production switch remains false until the packaged onedir worker and its
filesystem, network, process and credential boundaries pass independent tests.
The existing in-process Guardian journey remains available while this is off.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from .guardian_isolated_worker import MAX_REQUEST_BYTES, MAX_SOURCE_BYTES, MAX_FINDINGS, PROTOCOL_VERSION
from .windows_lpac_worker import LpacUnavailable, LpacWorker


PRODUCT_LPAC_GUARDIAN_VERIFIED = False


def isolated_guardian_ready() -> bool:
    """An immutable release gate, not a user preference or environment switch."""
    return PRODUCT_LPAC_GUARDIAN_VERIFIED


def _exchange_lpac(request: bytes) -> bytes:
    """Send one bounded request through three exact inherited LPAC pipe handles."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        raise LpacUnavailable("packaged Windows Guardian isolation is unavailable")
    import msvcrt

    executable = Path(sys.executable)
    if executable.name.casefold() != "omnix-backend.exe" or not (executable.parent / "_internal").is_dir():
        raise LpacUnavailable("packaged Windows Guardian worker image is unavailable")
    if not isinstance(request, bytes) or len(request) > MAX_REQUEST_BYTES or not request.endswith(b"\n"):
        raise LpacUnavailable("Guardian isolated request exceeds its bounded protocol")
    opened: set[int] = set()

    def pipe() -> tuple[int, int]:
        pair = os.pipe()
        opened.update(pair)
        return pair

    def close_fd(fd: int) -> None:
        if fd in opened:
            os.close(fd)
            opened.remove(fd)

    try:
        child_stdin, parent_stdin = pipe()
        parent_stdout, child_stdout = pipe()
        parent_stderr, child_stderr = pipe()
        for fd in (child_stdin, child_stdout, child_stderr):
            os.set_inheritable(fd, True)
        handles = tuple(msvcrt.get_osfhandle(fd) for fd in (child_stdin, child_stdout, child_stderr))
        with LpacWorker(executable, ("--guardian-secret-worker",), ipc_handles=handles, stage_bundle=True) as worker:
            for fd in (child_stdin, child_stdout, child_stderr):
                close_fd(fd)
            try:
                view = memoryview(request)
                while view:
                    sent = os.write(parent_stdin, view)
                    if sent <= 0:
                        raise LpacUnavailable("Guardian isolated IPC failed")
                    view = view[sent:]
            except (OSError, BrokenPipeError) as exc:
                raise LpacUnavailable("Guardian isolated IPC failed") from exc
            finally:
                close_fd(parent_stdin)
            code = worker.wait(30_000)
            output = os.read(parent_stdout, 4096)
            os.read(parent_stderr, 4096)  # Never log worker paths or source.
        if code != 0:
            raise LpacUnavailable("Guardian isolated worker did not complete")
        return output
    finally:
        for fd in tuple(opened):
            close_fd(fd)


def review_python_secret_candidates_isolated(root: Path, relative_path: object) -> dict:
    """Review a host-approved file; validate every worker datum before persistence."""
    if not isolated_guardian_ready():
        raise LpacUnavailable("Guardian LPAC product path is not yet verified")
    from .document_intelligence import DocumentError, DocumentExtractor
    from .security_assessments import EMAIL, SECRET, _secret_candidate_finding

    if (not isinstance(relative_path, str) or not relative_path.strip() or len(relative_path) > 400
            or any(ord(char) < 32 for char in relative_path) or EMAIL.search(relative_path)
            or SECRET.search(relative_path)):
        raise ValueError("secret review path is invalid")
    try:
        source = DocumentExtractor(root).read_source_text(relative_path, max_bytes=MAX_SOURCE_BYTES)
    except DocumentError as exc:
        raise ValueError(str(exc)) from exc
    encoded = source.encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    request = json.dumps({"version": PROTOCOL_VERSION, "kind": "python_secret_candidates", "source": source},
                         ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    if len(request) > MAX_REQUEST_BYTES:
        raise LpacUnavailable("Guardian isolated request exceeds its bounded protocol")
    output = _exchange_lpac(request)
    try:
        def unique_object(pairs):
            item = {}
            for key, value in pairs:
                if key in item:
                    raise ValueError("duplicate worker field")
                item[key] = value
            return item
        result = json.loads(output, object_pairs_hook=unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise LpacUnavailable("Guardian isolated response is invalid") from exc
    line_count = len(source.splitlines())
    lines = result.get("lines") if isinstance(result, dict) else None
    if (not isinstance(result, dict) or set(result) != {"version", "sha256", "line_count", "lines"}
            or type(result["version"]) is not int or result["version"] != PROTOCOL_VERSION
            or result["sha256"] != digest or type(result["line_count"]) is not int
            or result["line_count"] != line_count or not isinstance(lines, list)
            or len(lines) > MAX_FINDINGS or any(type(line) is not int or line < 1 or line > line_count for line in lines)
            or lines != sorted(set(lines))):
        raise LpacUnavailable("Guardian isolated response failed host verification")
    findings = [_secret_candidate_finding(line) for line in lines]
    return {"path": relative_path.replace("\\", "/"), "sha256": digest, "bytes": len(encoded),
            "line_count": line_count, "rule_set": "omnix-python-secret-candidates-v1", "findings": findings}
