"""Bounded, read-only checks of saved JSON results for owner review."""

import json
import math
import re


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

    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("non-finite JSON number")
        return number

    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid_constant, parse_float=finite_float)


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
    except (ValueError, RecursionError, OverflowError):
        raise ValueError("expected value must be a JSON scalar") from None
    if (not (expected is None or type(expected) in (str, bool, int, float))
            or isinstance(expected, str) and len(expected) > 500
            or type(expected) is float and not math.isfinite(expected)):
        raise ValueError("expected value must be a bounded JSON scalar")
    try:
        actual = _strict_json(result)
    except (ValueError, RecursionError, OverflowError):
        return "not_valid_json"
    for raw in segments:
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(actual, dict) and key in actual:
            actual = actual[key]
        elif isinstance(actual, list) and re.fullmatch(r"0|[1-9][0-9]{0,5}", key) and int(key) < len(actual):
            actual = actual[int(key)]
        else:
            return "path_missing"
    if type(expected) in (int, float) and type(actual) in (int, float):
        return "matched" if actual == expected else "different"
    return "matched" if type(actual) is type(expected) and actual == expected else "different"


def goal_json_check_criterion(pointer: str, expected_json: str) -> str:
    """Canonical content-only criterion eligible for automatic acceptance."""
    if not isinstance(pointer, str) or not isinstance(expected_json, str):
        raise ValueError("invalid goal JSON criterion")
    return f"JSON result value at {json.dumps(pointer, ensure_ascii=False)} equals {expected_json.strip()}."
