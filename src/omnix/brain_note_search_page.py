"""Bounded, read-only pages over the current Brain note listing."""
from __future__ import annotations

import hashlib
import json
import math

from .semantic_index import _note_search_terms, _rank_current_note
from .brain_note_listing import MAX_NOTES, extended_note_listing

MAX_LISTED = 1000
MAX_SCAN = 100
MAX_BYTES = 10_000_000
PAGE_RESULTS = 20


def search_brain_note_page(vault, query: str, offset: int = 0, snapshot: str | None = None, *, extended: bool = False) -> dict:
    """Search successive listing ranges without discarding matches beyond the first page.

    The snapshot binds the query and listing metadata. Note contents are read
    afresh for each page, so this is not an atomic snapshot of the vault.
    """
    terms = _note_search_terms(query)
    if type(extended) is not bool:
        raise ValueError("Invalid Brain search scope.")
    limit = MAX_NOTES if extended else MAX_LISTED
    if type(offset) is not int or not 0 <= offset <= limit or (offset and snapshot is None):
        raise ValueError("Invalid Brain search page.")
    if snapshot is not None and (not isinstance(snapshot, str) or len(snapshot) != 64
                                 or any(c not in "0123456789abcdef" for c in snapshot)):
        raise ValueError("Invalid Brain search snapshot.")
    if extended:
        listing, limited = extended_note_listing(vault.root)
    else:
        listing = vault.list_notes()[:MAX_LISTED]
        limited = len(listing) == MAX_LISTED
    metadata = []
    for item in listing:
        path, size, updated = item.get("path"), item.get("size"), item.get("updated")
        if (not isinstance(path, str) or not 1 <= len(path) <= 400
                or type(size) is not int or size < 0 or type(updated) not in (int, float)
                or not math.isfinite(updated)):
            raise ValueError("Brain note listing is invalid.")
        metadata.append((path, size, updated))
    fingerprint = hashlib.sha256(json.dumps([query, extended, limited, metadata], ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
    if snapshot is not None and snapshot != fingerprint:
        raise ValueError("Brain notes changed. Restart the search.")
    if offset > len(listing) or offset == len(listing) and offset != 0:
        raise ValueError("Brain search page is outside the listing.")
    position, used, skipped = offset, 0, 0
    results = []
    while position < len(listing) and position - offset < MAX_SCAN and len(results) < PAGE_RESULTS:
        path, size, _ = metadata[position]
        if position > offset and size > MAX_BYTES - used:
            break
        try:
            content = vault.read(path)
            content_bytes = len(content.encode("utf-8"))
            if content_bytes > 5_000_000:
                raise ValueError("Note exceeds the read limit.")
            if position > offset and content_bytes > MAX_BYTES - used:
                break
            used += content_bytes
            match = _rank_current_note(path, content, terms)
            if match:
                results.append(match)
        except (OSError, ValueError, UnicodeError):
            skipped += 1
        position += 1
    results.sort(key=lambda item: (-item["score"], item["path"].casefold(), item["path"]))
    return {"results": results, "offset": offset, "next_offset": position if position < len(listing) else None,
            "scanned": position - offset, "listed": len(listing), "skipped": skipped,
            "listing_limited": limited, "extended": extended, "snapshot": fingerprint, "writes_performed": False}


def brain_note_search_request(body: dict, vault) -> dict:
    if (not isinstance(body, dict) or not {"query", "offset"} <= set(body)
            or not set(body) <= {"query", "offset", "snapshot", "extended"}):
        raise ValueError("Invalid Brain search request.")
    return search_brain_note_page(vault, body["query"], body["offset"], body.get("snapshot"),
                                  extended=body.get("extended", False))
