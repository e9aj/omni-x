"""Deterministic, bounded mapping of explicit workflow instructions to inert steps."""
import json
import re

_QUOTED = r'"(?:[^"\\]|\\.)*"'
_REPLACE = re.compile(rf"replace\s+({_QUOTED})\s+with\s+({_QUOTED})\s+in previous output\.?", re.IGNORECASE)
_OPERATIONS = {"trim": "trim", "uppercase": "uppercase", "lowercase": "lowercase"}


def _string(value: str) -> str:
    try:
        result = json.loads(value)
        result.encode("utf-8")
    except (ValueError, TypeError, AttributeError, UnicodeError):
        raise ValueError("local text commands require valid JSON quoted strings") from None
    if not isinstance(result, str) or len(result) > 10000:
        raise ValueError("local text values must be strings of at most 10000 characters")
    return result


def draft_workflow_description(description: str) -> dict:
    """Build an editable plan only. No workflow is saved or executed."""
    if not isinstance(description, str) or not description.strip() or len(description) > 10000:
        raise ValueError("workflow instructions must be between 1 and 10000 characters")
    lines = []
    for raw in description.splitlines():
        line = re.sub(r"^(?:[-*•]\s+|\d{1,2}[.)]\s+)", "", raw.strip()).strip()
        if line:
            if len(line) > 3000:
                raise ValueError("each workflow step must be 3000 characters or fewer")
            lines.append(line)
    if not 1 <= len(lines) <= 12:
        raise ValueError("workflow instructions must contain between 1 and 12 non-empty steps")
    nodes = []
    for index, line in enumerate(lines, start=1):
        previous = f"step-{index - 1}" if index > 1 else None
        dependencies = [previous] if previous else []
        action, payload = "agent", {"prompt": line}
        literal = re.fullmatch(rf"local text:\s*({_QUOTED})", line, re.IGNORECASE)
        operation = re.fullmatch(r"(trim|uppercase|lowercase) previous output\.?", line, re.IGNORECASE)
        replacement = _REPLACE.fullmatch(line)
        if literal:
            action, payload = "text", {"operation": "literal", "text": _string(literal[1])}
        elif operation or replacement:
            if not previous:
                raise ValueError("a local transform requires a preceding step")
            action = "text"
            if operation:
                payload = {"operation": _OPERATIONS[operation[1].lower()], "source_step": previous}
            else:
                find, replace = _string(replacement[1]), _string(replacement[2])
                if not find:
                    raise ValueError("local replacement search text cannot be empty")
                payload = {"operation": "replace", "source_step": previous, "find": find, "replace": replace}
        elif re.match(r"^(?:local text\b|(?:trim|uppercase|lowercase) previous\b|replace\b)", line, re.IGNORECASE):
            raise ValueError("invalid local text command; use the displayed syntax")
        nodes.append({"id": f"step-{index}", "action": action, "payload": payload, "depends_on": dependencies})
    return {"name": "Instruction workflow draft", "definition": {"nodes": nodes}}
