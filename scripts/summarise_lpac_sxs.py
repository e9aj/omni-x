"""Print fixed, path-free categories from a bounded Windows side-by-side trace."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


MAX_TRACE_BYTES = 4 * 1024 * 1024
ERROR_CODE = re.compile(r"\b0x[0-9a-fA-F]{1,8}\b")


def summarise_trace(path: Path) -> dict[str, object]:
    size = path.stat().st_size
    if not 0 <= size <= MAX_TRACE_BYTES:
        raise ValueError("side-by-side trace exceeds its size limit")
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        content = data.decode("utf-16", errors="replace")
    else:
        content = data.decode("utf-8-sig", errors="replace")
    counts = {
        "access_denied": 0,
        "assembly_resolution": 0,
        "manifest_parse": 0,
        "other_error": 0,
    }
    codes: set[str] = set()
    stages = {"generation_started": 0, "manifest_examined": 0, "assembly_resolution": 0, "generation_finished": 0}
    for line in content.splitlines()[:10_000]:
        lower = line.casefold()
        if re.match(r"\s*INFO\s*:", line, re.IGNORECASE):
            if "begin assembly probing" in lower or "begin activation context generation" in lower:
                stages["generation_started"] += 1
            elif "manifest" in lower:
                stages["manifest_examined"] += 1
            elif "assembly" in lower or "reference" in lower:
                stages["assembly_resolution"] += 1
            elif "end activation context generation" in lower:
                stages["generation_finished"] += 1
        # The parsed trace may contain unrelated processes and private paths.
        # No line, assembly identity, filename, or free text is emitted.
        if not re.match(r"\s*ERROR\s*:", line, re.IGNORECASE):
            continue
        if "access denied" in lower or "access is denied" in lower:
            category = "access_denied"
        elif "resolve reference" in lower or "assembly" in lower:
            category = "assembly_resolution"
        elif "manifest" in lower or "activation context" in lower:
            category = "manifest_parse"
        else:
            category = "other_error"
        counts[category] += 1
        codes.update(code.lower() for code in ERROR_CODE.findall(line))
    return {"error_categories": counts, "stage_counts": stages, "error_codes": sorted(codes)[:10],
            "line_count": min(len(content.splitlines()), 10_000), "truncated": len(content.splitlines()) > 10_000}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("expected one parsed side-by-side trace path")
    print("LPAC side-by-side trace summary: " + json.dumps(summarise_trace(Path(sys.argv[1])), sort_keys=True))
