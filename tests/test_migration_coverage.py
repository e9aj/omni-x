import hashlib
import json
from zipfile import ZipFile

import pytest

from omnix.conversation_migration import ConversationImportError, inspect_export
from omnix.document_intelligence import DocumentExtractor, DocumentError
from omnix.migration_coverage import inspect_export_coverage


def conversation(text):
    return {"id": "synthetic", "title": "Private synthetic title", "mapping": {
        "message": {"message": {"author": {"role": "user"}, "content": {"parts": [text]}}}
    }}


def test_coverage_counts_supported_skipped_and_truncated_without_content(tmp_path):
    rows = [conversation("Private synthetic text"), {"chat_messages": [{"sender": "human"}]}]
    rows += [None] * 198
    rows += [conversation("x" * 20_001), {"mapping": {}, "current_node": "missing"}]
    archive = tmp_path / "export.zip"
    with ZipFile(archive, "w") as zipped:
        zipped.writestr("conversations.json", json.dumps(rows))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    extractor = DocumentExtractor(tmp_path)
    result = inspect_export_coverage(extractor, "export.zip", digest)
    assert result == {
        "source_sha256": digest, "rows": 202, "supported": 2, "skipped": 200, "truncated": 1,
        "pages": [{"offset": 0, "rows": 200, "supported": 1, "truncated": 0},
                  {"offset": 200, "rows": 2, "supported": 1, "truncated": 1}],
    }
    assert "Private synthetic" not in json.dumps(result)
    assert len(inspect_export(extractor, "export.zip", 200)["conversations"]) == 1


def test_coverage_rejects_changed_source_invalid_digest_and_outside_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "conversations.json"
    source.write_text(json.dumps([conversation("First")]), encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    extractor = DocumentExtractor(workspace)
    source.write_text(json.dumps([conversation("Changed")]), encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed since preview"):
        inspect_export_coverage(extractor, "conversations.json", digest)
    with pytest.raises(ConversationImportError, match="preview is invalid"):
        inspect_export_coverage(extractor, "conversations.json", "invalid")
    outside = tmp_path / "outside.json"
    outside.write_text("[]", encoding="utf-8")
    with pytest.raises((DocumentError, ValueError)):
        inspect_export_coverage(extractor, "../outside.json", hashlib.sha256(outside.read_bytes()).hexdigest())
