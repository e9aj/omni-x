"""Lightweight callback deadline compatibility for runtime and tools."""

import inspect


def call_with_optional_deadline(callback, *args, deadline=None):
    """Pass a deadline only to callbacks that explicitly accept it."""
    try:
        inspect.signature(callback).bind(*args, deadline=deadline)
    except (TypeError, ValueError):
        return callback(*args)
    return callback(*args, deadline=deadline)
