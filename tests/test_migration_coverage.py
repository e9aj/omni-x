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
        "pages": [{"offset": 0, "rows": 200, "supported": 1, "truncated": 0,
                   "exclusions": {"invalid_row": 198, "unsupported_structure": 1, "ambiguous_branch": 0, "no_visible_text": 0, "media_only": 0},
                   "truncated_rows": [], "skipped_rows": [{"index": 1, "reason": "unsupported_structure"}]
                                   + [{"index": i, "reason": "invalid_row"} for i in range(2, 200)]},
                  {"offset": 200, "rows": 2, "supported": 1, "truncated": 1,
                   "exclusions": {"invalid_row": 0, "unsupported_structure": 0, "ambiguous_branch": 1, "no_visible_text": 0, "media_only": 0},
                   "truncated_rows": [200], "skipped_rows": [{"index": 201, "reason": "ambiguous_branch"}]}],
    }
    assert "Private synthetic" not in json.dumps(result)
    assert len(inspect_export(extractor, "export.zip", 200)["conversations"]) == 1


def test_coverage_classifies_visible_text_and_ambiguous_branches_without_disclosing_content(tmp_path):
    hidden = {"mapping": {"a": {"message": {"author": {"role": "assistant"},
              "metadata": {"channel": "analysis"}, "content": {"parts": ["Private hidden text"]}}}}}
    cycle = {"current_node": "a", "mapping": {"a": {"parent": "a"}}}
    source = tmp_path / "conversations.json"
    source.write_text(json.dumps([hidden, cycle, {"mapping": None}, None, conversation("Visible")]), encoding="utf-8")
    result = inspect_export_coverage(DocumentExtractor(tmp_path), source.name, hashlib.sha256(source.read_bytes()).hexdigest())
    assert result["pages"][0]["exclusions"] == {"invalid_row": 1, "unsupported_structure": 1,
                                                "ambiguous_branch": 1, "no_visible_text": 1, "media_only": 0}
    assert result["pages"][0]["skipped_rows"] == [
        {"index": 0, "reason": "no_visible_text"}, {"index": 1, "reason": "ambiguous_branch"},
        {"index": 2, "reason": "unsupported_structure"}, {"index": 3, "reason": "invalid_row"}]
    assert result["supported"] == 1
    assert "Private" not in json.dumps(result)


def test_coverage_locates_media_only_row_without_importing_or_exposing_media(tmp_path):
    media = {"mapping": {"a": {"message": {"author": {"role": "user"},
        "metadata": {}, "recipient": "all", "content": {"parts": [
            {"type": "image", "asset_pointer": "private synthetic media marker"}]}}}}}
    source = tmp_path / "conversations.json"
    source.write_text(json.dumps([media, conversation("Visible text")]), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    coverage = inspect_export_coverage(extractor, source.name, digest)
    assert coverage["supported"] == 1 and coverage["skipped"] == 1
    assert coverage["pages"][0]["exclusions"]["media_only"] == 1
    assert coverage["pages"][0]["skipped_rows"] == [{"index": 0, "reason": "media_only"}]
    assert "private synthetic media marker" not in json.dumps(coverage)
    assert len(inspect_export(extractor, source.name)["conversations"]) == 1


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
