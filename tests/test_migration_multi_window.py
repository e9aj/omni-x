import hashlib
import json

import pytest

from omnix.brain import MarkdownVault, VaultError
from omnix.conversation_migration import ConversationImportError
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_multi_window import import_reviewed_multi_window, reviewed_multi_window_note


def fixture(tmp_path):
    mapping = {}
    for i in range(10):
        mapping[str(i)] = {"parent": str(i - 1) if i else None, "message": {
            "author": {"role": "user" if i % 2 == 0 else "assistant"},
            "content": {"parts": [f"Visible {i} 😀 ~~~"]}}}
    mapping["hidden"] = {"parent": "9", "message": {"author": {"role": "assistant"},
        "metadata": {"channel": "analysis"}, "content": {"parts": ["PRIVATE"]}}}
    raw = json.dumps([{"id": "fixture", "mapping": mapping, "current_node": "hidden"}], ensure_ascii=False).encode()
    (tmp_path / "export.json").write_bytes(raw)
    return DocumentExtractor(tmp_path), hashlib.sha256(raw).hexdigest()


def pages():
    return [{"offset": 0, "passages": [{"index": 0, "start": 0, "end": 9}]},
            {"offset": 8, "passages": [{"index": 1, "start": 0, "end": 9}]}]


def test_reviewed_combined_create_only_and_reject_drift(tmp_path):
    extractor, sha = fixture(tmp_path)
    title, note = reviewed_multi_window_note(extractor, "export.json", "fixture@0", sha, pages())
    assert title == "Conversation 1 selected messages"
    assert "## Message 1 · user\n\n```text\nVisible 0\n```" in note
    assert "## Message 10 · assistant\n\n```text\nVisible 9\n```" in note
    assert "PRIVATE" not in note and "export.json" not in note
    fingerprint = hashlib.sha256(note.encode()).hexdigest()
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(ConversationImportError, match="exact reviewed"):
        import_reviewed_multi_window(extractor, vault, "export.json", "fixture@0", sha, pages(), "0" * 64, "imports/a.md")
    assert not (tmp_path / "vault" / "imports" / "a.md").exists()
    result = import_reviewed_multi_window(extractor, vault, "export.json", "fixture@0", sha, pages(), fingerprint, "imports/a.md")
    assert result["note_sha256"] == fingerprint and result["size"] == len(note.encode())
    assert vault.read(result["path"]) == note
    with pytest.raises(VaultError, match="already exists"):
        import_reviewed_multi_window(extractor, vault, "export.json", "fixture@0", sha, pages(), fingerprint, "imports/a.md")
    (tmp_path / "export.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        import_reviewed_multi_window(extractor, vault, "export.json", "fixture@0", sha, pages(), fingerprint, "imports/b.md")
    assert not (tmp_path / "vault" / "imports" / "b.md").exists()


@pytest.mark.parametrize("selection", [
    [], [{"offset": 0, "passages": []}], list(reversed(pages())), [pages()[0], pages()[0]],
    [{"offset": True, "passages": []}, pages()[1]],
    [{"offset": 0, "passages": [{"index": 0, "start": 0, "end": 1, "text": "private"}]}, pages()[1]],
    [{"offset": 0, "passages": [{"index": 0, "start": 0, "end": 40001}]}, pages()[1]],
])
def test_invalid_selections_rejected(tmp_path, selection):
    extractor, sha = fixture(tmp_path)
    with pytest.raises(ConversationImportError):
        reviewed_multi_window_note(extractor, "export.json", "fixture@0", sha, selection)
