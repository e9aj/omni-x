"""Parse explicitly labelled Goal criteria from an owner-authored objective.

This is a drafting aid only. It never creates or starts a goal. The original
objective, including constraints and context, remains available to each step.
"""
import re

from .store import _goal_criterion_key, _LEARNING_SECRET_MARKERS

_CRITERIA = re.compile(r"^\s{0,3}(?:#{1,6}\s+)?(?:acceptance criteria|deliverables|milestones)\s*:?\s*$", re.I)
_HEADING = re.compile(r"^\s{0,3}(?:#{1,6}\s+\S|[A-Za-z][A-Za-z 0-9_-]{0,50}:\s*.*$)")
_ITEM = re.compile(r"^\s*(?:[-*•]\s+|[0-9]{1,2}[.)]\s+)(.+)$")


def structured_goal_criteria(objective: str) -> list[str] | None:
    """Return explicit list items, or None when there is no labelled section.

    Reject ambiguous sections rather than turning instructions or constraints
    into executable milestones. Indented continuation lines belong to an item.
    """
    lines = objective.splitlines()
    headings = []
    fence = None
    saw_fence = False
    for index, line in enumerate(lines):
        stripped = line.lstrip()
        marker = re.match(r"(`{3,}|~{3,})", stripped)
        if marker:
            saw_fence = True
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is None and _CRITERIA.fullmatch(line):
            headings.append(index)
    if not headings:
        if saw_fence:
            raise ValueError("For objectives containing code blocks, add a labelled criteria list outside the block.")
        return None
    if len(headings) != 1:
        raise ValueError("Use one labelled acceptance criteria, deliverables or milestones section.")
    items: list[str] = []
    list_indent = None
    for line in lines[headings[0] + 1:]:
        if not line.strip():
            continue
        if _HEADING.match(line):
            break
        if line.lstrip().startswith(("```", "~~~")):
            raise ValueError("Code blocks cannot be used as Goal criteria.")
        match = _ITEM.match(line)
        if match:
            indent = len(line) - len(line.lstrip())
            if list_indent is None:
                list_indent = indent
            if indent != list_indent:
                raise ValueError("Use a flat criteria list without nested items.")
            items.append(match.group(1).strip())
        elif line[:1].isspace() and items and not line.lstrip().startswith("```"):
            items[-1] += " " + line.strip()
        else:
            raise ValueError("Use bullet or numbered items under the labelled criteria section.")
        if len(items) > 10 or len(items[-1]) > 500:
            raise ValueError("Use at most 10 criteria of at most 500 characters each.")
    if not items or any(not item or "\x00" in item or _LEARNING_SECRET_MARKERS.search(item) for item in items):
        raise ValueError("The labelled criteria must contain bounded, non-sensitive list items.")
    if len({_goal_criterion_key(item) for item in items}) != len(items):
        raise ValueError("The labelled criteria must be distinct.")
    return items
