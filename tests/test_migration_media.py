import json

from omnix.conversation_migration import inspect_export, inspect_conversation
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_media import recognised_media_blocks


def test_recognised_media_is_counted_without_exposing_hidden_or_unknown_blocks():
    assert recognised_media_blocks([
        {"type": "image", "source": {"data": "PRIVATE"}},
        {"content_type": "audio_asset_pointer"},
        {"type": "image", "is_hidden": True},
        {"type": "document", "is_visually_hidden_from_conversation": True},
        {"type": " Image "},
        {"type": None, "content_type": " AUDIO_ASSET_POINTER "},
        {"type": "text", "content_type": "file_reference"},
        {"type": "thinking"}, {"type": []}, "text",
    ]) == 5
    assert recognised_media_blocks(None) == 0


def test_export_warning_counts_only_visible_active_branch_and_keeps_text_unchanged(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    def message(role, parts, **metadata):
        return {"author": {"role": role}, "content": {"parts": parts}, "metadata": metadata}
    rows = [{"id": "chat", "title": "Synthetic", "current_node": "answer", "mapping": {
        "root": {"parent": None, "message": message("user", ["Question", {"content_type": "image_asset_pointer", "asset_pointer": "PRIVATE"},
                                                       {"type": " IMAGE ", "asset_pointer": "SECRET2"}])},
        "hidden": {"parent": "root", "message": message("assistant", [{"type": "image"}], channel="analysis")},
        "middle": {"parent": "root", "message": {**message("assistant", [{"type": "image"}]), "is_hidden": True}},
        "answer": {"parent": "middle", "message": message("assistant", ["Answer", {"type": "file", "is_hidden": True}])},
    }}]
    (root / "export.json").write_text(json.dumps(rows), encoding="utf-8")
    extractor = DocumentExtractor(root)
    page = inspect_export(extractor, "export.json")
    selected = page["conversations"][0]
    assert selected["omitted_media_blocks"] == 2
    review = inspect_conversation(extractor, "export.json", selected["id"], page["source_sha256"])
    assert "Question" in review["content"] and "Answer" in review["content"]
    assert "[Media omitted: 2 recognised visible block(s) were not imported." in review["content"]
    assert "PRIVATE" not in str(page) + review["content"]
    assert "SECRET2" not in str(page) + review["content"]


def test_claude_media_only_messages_are_counted_but_hidden_blocks_are_excluded(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    rows = [{"uuid": "chat", "name": "Synthetic", "chat_messages": [
        {"uuid": "one", "parent_message_uuid": None, "sender": "human",
         "content": [{"type": "text", "text": "Question"}, {"type": "image", "data": "PRIVATE"}]},
        {"uuid": "two", "parent_message_uuid": "one", "sender": "assistant",
         "content": [{"type": "document"}, {"type": "image", "is_hidden": True}]},
        {"uuid": "three", "parent_message_uuid": "two", "sender": "assistant", "is_hidden": True,
         "content": [{"type": "image"}]},
    ]}]
    (root / "export.json").write_text(json.dumps(rows), encoding="utf-8")
    page = inspect_export(DocumentExtractor(root), "export.json")
    assert page["conversations"][0]["omitted_media_blocks"] == 2
    assert "PRIVATE" not in str(page)
