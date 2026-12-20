"""Conservative local outlines for plain-language Goal objectives.

This is a drafting aid. The full objective remains authoritative context for
every milestone and the owner must review, save and start the plan separately.
"""
import re

_VERBS = r"compare|evaluate|review|inspect|analyse|analyze|summarise|summarize|write|produce|prepare|draft|build|implement|test|verify|plan"
_START = re.compile(rf"^({_VERBS})\b", re.I)
_JOIN = re.compile(rf"\s+(?:and then|then|and)\s+(?=(?:{_VERBS})\b)", re.I)
_AMBIGUOUS = re.compile(r"""[\n\r;\x60"'“”]|\b(?:unless|if|except|without|must|should|never|before|after|do not)\b""", re.I)


def objective_outline(source: str) -> list[str] | None:
    """Return a bounded editable outline only for recognised, simple prose."""
    if not 1 <= len(source) <= 350 or _AMBIGUOUS.search(source):
        return None
    start = _START.match(source)
    if not start:
        return None
    # Multiple sentences may contain context, examples or restrictions.
    text = source.rstrip(".!?").strip()
    if re.search(r"[.!?]", text):
        return None
    parts = _JOIN.split(text)
    if len(parts) > 1:
        if len(parts) > 6 or any(not _START.match(part) or len(part.split()) < 2 for part in parts):
            return None
        if len({" ".join(part.casefold().split()) for part in parts}) != len(parts):
            return None
        return [part[0].upper() + part[1:] for part in parts]

    verb = start.group(1).lower()
    quoted = f"“{text}”"
    if verb in {"compare", "evaluate"}:
        return [
            f"Identify the items and comparison criteria required by {quoted}.",
            f"Evaluate the items against those criteria for {quoted}.",
            f"Record the differences, supporting evidence and unresolved questions for {quoted}.",
        ]
    if verb in {"review", "inspect", "analyse", "analyze", "verify", "test"}:
        return [
            f"Identify the available inputs and checks for {quoted}.",
            f"Perform the requested review or checks for {quoted} within the agreed scope.",
            f"Record findings, evidence and remaining gaps for {quoted}.",
        ]
    if verb in {"build", "implement"}:
        return [
            f"Identify the requirements and constraints for {quoted}.",
            f"Produce the requested implementation for {quoted} within the agreed scope.",
            f"Verify the result against the requirements and record evidence for {quoted}.",
        ]
    if verb == "plan":
        return [
            f"Identify the scope, constraints and dependencies for {quoted}.",
            f"Draft an ordered plan for {quoted}.",
            f"Check the plan for missing dependencies and unresolved decisions for {quoted}.",
        ]
    if re.search(r"\b(?:report|summary|summaries|summarise|summarize)\b", text, re.I) or verb in {"summarise", "summarize"}:
        return [
            f"Identify the relevant available material and scope for {quoted}.",
            f"Prepare the requested summary or report for {quoted}.",
            f"Check the result against the available material and record gaps for {quoted}.",
        ]
    return None
