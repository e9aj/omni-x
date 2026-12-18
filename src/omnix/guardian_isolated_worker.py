"""Stateless Guardian secret-candidate parser for a future LPAC product worker.

The worker receives only bounded source content over stdin. It has no path,
credential, assessment state, network endpoint or authority to record findings.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import sys


MAX_SOURCE_BYTES = 512_000
MAX_REQUEST_BYTES = 1_100_000
MAX_FINDINGS = 50
PROTOCOL_VERSION = 1
_CANDIDATE = re.compile(r"(?i)^(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|private[_-]?key)$")


def candidate_lines(source: str) -> list[int]:
    """Return line numbers only; Python source is parsed and never executed."""
    if not isinstance(source, str) or len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ValueError("Guardian source exceeds its bounded input")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise ValueError("Guardian review requires parseable Python source") from exc
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            names, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            names, value = [node.target], node.value
        else:
            continue
        if (isinstance(value, ast.Constant) and isinstance(value.value, str) and len(value.value) >= 8
                and any(isinstance(name, ast.Name) and _CANDIDATE.fullmatch(name.id) for name in names)):
            lines.add(node.lineno)
            if len(lines) >= MAX_FINDINGS:
                break
    return sorted(lines)


def review_request(raw: bytes) -> dict:
    if not isinstance(raw, bytes) or not raw.endswith(b"\n") or len(raw) > MAX_REQUEST_BYTES:
        raise ValueError("Guardian worker input is invalid")
    try:
        def unique_object(pairs):
            item = {}
            for key, value in pairs:
                if key in item:
                    raise ValueError("duplicate worker field")
                item[key] = value
            return item
        request = json.loads(raw, object_pairs_hook=unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise ValueError("Guardian worker input is invalid") from exc
    if (not isinstance(request, dict) or set(request) != {"version", "kind", "source"}
            or type(request["version"]) is not int or request["version"] != PROTOCOL_VERSION
            or request["kind"] != "python_secret_candidates" or not isinstance(request["source"], str)):
        raise ValueError("Guardian worker input is invalid")
    source = request["source"]
    lines = candidate_lines(source)
    return {"version": PROTOCOL_VERSION, "sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "line_count": len(source.splitlines()), "lines": lines}


def worker_main() -> int:
    try:
        raw = sys.stdin.buffer.readline(MAX_REQUEST_BYTES + 1)
        response = review_request(raw)
        sys.stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        return 0
    except Exception:
        # Never echo source text, parser errors or a path into the pipe/log.
        sys.stdout.write('{"error":"Guardian isolated review failed"}\n')
        sys.stdout.flush()
        return 1


if __name__ == "__main__":
    raise SystemExit(worker_main())
