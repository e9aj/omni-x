"""Read-only, digest-bound pages of the observations used in a matched comparison."""

import hashlib
import json
import re

from .workforce_applied_monitor import applied_monitor_comparison
from .workforce_matched_comparison import _matched_rows, _rows
from .workforce_restored_monitor import restored_monitor_comparison


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def matched_review_page(store, ident, comparison, offset, expected_sha256):
    """Return only matched task metadata. A page never changes a proposal or a team."""
    if (not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident)
            or not isinstance(comparison, str) or comparison not in {"applied", "restored"} or type(offset) is not int
            or not 0 <= offset < 100 or offset % 10 or not isinstance(expected_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)):
        raise ValueError("Matched evidence page parameters are invalid.")
    with store._lock:
        proposal = store.workforce_improvement_proposal(ident)
        if not proposal:
            raise ValueError("The proposal is unavailable.")
        current = store._exact_improvement_evidence(proposal) == proposal["evidence"]
        applied = applied_monitor_comparison(store.db, proposal, current)
        monitor = applied if comparison == "applied" else restored_monitor_comparison(store.db, proposal, applied)
        if (not monitor or monitor["status"] != "observational" or not monitor["matched"]
                or monitor["matched"]["status"] != "matched"):
            raise ValueError("A verified matched comparison is required.")
        matched = monitor["matched"]
        if matched["review_sha256"] != expected_sha256:
            raise ValueError("Matched evidence changed; reload the comparison.")
        if comparison == "applied":
            left_revision, right_revision = monitor["source_revision"], monitor["revision"]
            left_limit = 500
        else:
            left_revision, right_revision = monitor["applied_revision"], monitor["restored_revision"]
            left_limit = 100
        left = _rows(store.db, proposal, left_revision, left_limit)
        right = _rows(store.db, proposal, right_revision, 100)
        _, _, groups = _matched_rows(store.db, left, right)
        if _digest(groups) != expected_sha256:
            raise ValueError("Matched evidence changed; reload the comparison.")
        pairs = [{"scope_sha256": _digest(key), "left": a, "right": b}
                 for key, left_group, right_group in groups for a, b in zip(left_group, right_group)]
        if offset >= len(pairs):
            raise ValueError("Matched evidence page is unavailable.")
        end = min(offset + 10, len(pairs))
        return {"proposal_id": ident, "comparison": comparison, "left_revision": left_revision,
                "right_revision": right_revision, "review_sha256": expected_sha256,
                "sample_sha256": matched["sample_sha256"], "pair_count": len(pairs),
                "offset": offset, "next_offset": end if end < len(pairs) else None, "pairs": pairs[offset:end],
                "provenance": "exact_matched_observation_metadata_no_task_content"}
