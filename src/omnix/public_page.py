"""Approved, read-only HTTPS document retrieval; not browser automation."""
from __future__ import annotations

import ipaddress
import hashlib
import threading
import time
import uuid
from collections import OrderedDict
from urllib.parse import urlsplit

from .native_browser import MAX_DOCUMENT_BYTES, extract_html_text
from .pinned_http import PinnedHTTP, PinnedTransportError


class PublicPageSources:
    """Short-lived references to user-approved public-page excerpts."""

    MAX_SOURCES = 10
    MAX_EXCERPT_CHARS = 6_000
    IDLE_SECONDS = 30 * 60

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.RLock()
        self._items: OrderedDict[str, dict[str, object]] = OrderedDict()

    def _expire(self) -> None:
        now = self._clock()
        for source_id, item in list(self._items.items()):
            if now - float(item["touched"]) >= self.IDLE_SECONDS:
                self._items.pop(source_id, None)

    def add(self, url: str, text: str) -> str:
        parsed = urlsplit(url) if isinstance(url, str) else None
        if (parsed is None or parsed.scheme != "https" or not parsed.hostname
                or len(url) > 2048 or not url.isascii()):
            raise ValueError("page source URL is invalid")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("page source is empty")
        excerpt = text.removeprefix("Untrusted page text:\n").strip()[:self.MAX_EXCERPT_CHARS]
        if not excerpt:
            raise ValueError("page source is empty")
        source_id = str(uuid.uuid4())
        with self._lock:
            self._expire()
            while len(self._items) >= self.MAX_SOURCES:
                self._items.popitem(last=False)
            self._items[source_id] = {
                "url": url,
                "excerpt": excerpt,
                "sha256": hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
                "touched": self._clock(),
            }
        return source_id

    def get(self, source_ids: list[str]) -> list[dict[str, str]]:
        if (not isinstance(source_ids, list) or len(source_ids) > 5
                or any(not isinstance(value, str) or len(value) != 36 for value in source_ids)
                or len(source_ids) != len(set(source_ids))):
            raise ValueError("Council source selection is invalid")
        with self._lock:
            self._expire()
            sources = []
            for index, source_id in enumerate(source_ids, start=1):
                item = self._items.get(source_id)
                if item is None:
                    raise ValueError("A selected page source expired or is no longer available")
                item["touched"] = self._clock()
                self._items.move_to_end(source_id)
                sources.append({
                    "reference": f"S{index}", "url": str(item["url"]),
                    "excerpt": str(item["excerpt"]), "sha256": str(item["sha256"]),
                })
            return sources

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


def fetch_public_html(url: str, approve, cancel_event=None) -> str:
    """Fetch one public HTTPS URL, with no cookies, redirects or resources."""
    if not isinstance(url, str) or not 1 <= len(url) <= 2048 or not url.isascii():
        raise ValueError("invalid page URL")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None or parts.query or parts.fragment:
            raise ValueError("page URL must be HTTPS without credentials, query or fragment")
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is not None and not literal.is_global:
            raise ValueError("page URL must not target a private or loopback address")
        # Constructor validates syntax and policy without resolving or sending.
        transport = PinnedHTTP(url, (host,), timeout=10)
    except (ValueError, PermissionError):
        raise ValueError("invalid or prohibited public page URL") from None
    approved = approve(f"Fetch public page {url} via HTTPS. The site will receive a request; page content is untrusted.")
    if not approved:
        if cancel_event is not None and cancel_event.is_set():
            raise PermissionError("public page request was cancelled before connecting")
        raise PermissionError("public page request requires explicit approval")
    if cancel_event is not None and cancel_event.is_set():
        raise PermissionError("public page request was cancelled before connecting")
    try:
        status, raw = transport.request("GET", headers={"Accept": "text/html", "Accept-Encoding": "identity"}, max_bytes=MAX_DOCUMENT_BYTES, cancel_event=cancel_event)
        if status != 200:
            raise ValueError("public page request failed")
        document = raw.decode("utf-8")
        text = extract_html_text(document)
        return "Untrusted page text:\n" + text
    except PinnedTransportError:
        if cancel_event is not None and cancel_event.is_set():
            raise PermissionError("public page request was cancelled") from None
        raise ValueError("public page request failed") from None
    except (PermissionError, ValueError, UnicodeError):
        raise ValueError("public page request failed") from None
