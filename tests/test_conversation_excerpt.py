import hashlib
import json

import pytest

from omnix.brain import MarkdownVault
from omnix.conversation_excerpt import import_conversation_excerpt, inspect_conversation_excerpt
from omnix.conversation_migration import ConversationImportError, inspect_export
from omnix.document_intelligence import DocumentExtractor


@pytest.fixture
def export(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "conversations.json"
    payload = [{"id": "fixture", "title": "Example", "mapping": {"u": {"message": {
        "author": {"role": "user"}, "content": {"parts": ["Visible 😀\r\n```quoted``` ~~~end~~~"]},
    }}}}]
    source.write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    page = inspect_export(extractor, source.name)
    return extractor, source, page["conversations"][0]["id"], page["source_sha256"], MarkdownVault(tmp_path / "vault")


def test_excerpt_create_is_bound_to_source_and_review(export):
    extractor, source, ident, digest, vault = export
    # The displayed source uses normalised newlines and UTF-16 offsets.
    from omnix.conversation_migration import inspect_conversation
    content = inspect_conversation(extractor, source.name, ident, digest)["content"].replace("\r\n", "\n").replace("\r", "\n")
    start = len(content[:content.index("Visible")].encode("utf-16-le")) // 2
    end = start + len("Visible 😀\n```quoted``` ~~~end~~~".encode("utf-16-le")) // 2
    preview = inspect_conversation_excerpt(extractor, source.name, ident, digest, start, end)
    assert "Visible 😀\n```quoted``` ~~~end~~~" in preview["content"]
    assert source.name not in preview["content"]
    assert preview["note_sha256"] == hashlib.sha256(preview["content"].encode()).hexdigest()
    with pytest.raises(ConversationImportError, match="exact reviewed"):
        import_conversation_excerpt(extractor, vault, source.name, ident, digest, start, end, "0" * 64, "excerpt.md")
    result = import_conversation_excerpt(extractor, vault, source.name, ident, digest, start, end, preview["note_sha256"], "excerpt.md")
    assert result["size"] == preview["note_bytes"]
    assert vault.read("excerpt.md") == preview["content"]
    with pytest.raises((ValueError, OSError)):
        import_conversation_excerpt(extractor, vault, source.name, ident, digest, start, end, preview["note_sha256"], "excerpt.md")
    source.write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        import_conversation_excerpt(extractor, vault, source.name, ident, digest, start, end, preview["note_sha256"], "other.md")


def test_excerpt_rejects_invalid_offsets_and_surrogate_splits(export):
    extractor, source, ident, digest, _ = export
    from omnix.conversation_migration import inspect_conversation
    content = inspect_conversation(extractor, source.name, ident, digest)["content"].replace("\r\n", "\n").replace("\r", "\n")
    emoji_start = len(content[:content.index("😀")].encode("utf-16-le")) // 2
    for start, end in [(True, 2), (-1, 3), (0, 8001), (0, 500_000), (emoji_start, emoji_start + 1), (emoji_start + 1, emoji_start + 2)]:
        with pytest.raises(ConversationImportError):
            inspect_conversation_excerpt(extractor, source.name, ident, digest, start, end)


def test_disjoint_passages_preserve_boundaries_and_require_exact_review(export):
    extractor, source, ident, digest, vault = export
    from omnix.conversation_migration import inspect_conversation
    content = inspect_conversation(extractor, source.name, ident, digest)["content"].replace("\r\n", "\n").replace("\r", "\n")
    def offset(text):
        return len(content[:content.index(text)].encode("utf-16-le")) // 2
    ranges = [{"start": offset("Visible"), "end": offset("Visible") + 7},
              {"start": offset("end~~~"), "end": offset("end~~~") + 3}]
    start, end = ranges[0]["start"], ranges[0]["end"]
    preview = inspect_conversation_excerpt(extractor, source.name, ident, digest, start, end, ranges)
    assert preview["title"] == "Conversation 1 excerpts"
    assert f"### Selection 1 · UTF-16 positions {start}–{end} (end exclusive)\n\n```text\nVisible\n```" in preview["content"]
    assert "### Selection 2" in preview["content"] and "quoted" not in preview["content"]
    result = import_conversation_excerpt(extractor, vault, source.name, ident, digest, start, end,
                                         preview["note_sha256"], "combined.md", ranges)
    assert vault.read(result["path"]) == preview["content"]
    changed = [ranges[0], {**ranges[1], "end": ranges[1]["end"] + 1}]
    with pytest.raises(ConversationImportError, match="exact reviewed"):
        import_conversation_excerpt(extractor, vault, source.name, ident, digest, start, end,
                                    preview["note_sha256"], "changed.md", changed)
    for invalid in ([ranges[0], ranges[0]], list(reversed(ranges)), [ranges[0], {"start": True, "end": 2}],
                    [ranges[0], {"start": 100, "end": 9000}]):
        with pytest.raises(ConversationImportError):
            inspect_conversation_excerpt(extractor, source.name, ident, digest, start, end, invalid)


def test_complete_visible_message_selections_use_existing_create_only_contract(tmp_path):
    from omnix.conversation_migration import inspect_conversation

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "fixture.json"
    def message(role, text, **metadata):
        return {"message": {"author": {"role": role}, "content": {"parts": [text]}, "metadata": metadata}}

    source.write_text(json.dumps([{"id": "fixture", "title": "Private title", "mapping": {
        "a": message("user", "First 😀\n## Assistant\n```literal```"),
        "b": message("assistant", "Private unselected"),
        "c": message("assistant", "Hidden analysis", channel="analysis"),
        "d": message("assistant", "Final answer"),
    }}]), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    page = inspect_export(extractor, source.name)
    ident, digest = page["conversations"][0]["id"], page["source_sha256"]
    content = inspect_conversation(extractor, source.name, ident, digest)["content"].replace("\r\n", "\n").replace("\r", "\n")
    def units(value):
        return len(value.encode("utf-16-le")) // 2

    first = content.index("## User\n")
    second = content.index("## Assistant\n\n```text\nFinal answer")
    first_end = content.index("\n\n## Assistant\n", first + 1)
    footer = content.index("\n\n---\nSource export:")
    ranges = [{"start": units(content[:first]), "end": units(content[:first_end])},
              {"start": units(content[:second]), "end": units(content[:footer])}]
    start, end = ranges[0].values()
    preview = inspect_conversation_excerpt(extractor, source.name, ident, digest, start, end, ranges)
    assert "## User" in preview["content"] and "Final answer" in preview["content"]
    assert all(text not in preview["content"] for text in ("Private unselected", "Hidden analysis", "Private title", source.name))
    vault = MarkdownVault(tmp_path / "vault")
    result = import_conversation_excerpt(extractor, vault, source.name, ident, digest, start, end,
                                        preview["note_sha256"], "selected.md", ranges)
    assert vault.read(result["path"]) == preview["content"]
    with pytest.raises((ValueError, OSError)):
        import_conversation_excerpt(extractor, vault, source.name, ident, digest, start, end,
                                    preview["note_sha256"], "selected.md", ranges)
