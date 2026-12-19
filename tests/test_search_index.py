import os
import threading

import pytest

from omnix.search_index import SearchTextCache
from omnix.tools import ToolRegistry


def test_cache_reuses_only_exact_bytes_and_is_bounded():
    cache = SearchTextCache(max_bytes=100, max_entries=2)
    first = cache.matches(b"Alpha\n", "alpha")
    assert cache.matches(b"Alpha\n", "alpha") is first
    assert cache.matches(b"Bravo\n", "bravo") == ((1, "Bravo"),)
    assert cache.matches(b"Alpha\n", "alpha") is not first  # evicted by byte bound
    assert cache.matches(b"123456789", "123") == ((1, "123456789"),)
    with pytest.raises(UnicodeDecodeError):
        cache.matches(b"\xff", "x")


def test_search_rechecks_file_bytes_and_permission_on_every_call(tmp_path):
    path = tmp_path / "example.txt"
    path.write_text("Alpha\n", encoding="utf-8")
    timestamp = path.stat().st_mtime_ns
    registry = ToolRegistry(tmp_path)
    assert registry.call("search_text", {"pattern": "alpha"}) == "example.txt:1:Alpha"
    path.write_text("Bravo\n", encoding="utf-8")
    os.utime(path, ns=(timestamp, timestamp))
    assert registry.call("search_text", {"pattern": "alpha"}) == "No matches."
    assert registry.call("search_text", {"pattern": "bravo"}) == "example.txt:1:Bravo"
    registry.policy_guard = lambda: False
    assert registry.call("search_text", {"pattern": "bravo"}).startswith("Tool error:")


def test_search_stops_when_cancelled(tmp_path):
    (tmp_path / "example.txt").write_text("hello", encoding="utf-8")
    cancelled = threading.Event()
    registry = ToolRegistry(tmp_path, cancel_event=cancelled)
    cancelled.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        registry.call("search_text", {"pattern": "hello"})
