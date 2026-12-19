"""Gated Guardian LPAC broker: host reads approved files, worker sees content only.

The production switch remains false until the packaged onedir worker and its
filesystem, network, process and credential boundaries pass independent tests.
The existing in-process Guardian journey remains available while this is off.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import windows_lpac_worker
from .guardian_isolated_worker import MAX_REQUEST_BYTES, MAX_SOURCE_BYTES, MAX_FINDINGS, PROTOCOL_VERSION
from .owned_guardian_exchange import exchange_guardian_lpac
from .windows_lpac_worker import LpacUnavailable


PRODUCT_LPAC_GUARDIAN_VERIFIED = False


def isolated_guardian_ready() -> bool:
    """An immutable release gate, not a user preference or environment switch."""
    return PRODUCT_LPAC_GUARDIAN_VERIFIED is True and windows_lpac_worker.PRODUCT_LPAC_RUNTIME_VERIFIED is True


def _exchange_lpac(request: bytes, *, cancel_event=None, deadline: float | None = None) -> bytes:
    return exchange_guardian_lpac(request, cancel_event=cancel_event, deadline=deadline)


def review_python_secret_candidates_isolated(root: Path, relative_path: object, *, cancel_event=None,
                                             deadline: float | None = None) -> dict:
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
    output = _exchange_lpac(request, cancel_event=cancel_event, deadline=deadline)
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
