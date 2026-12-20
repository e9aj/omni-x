import hashlib
import json

import pytest

from omnix.conversation_migration import ConversationImportError
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_window_search import search_message_pages


def fixture(tmp_path, count=120):
    mapping = {}
    previous = None
    for index in range(count):
        key = str(index)
        mapping[key] = {"parent": previous, "message": {
            "author": {"role": "user"}, "content": {"parts": [f"Visible needle {index}"]}}}
        previous = key
    for key, fields in [
        ("private", {"metadata": {"channel": "analysis"}}),
        ("tool", {"recipient": "python"}),
    ]:
        mapping[key] = {"parent": previous, "message": {
            "author": {"role": "assistant"}, "content": {"parts": ["SECRET_SENTINEL"]}, **fields}}
        previous = key
    mapping["other"] = {"parent": "0", "message": {
        "author": {"role": "user"}, "content": {"parts": ["OFF_BRANCH_SENTINEL"]}}}
    source = tmp_path / "export.json"
    source.write_text(json.dumps([{"id": "fixture", "mapping": mapping, "current_node": previous}]), encoding="utf-8")
    return DocumentExtractor(tmp_path), source, hashlib.sha256(source.read_bytes()).hexdigest()


def test_search_finds_late_visible_pages_without_returning_text(tmp_path):
    extractor, source, digest = fixture(tmp_path)
    result = search_message_pages(extractor, source.name, "fixture@0", digest, "needle 115")
    assert result == {"source_sha256": digest, "conversation_id": "fixture@0", "offset": 0,
                      "total": 1, "pages": [112], "next_offset": None}
    for query in ("SECRET_SENTINEL", "OFF_BRANCH_SENTINEL"):
        assert search_message_pages(extractor, source.name, "fixture@0", digest, query)["pages"] == []
    assert "needle" not in json.dumps(result).lower()
    assert list(tmp_path.iterdir()) == [source]


def test_search_pages_are_bounded_and_source_bound(tmp_path):
    extractor, source, digest = fixture(tmp_path, 224)
    first = search_message_pages(extractor, source.name, "fixture@0", digest, "needle")
    assert first["total"] == 56 and first["pages"] == list(range(0, 200, 4)) and first["next_offset"] == 50
    second = search_message_pages(extractor, source.name, "fixture@0", digest, "needle", 50)
    assert second["pages"] == list(range(200, 224, 4)) and second["next_offset"] is None
    for query, offset in [("ab", 0), ("bad\nquery", 0), ("needle", True), ("needle", 1)]:
        with pytest.raises(ConversationImportError):
            search_message_pages(extractor, source.name, "fixture@0", digest, query, offset)
    with pytest.raises(ConversationImportError):
        search_message_pages(extractor, source.name, "other@0", digest, "needle")
    source.write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        search_message_pages(extractor, source.name, "fixture@0", digest, "needle")
