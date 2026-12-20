import hashlib
import json

import pytest

from omnix.conversation_migration import ConversationImportError, inspect_conversation, inspect_export
from omnix.brain import MarkdownVault, VaultError
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_message_window import import_reviewed_window, inspect_message_window, reviewed_window_note


def _message(role, text, **fields):
    return {"message": {"author": {"role": role}, "content": {"parts": [text]}, **fields}}


def _export(tmp_path, conversation):
    raw = json.dumps([conversation], ensure_ascii=False).encode()
    (tmp_path / "export.json").write_bytes(raw)
    return DocumentExtractor(tmp_path), hashlib.sha256(raw).hexdigest()


def test_late_visible_messages_are_available_without_private_branches_or_writes(tmp_path):
    mapping = {}
    previous = None
    for index in range(120):
        key = str(index)
        mapping[key] = {**_message("user" if index % 2 == 0 else "assistant", f"Visible {index}"), "parent": previous}
        previous = key
    mapping["private"] = {**_message("assistant", "PRIVATE_SENTINEL", metadata={"channel": "analysis"}), "parent": previous}
    mapping["tool"] = {**_message("assistant", "TOOL_SENTINEL", recipient="python"), "parent": "private"}
    mapping["system"] = {**_message("system", "SYSTEM_SENTINEL"), "parent": "tool"}
    mapping["other"] = {**_message("user", "OFF_BRANCH_SENTINEL"), "parent": "0"}
    extractor, digest = _export(tmp_path, {"id": "fixture", "mapping": mapping, "current_node": "system"})
    listed = inspect_export(extractor, "export.json")["conversations"][0]
    assert listed["import_truncated"]
    original = inspect_conversation(extractor, "export.json", listed["id"], digest)
    assert "Visible 115" not in original["content"]
    page = inspect_message_window(extractor, "export.json", listed["id"], digest, 112)
    assert page["total"] == 120 and page["next_offset"] == 116
    assert [m["text"] for m in page["messages"]] == [f"Visible {i}" for i in range(112, 116)]
    last = inspect_message_window(extractor, "export.json", listed["id"], digest, 116)
    assert last["next_offset"] is None
    assert "SENTINEL" not in json.dumps(last)
    assert set(last) == {"conversation_id", "source_sha256", "offset", "total", "next_offset", "messages"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["export.json"]


def test_changed_source_invalid_selection_and_invalid_pages_fail_closed(tmp_path):
    extractor, digest = _export(tmp_path, {"id": "fixture", "mapping": {"a": _message("user", "Visible")}})
    for offset in (-1, True, 1, 4, 100_004):
        with pytest.raises(ConversationImportError):
            inspect_message_window(extractor, "export.json", "fixture@0", digest, offset)
    for ident, sha in (("other@0", digest), ("fixture@2", digest), ("fixture@0", "0" * 64), ("fixture@0", "bad")):
        with pytest.raises(ConversationImportError):
            inspect_message_window(extractor, "export.json", ident, sha)
    (tmp_path / "export.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        inspect_message_window(extractor, "export.json", "fixture@0", digest)


def test_claude_visible_message_filter_and_per_message_limit(tmp_path):
    messages = [
        {"uuid": str(i), "parent_message_uuid": str(i - 1) if i else None,
         "sender": "human", "content": [{"type": "text", "text": str(i)}]}
        for i in range(5)
    ]
    messages[2]["is_hidden"] = True
    messages[4]["content"] = [{"type": "thinking", "text": "PRIVATE"},
                              {"type": "text", "text": "x" * 20_001}]
    extractor, digest = _export(tmp_path, {"uuid": "claude", "chat_messages": messages})
    page = inspect_message_window(extractor, "export.json", "claude@0", digest)
    assert page["total"] == 4 and page["next_offset"] is None
    assert page["messages"][-1] == {"role": "user", "text": "x" * 20_000, "truncated": True}
    assert "PRIVATE" not in json.dumps(page)


def test_exact_reviewed_window_creates_only_new_note(tmp_path):
    extractor, digest = _export(tmp_path, {"id": "fixture", "mapping": {
        "a": _message("user", "A😀B\r\n~~~\n```"),
        "b": _message("assistant", "Later reply"),
        "private": _message("assistant", "PRIVATE", metadata={"channel": "analysis"}),
    }})
    passages = [{"index": 0, "start": 0, "end": 4}, {"index": 1, "start": 0, "end": 5}]
    title, note = reviewed_window_note(extractor, "export.json", "fixture@0", digest, 0, passages)
    assert title == "Conversation 1 selected messages"
    assert "## Message 1 · user\n\n```text\nA😀B\n```" in note
    assert "## Message 2 · assistant\n\n```text\nLater\n```" in note
    assert "PRIVATE" not in note and "export.json" not in note
    fingerprint = hashlib.sha256(note.encode()).hexdigest()
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(ConversationImportError, match="exact reviewed"):
        import_reviewed_window(extractor, vault, "export.json", "fixture@0", digest, 0, passages, "0" * 64, "imports/test.md")
    assert not (tmp_path / "vault" / "imports" / "test.md").exists()
    result = import_reviewed_window(extractor, vault, "export.json", "fixture@0", digest, 0, passages, fingerprint, "imports/test.md")
    assert result["note_sha256"] == fingerprint and vault.read(result["path"]) == note
    with pytest.raises(VaultError, match="already exists"):
        import_reviewed_window(extractor, vault, "export.json", "fixture@0", digest, 0, passages, fingerprint, "imports/test.md")
    (tmp_path / "export.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        import_reviewed_window(extractor, vault, "export.json", "fixture@0", digest, 0, passages, fingerprint, "imports/new.md")
    assert not (tmp_path / "vault" / "imports" / "new.md").exists()


@pytest.mark.parametrize("passages", [
    [], [{"index": 0, "start": 1, "end": 2}], [{"index": 0, "start": 0, "end": 50_000}],
    [{"index": True, "start": 0, "end": 1}], [{"index": 1, "start": 0, "end": 1}],
    [{"index": 0, "start": 0, "end": 1}, {"index": 0, "start": 1, "end": 3}],
])
def test_invalid_window_selections_never_create(tmp_path, passages):
    extractor, digest = _export(tmp_path, {"id": "fixture", "mapping": {"a": _message("user", "A😀B")}})
    with pytest.raises(ConversationImportError):
        reviewed_window_note(extractor, "export.json", "fixture@0", digest, 0, passages)
