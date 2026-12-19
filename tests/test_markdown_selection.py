import hashlib

import pytest

from omnix.brain import MarkdownVault
from omnix.conversation_migration import ConversationImportError
from omnix.document_intelligence import DocumentExtractor
from omnix.markdown_selection import inspect_markdown_selection, import_markdown_selection


def test_selected_pages_are_source_bound_and_create_only(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    path = workspace / "source.md"
    raw = ("first " * 1600 + "second " * 1200 + "last").encode()
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    extractor = DocumentExtractor(workspace)
    preview = inspect_markdown_selection(extractor, "source.md", digest, 2, 2)
    assert preview["characters"] == 8000
    assert "Selected source pages: 2–2" in preview["content"]
    assert preview["note_sha256"] == hashlib.sha256(preview["content"].encode()).hexdigest()
    vault = MarkdownVault(tmp_path / "Brain")
    with pytest.raises(ConversationImportError, match="exact reviewed"):
        import_markdown_selection(extractor, vault, "source.md", digest, 2, 2, "0" * 64, "selected.md")
    assert not (vault.root / "selected.md").exists()
    receipt = import_markdown_selection(extractor, vault, "source.md", digest, 2, 2,
                                        preview["note_sha256"], "selected.md")
    assert vault.read(receipt["path"]) == preview["content"]
    with pytest.raises(ValueError):
        import_markdown_selection(extractor, vault, "source.md", digest, 2, 2,
                                  preview["note_sha256"], "selected.md")
    path.write_text("changed", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        inspect_markdown_selection(extractor, "source.md", digest, 2, 2)


@pytest.mark.parametrize("first,last", [(0, 1), (2, 1), (1, 11), (True, 1), (4, 4)])
def test_selection_rejects_invalid_or_unavailable_pages(tmp_path, first, last):
    raw = b"x" * 16_001
    (tmp_path / "source.md").write_bytes(raw)
    with pytest.raises(ConversationImportError):
        inspect_markdown_selection(DocumentExtractor(tmp_path), "source.md", hashlib.sha256(raw).hexdigest(), first, last)
