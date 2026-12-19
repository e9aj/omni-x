import hashlib
import json

import pytest

from omnix.conversation_migration import ConversationImportError
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_visible_search import search_visible_conversations


def row(text, *, channel="final", title="Synthetic title", role="assistant"):
    return {"id": "fixture", "title": title, "mapping": {
        "a": {"message": {"author": {"role": role}, "content": {"parts": [text]},
                          "metadata": {"channel": channel}}}
    }}


def test_search_only_bounded_visible_text_and_returns_no_snippets(tmp_path):
    rows = [row("Find the visible needle"), row("Private needle", channel="analysis"),
            row("Tool needle", role="tool"), row("Nothing here", title="needle"),
            row("x" * 20_000 + "needle")]
    source = tmp_path / "conversations.json"
    source.write_text(json.dumps(rows), encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    result = search_visible_conversations(DocumentExtractor(tmp_path), source.name, digest, "NEEDLE")
    assert result == {"source_sha256": digest, "total": 1, "offset": 0, "next_offset": None,
                      "matches": [{"id": "fixture@0", "message_count": 1,
                                   "import_truncated": False, "page_offset": 0}]}
    assert "needle" not in json.dumps(result).lower()


def test_search_paginates_and_rejects_changed_source_and_invalid_requests(tmp_path):
    source = tmp_path / "conversations.json"
    source.write_text(json.dumps([row("Visible match") for _ in range(201)]), encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    extractor = DocumentExtractor(tmp_path)
    first = search_visible_conversations(extractor, source.name, digest, "match")
    assert first["total"] == 201 and len(first["matches"]) == 50 and first["next_offset"] == 50
    last = search_visible_conversations(extractor, source.name, digest, "match", 200)
    assert last["matches"][0]["page_offset"] == 200 and last["next_offset"] is None
    for query, offset in [("ab", 0), ("bad\nquery", 0), ("match", True), ("match", 1)]:
        with pytest.raises(ConversationImportError):
            search_visible_conversations(extractor, source.name, digest, query, offset)
    source.write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed since preview"):
        search_visible_conversations(extractor, source.name, digest, "match")
