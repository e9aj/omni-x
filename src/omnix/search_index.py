"""Bounded in-memory exact search results for one tool runtime."""
from collections import OrderedDict
from hashlib import sha256
from threading import Lock


def search_lines(raw: bytes, needle: str) -> tuple[tuple[int, str], ...]:
    """Return the first 200 matching lines, with the display limit applied."""
    found = []
    for number, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        if needle in line.lower():
            found.append((number, line[:300]))
            if len(found) == 200:
                break
    return tuple(found)


class SearchTextCache:
    """Reuse a query only after checking the exact current file bytes.

    Callers re-read and authorise every file on every search. Nothing is
    persisted, and entries are discarded with the tool runtime.
    """

    def __init__(self, max_bytes: int = 8_000_000, max_entries: int = 512):
        if min(max_bytes, max_entries) < 1:
            raise ValueError("search cache limits must be positive")
        self.max_bytes, self.max_entries = max_bytes, max_entries
        self._items = OrderedDict()
        self._bytes = 0
        self._lock = Lock()

    def matches(self, raw: bytes, needle: str) -> tuple[tuple[int, str], ...]:
        if len(needle) > 256:
            return search_lines(raw, needle)
        key = (sha256(raw).digest(), needle)
        with self._lock:
            item = self._items.get(key)
            if item is not None and item[0] == raw:
                self._items.move_to_end(key)
                return item[1]
        result = search_lines(raw, needle)
        # Account conservatively for retained text and bound both bytes and
        # entry count. Entries larger than the budget are never retained.
        cost = len(raw) + len(needle) * 4 + sum(16 + len(line) * 4 for _, line in result)
        if cost > self.max_bytes:
            return result
        with self._lock:
            previous = self._items.pop(key, None)
            if previous is not None:
                self._bytes -= previous[2]
            self._items[key] = (raw, result, cost)
            self._bytes += cost
            while self._bytes > self.max_bytes or len(self._items) > self.max_entries:
                _, removed = self._items.popitem(last=False)
                self._bytes -= removed[2]
        return result
