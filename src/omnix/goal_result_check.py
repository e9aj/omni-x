"""Bounded, read-only checks of saved JSON results for owner review."""

import json
import math
import re
from decimal import Decimal, DecimalException


def _strict_json(text: str):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def invalid_constant(_value):
        raise ValueError("non-finite JSON number")

    def finite_decimal(value):
        # Retain the existing finite-number boundary without rounding the
        # value before comparing owner-specified acceptance criteria.
        if not math.isfinite(float(value)):
            raise ValueError("non-finite JSON number")
        return Decimal(value)

    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid_constant,
                      parse_float=finite_decimal)


def check_goal_json_result(result: str, pointer: str, expected_json: str) -> str:
    """Return a fixed status without disclosing the observed value."""
    if (not isinstance(result, str) or len(result) > 100_000
            or not isinstance(pointer, str) or len(pointer) > 300
            or (pointer and not pointer.startswith("/")) or re.search(r"~(?![01])", pointer)
            or not isinstance(expected_json, str) or not expected_json.strip() or len(expected_json) > 1000):
        raise ValueError("JSON result check parameters are invalid")
    segments = pointer.split("/")[1:] if pointer else []
    if len(segments) > 12:
        raise ValueError("JSON pointer exceeds the depth limit")
    try:
        expected = _strict_json(expected_json)
    except (ValueError, RecursionError, OverflowError, DecimalException):
        raise ValueError("expected value must be a JSON scalar") from None
    if (not (expected is None or type(expected) in (str, bool, int, Decimal))
            or isinstance(expected, str) and len(expected) > 500):
        raise ValueError("expected value must be a bounded JSON scalar")
    try:
        actual = _strict_json(result)
    except (ValueError, RecursionError, OverflowError, DecimalException):
        return "not_valid_json"
    for raw in segments:
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(actual, dict) and key in actual:
            actual = actual[key]
        elif isinstance(actual, list) and re.fullmatch(r"0|[1-9][0-9]{0,5}", key) and int(key) < len(actual):
            actual = actual[int(key)]
        else:
            return "path_missing"
    if type(expected) in (int, Decimal) and type(actual) in (int, Decimal):
        return "matched" if actual == expected else "different"
    return "matched" if type(actual) is type(expected) and actual == expected else "different"


def goal_json_check_criterion(pointer: str, expected_json: str) -> str:
    """Canonical content-only criterion eligible for automatic acceptance."""
    if not isinstance(pointer, str) or not isinstance(expected_json, str):
        raise ValueError("invalid goal JSON criterion")
    return f"JSON result value at {json.dumps(pointer, ensure_ascii=False)} equals {expected_json.strip()}."


