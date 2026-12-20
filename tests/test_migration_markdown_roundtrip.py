import json

from omnix.brain import MarkdownVault
from omnix.conversation_migration import (
    import_markdown_source, inspect_conversation, inspect_export, inspect_markdown_source,
)
from omnix.document_intelligence import DocumentExtractor


def test_reviewed_note_can_be_reimported_as_provenance_labelled_markdown(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    export = [{"id": "example", "title": "Synthetic", "mapping": {
        "one": {"message": {"author": {"role": "user"}, "content": {"parts": ["  Text α\r\nnext"]}}},
    }}]
    (workspace / "export.json").write_text(json.dumps(export), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    page = inspect_export(extractor, "export.json")
    review = inspect_conversation(extractor, "export.json", page["conversations"][0]["id"], page["source_sha256"])
    (workspace / "reviewed.md").write_bytes(review["content"].encode("utf-8"))
    preview = inspect_markdown_source(extractor, "reviewed.md")
    vault = MarkdownVault(tmp_path / "vault")
    result = import_markdown_source(extractor, vault, "reviewed.md", preview["source_sha256"], "imports/reviewed.md")
    saved = vault.read(result["path"])
    assert review["content"].replace("\r\n", "\n").replace("\r", "\n") in saved
    assert "Imported source from a user-selected Markdown file" in saved
    assert "Source SHA-256" in saved
