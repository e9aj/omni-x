"""Read-only, digest-bound pages of the observations used in a matched comparison."""

import hashlib
import json
import re

from .workforce_applied_monitor import applied_monitor_comparison
from .workforce_candidate_comparison import historical_candidate_comparison
from .workforce_matched_comparison import _groups, _matched_rows, _rows
from .workforce_restored_monitor import restored_monitor_comparison


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _coverage(db, left, right):
    """Explain exclusions using the same eligibility groups as the comparison."""
    left_groups, right_groups = _groups(db, left), _groups(db, right)

    def side(rows, groups, other):
        eligible = sum(len(group) for group in groups.values())
        no_scope = sum(len(group) for key, group in groups.items() if not other.get(key))
        surplus = sum(max(0, len(group) - len(other[key])) for key, group in groups.items() if other.get(key))
        return {"unusable_metadata": len(rows) - eligible, "no_matching_scope": no_scope, "surplus_in_scope": surplus}

    return {"left": side(left, left_groups, right_groups), "right": side(right, right_groups, left_groups)}


def matched_review_page(store, ident, comparison, offset, expected_sha256):
    """Return only matched task metadata. A page never changes a proposal or a team."""
    if (not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident)
            or not isinstance(comparison, str) or comparison not in {"candidate", "applied", "restored"} or type(offset) is not int
            or not 0 <= offset < 100 or offset % 10 or not isinstance(expected_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)):
        raise ValueError("Matched evidence page parameters are invalid.")
    with store._lock:
        proposal = store.workforce_improvement_proposal(ident)
        if not proposal:
            raise ValueError("The proposal is unavailable.")
        from .workforce_monitor_rebaseline import monitoring_baseline_current
        current = monitoring_baseline_current(store, proposal)
        if comparison == "candidate":
            monitor = historical_candidate_comparison(store.db, proposal, current)
        else:
            applied = applied_monitor_comparison(store.db, proposal, current)
            monitor = applied if comparison == "applied" else restored_monitor_comparison(store.db, proposal, applied)
        if (not monitor or monitor["status"] != "observational" or not monitor["matched"]
                or monitor["matched"]["status"] != "matched"):
            raise ValueError("A verified matched comparison is required.")
        matched = monitor["matched"]
        if matched["review_sha256"] != expected_sha256:
            raise ValueError("Matched evidence changed; reload the comparison.")
        if comparison == "candidate":
            left_revision, right_revision = proposal["source_revision"], monitor["candidate_revision"]
            left_limit = 500
        elif comparison == "applied":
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
        # Expose only allowlisted tool names and fingerprints of arbitrary route
        # and model strings. The same canonical key is bound into the review digest.
        pairs = [{"scope_sha256": _digest(key),
                  "scope": {"tools": list(key[1]), "route_sha256": _digest(key[0]),
                            "endpoint_scope_sha256": _digest(key[4]),
                            "requested_model_sha256": _digest(key[2]) if key[2] is not None else None,
                            "assignment_match": "exact_saved_assignment"},
                  "left": a, "right": b}
                 for key, left_group, right_group in groups for a, b in zip(left_group, right_group)]
        if offset >= len(pairs):
            raise ValueError("Matched evidence page is unavailable.")
        end = min(offset + 10, len(pairs))
        return {"proposal_id": ident, "comparison": comparison, "left_revision": left_revision,
                "right_revision": right_revision, "review_sha256": expected_sha256,
                "sample_sha256": matched["sample_sha256"], "pair_count": len(pairs),
                "offset": offset, "next_offset": end if end < len(pairs) else None, "pairs": pairs[offset:end],
                "coverage": _coverage(store.db, left, right),
                "provenance": "exact_matched_observation_metadata_no_task_content"}