def _document_expected(expected_json: str):
    if not isinstance(expected_json, str) or not expected_json.strip() or len(expected_json) > 1000:
        raise ValueError("expected JSON structure is invalid")
    try:
        value = _strict_json(expected_json)
    except (ValueError, RecursionError, OverflowError, DecimalException):
        raise ValueError("expected JSON structure is invalid") from None
    if not isinstance(value, (dict, list)):
        raise ValueError("expected JSON must be an object or array")
    remaining = 100

    def bounded(item, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 6:
            return False
        if isinstance(item, dict):
            sensitive = re.compile(r"(?i)(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|credential|authorization)")
            return all(len(key) <= 100 and not sensitive.search(key) and bounded(child, depth + 1)
                       for key, child in item.items())
        if isinstance(item, list):
            return all(bounded(child, depth + 1) for child in item)
        return not isinstance(item, str) or len(item) <= 500

    if not bounded(value, 0):
        raise ValueError("expected JSON structure exceeds the review limit")
    return value


def goal_json_document_criterion(pointer: str, expected_json: str) -> str:
    if not isinstance(pointer, str) or not isinstance(expected_json, str):
        raise ValueError("invalid goal JSON structure criterion")
    return f"JSON result structure at {json.dumps(pointer, ensure_ascii=False)} exactly equals {expected_json.strip()}."


def check_goal_json_document(result: str, pointer: str, expected_json: str) -> str:
    """Check a complete bounded object or array with strict JSON type semantics."""
    expected = _document_expected(expected_json)
    # Reuse pointer validation and strict document parsing without accepting a
    # structured value through the existing scalar-check interface.
    if (not isinstance(result, str) or len(result) > 100_000 or not isinstance(pointer, str)
            or len(pointer) > 300 or (pointer and not pointer.startswith("/"))
            or re.search(r"~(?![01])", pointer) or len(pointer.split("/")[1:]) > 12):
        raise ValueError("JSON result structure check parameters are invalid")
    try:
        actual = _strict_json(result)
    except (ValueError, RecursionError, OverflowError, DecimalException):
        return "not_valid_json"
    for raw in pointer.split("/")[1:] if pointer else []:
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(actual, dict) and key in actual:
            actual = actual[key]
        elif isinstance(actual, list) and re.fullmatch(r"0|[1-9][0-9]{0,5}", key) and int(key) < len(actual):
            actual = actual[int(key)]
        else:
            return "path_missing"

    def equal(left, right):
        if type(left) in (int, Decimal) and type(right) in (int, Decimal):
            return left == right
        if type(left) is not type(right):
            return False
        if isinstance(left, dict):
            return left.keys() == right.keys() and all(equal(left[key], right[key]) for key in left)
        if isinstance(left, list):
            return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
        return left == right

    return "matched" if equal(actual, expected) else "different"


def _numeric_range(expected_json: str) -> tuple[Decimal | int, Decimal | int]:
    """Validate an explicitly reviewed inclusive numeric interval."""
    if not isinstance(expected_json, str) or not expected_json.strip() or len(expected_json) > 1000:
        raise ValueError("expected numeric range is invalid")
    try:
        value = _strict_json(expected_json)
    except (ValueError, RecursionError, OverflowError, DecimalException):
        raise ValueError("expected numeric range is invalid") from None
    if (not isinstance(value, dict) or set(value) != {"min", "max"}
            or any(type(value[k]) not in (int, Decimal) or not -10**15 <= value[k] <= 10**15 for k in ("min", "max"))
            or value["min"] > value["max"]):
        raise ValueError("expected numeric range requires finite ordered min and max")
    return value["min"], value["max"]


def goal_json_range_criterion(pointer: str, expected_json: str) -> str:
    _numeric_range(expected_json)
    if not isinstance(pointer, str):
        raise ValueError("invalid goal JSON pointer")
    return f"JSON result number at {json.dumps(pointer, ensure_ascii=False)} is within the inclusive range {expected_json.strip()}."


def check_goal_json_range(result: str, pointer: str, expected_json: str) -> str:
    """Check a bounded numeric value without returning the observed value."""
    lower, upper = _numeric_range(expected_json)
    # Validate pointer and result limits through the scalar check first.
    status = check_goal_json_result(result, pointer, "0")
    if status in {"not_valid_json", "path_missing"}:
        return status
    try:
        actual = _strict_json(result)
    except (ValueError, RecursionError, OverflowError, DecimalException):
        return "not_valid_json"
    for raw in pointer.split("/")[1:] if pointer else []:
        key = raw.replace("~1", "/").replace("~0", "~")
        actual = actual[key] if isinstance(actual, dict) else actual[int(key)]
    return "matched" if type(actual) in (int, Decimal) and lower <= actual <= upper else "different"


def _literal_text(pointer: str, expected_json: str) -> str:
    if pointer != "" or not isinstance(expected_json, str) or len(expected_json) > 1000:
        raise ValueError("literal text check is invalid")
    try:
        value = _strict_json(expected_json)
    except (ValueError, RecursionError, OverflowError, DecimalException):
        raise ValueError("literal text check is invalid") from None
    if (not isinstance(value, str) or not 8 <= len(value) <= 200 or value != value.strip()
            or any(ord(c) < 32 or 0x7f <= ord(c) <= 0x9f or 0xd800 <= ord(c) <= 0xdfff for c in value)):
        raise ValueError("literal text must contain 8 to 200 printable characters")
    return value


def goal_literal_text_criterion(pointer: str, expected_json: str) -> str:
    value = _literal_text(pointer, expected_json)
    return f"Text result contains the literal {json.dumps(value, ensure_ascii=False)}."


def check_goal_literal_text(result: str, pointer: str, expected_json: str) -> str:
    """Case-sensitive literal presence only, with no pattern or code execution."""
    value = _literal_text(pointer, expected_json)
    if not isinstance(result, str) or len(result) > 100_000:
        raise ValueError("saved result exceeds the text check limit")
    return "matched" if value in result else "different"


def configured_goal_json_check(result: str, config: dict) -> str:
    if set(config) == {"criterion_id", "pointer", "expected_json"}:
        return check_goal_json_result(result, config["pointer"], config["expected_json"])
    if set(config) == {"criterion_id", "pointer", "expected_json", "kind"} and config["kind"] == "structured_exact_v1":
        return check_goal_json_document(result, config["pointer"], config["expected_json"])
    if set(config) == {"criterion_id", "pointer", "expected_json", "kind"} and config["kind"] == "numeric_range_v1":
        return check_goal_json_range(result, config["pointer"], config["expected_json"])
    if set(config) == {"criterion_id", "pointer", "expected_json", "kind"} and config["kind"] == "literal_text_v1":
        return check_goal_literal_text(result, config["pointer"], config["expected_json"])
    raise ValueError("unknown goal JSON check")


def configured_goal_json_criterion(config: dict) -> str:
    if not isinstance(config, dict) or set(config) not in (
            {"criterion_id", "pointer", "expected_json"}, {"criterion_id", "pointer", "expected_json", "kind"}):
        raise ValueError("unknown goal JSON check")
    if "kind" in config and config["kind"] not in {"structured_exact_v1", "numeric_range_v1", "literal_text_v1"}:
        raise ValueError("unknown goal JSON check")
    if config.get("kind") == "literal_text_v1":
        return goal_literal_text_criterion(config["pointer"], config["expected_json"])
    if config.get("kind") == "numeric_range_v1":
        return goal_json_range_criterion(config["pointer"], config["expected_json"])
    if config.get("kind") == "structured_exact_v1":
        return goal_json_document_criterion(config["pointer"], config["expected_json"])
    return goal_json_check_criterion(config["pointer"], config["expected_json"])
