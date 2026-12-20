"""Read-only coverage of the exact inspected conversation export."""
from __future__ import annotations

import re

from .conversation_migration import (
    MAX_LISTED_CONVERSATIONS, ConversationImportError, _conversations, _load_export,
    _parse_conversation,
)

EXCLUSION_REASONS = ("invalid_row", "unsupported_structure", "ambiguous_branch", "no_visible_text", "media_only")


def inspect_export_coverage(extractor, path: str, expected_sha256: str) -> dict:
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ConversationImportError("export preview is invalid; inspect the file again")
    payload, digest = _load_export(extractor, path)
    if digest != expected_sha256:
        raise ConversationImportError("export changed since preview; inspect it again")
    rows = _conversations(payload)
    pages = []
    supported = truncated = 0
    for offset in range(0, len(rows), MAX_LISTED_CONVERSATIONS):
        page_supported = page_truncated = 0
        reasons = dict.fromkeys(EXCLUSION_REASONS, 0)
        skipped_rows = []
        truncated_rows = []
        page = rows[offset:offset + MAX_LISTED_CONVERSATIONS]
        for index, row in enumerate(page, offset):
            exclusions: list[str] = []
            parsed = _parse_conversation(row, index, exclusions=exclusions)
            if parsed:
                page_supported += 1
                page_truncated += int(parsed.import_truncated)
                if parsed.import_truncated:
                    truncated_rows.append(index)
            else:
                reason = exclusions[0]
                reasons[reason] += 1
                # Ordinals and fixed reason codes let the owner locate skipped
                # rows without exposing titles, message text or hidden branches.
                skipped_rows.append({"index": index, "reason": reason})
        supported += page_supported
        truncated += page_truncated
        pages.append({"offset": offset, "rows": len(page), "supported": page_supported,
                      "truncated": page_truncated, "exclusions": reasons, "skipped_rows": skipped_rows,
                      "truncated_rows": truncated_rows})
    return {"source_sha256": digest, "rows": len(rows), "supported": supported,
            "skipped": len(rows) - supported, "truncated": truncated, "pages": pages}
