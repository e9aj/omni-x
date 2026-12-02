"""Approved, read-only HTTPS document retrieval; not browser automation."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from .native_browser import MAX_DOCUMENT_BYTES, extract_html_text
from .pinned_http import PinnedHTTP, PinnedTransportError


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
