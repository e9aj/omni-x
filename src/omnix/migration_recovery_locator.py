"""Locate an exact previously reviewed note in a reselected local export."""
from __future__ import annotations

import hashlib
import re

from .conversation_migration import (
    ConversationImportError, _conversation_source_note, _conversations, _load_export, _parse_conversation,
)


def locate_reviewed_conversation(extractor, path: str, source_sha256: str, content_sha256: str) -> dict:
    """Return only a unique importable ID. Never return source text or write a note."""
    if any(not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value)
           for value in (source_sha256, content_sha256)):
        raise ConversationImportError("recovery fingerprints are invalid")
    payload, digest = _load_export(extractor, path)
    if digest != source_sha256:
        raise ConversationImportError("export changed since preview; inspect the original export again")
    footer = _conversation_source_note(path, digest)
    match = None
    ambiguous = False
    for index, row in enumerate(_conversations(payload)):
        parsed = _parse_conversation(row, index)
        if parsed is None:
            continue
        actual = hashlib.sha256((parsed.content + footer).encode("utf-8")).hexdigest()
        if actual == content_sha256:
            if match is not None:
                ambiguous = True
            else:
                match = parsed.id
    status = "ambiguous" if ambiguous else "matched" if match is not None else "not_found"
    return {"source_sha256": digest, "content_sha256": content_sha256, "status": status,
            "conversation_id": match if status == "matched" else None}
