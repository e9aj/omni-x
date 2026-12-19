from __future__ import annotations

import hashlib
import re
import time
from collections import OrderedDict


def compress_terminal_output(text: str, max_lines: int = 200, max_chars: int = 20_000) -> str:
    """Collapse exact repeated progress lines; bound the returned output.

    Arbitrary repeated source, diagnostics and failures carry meaning. The
    line/character caps can still omit later content, which is disclosed in
    the returned text rather than presented as a complete result.
    """
    if max_lines < 1 or max_chars < 1:
        raise ValueError("terminal output limits must be positive")
    lines = text.splitlines()
    kept: list[str] = []
    def append_run(line: str, count: int) -> None:
        normalised = line.strip().casefold()
        progress = not normalised or bool(re.match(r"^(?:progress|downloading|fetching)\b", normalised))
        failure = bool(re.search(r"\b(?:error|failed|failure|warning|exception|traceback|denied)\b", normalised))
        if count >= 4 and progress and not failure:
            kept.extend((line, f"[repeated progress line omitted: {count - 1} copies]"))
        else:
            kept.extend([line] * count)

    if lines:
        previous, count = lines[0], 1
        for line in lines[1:]:
            if line == previous:
                count += 1
            else:
                append_run(previous, count)
                previous, count = line, 1
        append_run(previous, count)
    result = "\n".join(kept)
    if len(kept) > max_lines:
        result = "\n".join(kept[:max_lines]) + f"\n[remaining {len(kept) - max_lines} lines omitted]"
    if len(result) > max_chars:
        # Reserve room for an exact omission count. A cap too small to carry
        # the disclosure fails rather than returning an apparently complete
        # prefix of terminal output.
        for prefix_length in range(max_chars, -1, -1):
            marker = f"[remaining {len(result) - prefix_length} characters omitted]"
            if prefix_length + len(marker) <= max_chars:
                return result[:prefix_length] + marker
        raise ValueError("terminal output character limit cannot disclose omissions")
    return result


def estimate_tokens(text: str) -> int:
    return max(0, (len(text) + 3) // 4)


def truncate_to_budget(text: str, token_budget: int) -> str:
    if token_budget < 1:
        raise ValueError("token budget must be positive")
    if estimate_tokens(text) <= token_budget:
        return text
    limit = token_budget * 4
    marker = "\n[context truncated]"
    # The marker consumes the same budget as source text. For tiny budgets,
    # retain source characters rather than returning a misleading partial marker.
    if limit <= len(marker):
        return text[:limit]
    return text[:limit - len(marker)] + marker


def select_relevant_context(query: str, documents: list[tuple[str, str]], token_budget: int = 2000) -> list[tuple[str, str]]:
    if token_budget < 1:
        raise ValueError("token budget must be positive")
    terms = {item.casefold() for item in re.findall(r"[\w-]{3,}", query)}
    ranked = sorted(documents, key=lambda item: (len(terms & set(re.findall(r"[\w-]{3,}", item[1].casefold()))), item[0]), reverse=True)
    result, used = [], 0
    for name, content in ranked:
        clipped = truncate_to_budget(content, max(1, token_budget - used))
        if not clipped.strip():
            continue
        result.append((name, clipped)); used += estimate_tokens(clipped)
        if used >= token_budget:
            break
    return result


class PromptCache:
    """Bounded exact-request cache; never caches credentials or tool actions."""
    def __init__(self, max_entries: int = 128, ttl_seconds: float = 300):
        self.max_entries, self.ttl_seconds, self._items = max_entries, ttl_seconds, OrderedDict()

    def _key(self, provider: str, model: str, messages: object, parameters: object) -> str:
        return hashlib.sha256(repr((provider, model, messages, parameters)).encode()).hexdigest()

    def get(self, provider: str, model: str, messages: object, parameters: object):
        key = self._key(provider, model, messages, parameters); item = self._items.get(key)
        if not item or time.monotonic() - item[0] > self.ttl_seconds:
            self._items.pop(key, None); return None
        self._items.move_to_end(key); return item[1]

    def put(self, provider: str, model: str, messages: object, parameters: object, value: object) -> None:
        key = self._key(provider, model, messages, parameters); self._items[key] = (time.monotonic(), value); self._items.move_to_end(key)
        while len(self._items) > self.max_entries: self._items.popitem(last=False)
