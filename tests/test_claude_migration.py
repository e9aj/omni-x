import hashlib
import json
from zipfile import ZipFile

import pytest

from omnix.brain import MarkdownVault
from omnix.claude_migration import claude_conversation
from omnix.conversation_migration import (
    ConversationImportError, import_conversation, inspect_conversation, inspect_export, search_export_titles,
)
from omnix.document_intelligence import DocumentExtractor


def conversation():
    return {"uuid": "conversation-1", "name": "Synthetic Claude review", "chat_messages": [
        {"uuid": "one", "parent_message_uuid": None, "sender": "human", "text": "Visible question"},
        {"uuid": "two", "parent_message_uuid": "one", "sender": "assistant", "text": "UNSAFE combined text",
         "content": [{"type": "thinking", "thinking": "PRIVATE THOUGHT"},
                     {"type": "tool_use", "input": {"secret": "PRIVATE TOOL"}},
                     {"type": "text", "is_hidden": True, "text": "PRIVATE BLOCK"},
                     {"type": "text", "text": "Visible answer"}]},
        {"uuid": "three", "parent_message_uuid": "two", "sender": "assistant", "is_hidden": True,
         "text": "PRIVATE HIDDEN"},
    ]}


def test_selective_claude_review_and_create_are_source_bound(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with ZipFile(workspace / "export.zip", "w") as archive:
        archive.writestr("conversations.json", json.dumps([conversation()]))
    extractor = DocumentExtractor(workspace)
    page = inspect_export(extractor, "export.zip")
    selected = page["conversations"][0]
    assert selected["title"] == "Synthetic Claude review"
    assert selected["message_count"] == 2
    search = search_export_titles(extractor, "export.zip", page["source_sha256"], "Claude")
    assert search["matches"][0]["id"] == selected["id"]
    review = inspect_conversation(extractor, "export.zip", selected["id"], page["source_sha256"])
    content = review["content"]
    assert "Claude export" in content and "Visible question" in content and "Visible answer" in content
    for private in ("PRIVATE THOUGHT", "PRIVATE TOOL", "PRIVATE HIDDEN", "PRIVATE BLOCK", "UNSAFE combined text"):
        assert private not in content
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(ConversationImportError, match="exact reviewed content"):
        import_conversation(extractor, vault, "export.zip", selected["id"], page["source_sha256"],
                            "imports/claude.md", "0" * 64)
    digest = hashlib.sha256(content.encode()).hexdigest()
    receipt = import_conversation(extractor, vault, "export.zip", selected["id"], page["source_sha256"],
                                  "imports/claude.md", digest)
    assert vault.read(receipt["path"]) == content
    (workspace / "export.zip").write_bytes(b"changed synthetic source")
    with pytest.raises(ConversationImportError, match="invalid"):
        inspect_conversation(extractor, "export.zip", selected["id"], page["source_sha256"])


@pytest.mark.parametrize("change", ["branch", "missing_parent", "cycle", "duplicate", "orphan"])
def test_ambiguous_or_incomplete_trees_are_rejected(change):
    item = conversation()
    messages = item["chat_messages"]
    if change == "branch":
        messages[2]["parent_message_uuid"] = "one"
    elif change == "missing_parent":
        del messages[1]["parent_message_uuid"]
    elif change == "cycle":
        messages[0]["parent_message_uuid"] = "three"
    elif change == "duplicate":
        messages[2]["uuid"] = "two"
    elif change == "orphan":
        messages[2]["parent_message_uuid"] = "unknown"
    assert claude_conversation(item) is None


def test_unknown_blocks_do_not_fall_back_to_combined_text():
    item = conversation()
    item["chat_messages"][1]["content"] = [{"type": "thinking", "text": "private"}]
    adapted = claude_conversation(item)
    assert adapted["mapping"]["1"]["message"] is None
