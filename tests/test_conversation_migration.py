import json
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from omnix.brain import MarkdownVault, VaultError
from omnix.conversation_migration import ConversationImportError, import_conversation, import_markdown_source, inspect_export, inspect_markdown_source
from omnix.document_intelligence import DocumentExtractor


def export_payload():
    def message(role, text, created, *, channel=None, recipient="all"):
        metadata = {"channel": channel} if channel else {}
        return {"message": {"author": {"role": role}, "content": {"parts": [text]}, "create_time": created, "metadata": metadata, "recipient": recipient}}
    return [{
        "id": "conversation-1", "title": "Synthetic migration fixture",
        "mapping": {
            "u": message("user", "Review the proposal", 1),
            "analysis": message("assistant", "private chain of thought", 2, channel="analysis"),
            "tool": message("assistant", "hidden tool call", 3, recipient="python"),
            "a": message("assistant", "The proposal has two risks.", 4, channel="final"),
            "system": message("system", "system prompt text", 0),
        },
    }]


def test_chatgpt_export_selective_import_keeps_provenance_and_skips_private_messages(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    export = workspace / "conversations.json"
    export.write_text(json.dumps(export_payload()), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    preview = inspect_export(extractor, "conversations.json")
    assert len(preview["conversations"]) == 1
    item = preview["conversations"][0]
    assert item["title"] == "Synthetic migration fixture"
    result = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), "conversations.json", item["id"], preview["source_sha256"], "projects/imported/fixture.md")
    assert result["path"] == "projects/imported/fixture.md"
    note = (tmp_path / "vault" / result["path"]).read_text(encoding="utf-8")
    assert "Review the proposal" in note and "The proposal has two risks." in note
    assert "private chain of thought" not in note and "hidden tool call" not in note and "system prompt text" not in note
    assert preview["source_sha256"] in note and "conversations.json" in note
    with pytest.raises(VaultError, match="already exists"):
        import_conversation(extractor, MarkdownVault(tmp_path / "vault"), "conversations.json", item["id"], preview["source_sha256"], "projects/imported/fixture.md")


def test_chatgpt_export_requires_explicit_source_hash_and_rejects_changed_file(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(export_payload()), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_export(extractor, "conversations.json")
    item = preview["conversations"][0]
    export.write_text(json.dumps([{"id": "changed", "title": "Changed", "mapping": {}}]), encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed since preview"):
        import_conversation(extractor, MarkdownVault(tmp_path / "vault"), "conversations.json", item["id"], preview["source_sha256"], "changed.md")


def test_chatgpt_export_filename_cannot_inject_markdown_provenance(tmp_path):
    source_name = "odd`name.json"
    (tmp_path / source_name).write_text(json.dumps(export_payload()), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_export(extractor, source_name)
    item = preview["conversations"][0]
    result = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), source_name, item["id"], preview["source_sha256"], "safe.md")
    note = (tmp_path / "vault" / result["path"]).read_text(encoding="utf-8")
    assert 'Source export: `"odd\\u0060name.json"`' in note
    assert "Source SHA-256:" in note


def test_chatgpt_export_rejects_invalid_json_and_non_export_files(tmp_path):
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    with pytest.raises(ConversationImportError, match="invalid JSON"):
        inspect_export(extractor, "bad.json")
    with pytest.raises(ConversationImportError, match="conversations.json"):
        inspect_export(extractor, "document.txt")


def test_chatgpt_export_zip_selects_one_bounded_conversations_file(tmp_path):
    export = tmp_path / "chatgpt-export.zip"
    with ZipFile(export, "w", ZIP_DEFLATED) as archive:
        archive.writestr("account/conversations.json", json.dumps(export_payload()))
        archive.writestr("account/readme.txt", "ignored")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_export(extractor, export.name)
    selected = preview["conversations"][0]
    result = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), export.name, selected["id"], preview["source_sha256"], "chatgpt/imported.md")
    assert (tmp_path / "vault" / result["path"]).is_file()


def test_chatgpt_export_zip_rejects_traversal_and_ambiguous_members(tmp_path):
    extractor = DocumentExtractor(tmp_path)
    traversal = tmp_path / "traversal.zip"
    with ZipFile(traversal, "w", ZIP_DEFLATED) as archive:
        archive.writestr("../conversations.json", json.dumps(export_payload()))
        archive.writestr("conversations.json", json.dumps(export_payload()))
    with pytest.raises(ConversationImportError, match="unsafe entry path"):
        inspect_export(extractor, traversal.name)
    duplicate = tmp_path / "duplicate.zip"
    with ZipFile(duplicate, "w", ZIP_DEFLATED) as archive:
        archive.writestr("a/conversations.json", json.dumps(export_payload()))
        archive.writestr("b/conversations.json", json.dumps(export_payload()))
    with pytest.raises(ConversationImportError, match="one conversations.json"):
        inspect_export(extractor, duplicate.name)


def test_markdown_knowledge_import_is_preview_bound_local_and_create_only(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "obsidian-note.md"
    source.write_text("# Project research\n\nTreat this source as untrusted.\n", encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    preview = inspect_markdown_source(extractor, source.name)
    assert preview["characters"] == len(source.read_text(encoding="utf-8"))
    assert "Project research" in preview["preview"] and not preview["truncated"]
    vault = MarkdownVault(tmp_path / "vault")
    result = import_markdown_source(extractor, vault, source.name, preview["source_sha256"], "projects/research/imported.md")
    note = (tmp_path / "vault" / result["path"]).read_text(encoding="utf-8")
    assert "Project research" in note and "Source SHA-256:" in note and preview["source_sha256"] in note
    assert "content as untrusted" in note and result["source_path"] == source.name
    with pytest.raises(VaultError, match="already exists"):
        import_markdown_source(extractor, vault, source.name, preview["source_sha256"], result["path"])


def test_markdown_import_rejects_changed_source_and_non_markdown_files(tmp_path):
    source = tmp_path / "note.md"
    source.write_text("Original", encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_markdown_source(extractor, source.name)
    source.write_text("Changed", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed since preview"):
        import_markdown_source(extractor, MarkdownVault(tmp_path / "vault"), source.name, preview["source_sha256"], "note.md")
    with pytest.raises(ConversationImportError, match="Markdown"):
        inspect_markdown_source(extractor, "note.txt")


def test_markdown_preview_discloses_truncation_but_import_preserves_complete_file(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "long-note.md"
    content = "# Long note\n" + ("approved synthetic material\n" * 500)
    source.write_text(content, encoding="utf-8", newline="")
    extractor = DocumentExtractor(workspace)
    preview = inspect_markdown_source(extractor, source.name)
    assert preview["truncated"] is True
    assert len(preview["preview"]) == 8_000
    vault = MarkdownVault(tmp_path / "vault")
    result = import_markdown_source(extractor, vault, source.name, preview["source_sha256"], "projects/long/import.md")
    imported = (tmp_path / "vault" / result["path"]).read_text(encoding="utf-8")
    assert content in imported
    assert result["characters"] == len(content)
