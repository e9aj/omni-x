import hashlib
import json

import pytest

from omnix.brain import MarkdownVault, VaultError
from omnix.conversation_migration import ConversationImportError
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_complete_parts import import_complete_part, inspect_complete_part


def export(tmp_path, messages):
    mapping = {}
    previous = None
    for index, (role, text, fields) in enumerate(messages):
        key = str(index)
        mapping[key] = {"parent": previous, "message": {
            "author": {"role": role}, "content": {"parts": [text]}, **fields,
        }}
        previous = key
    raw = json.dumps([{"id": "fixture", "mapping": mapping, "current_node": previous}],
                     ensure_ascii=False).encode()
    (tmp_path / "export.json").write_bytes(raw)
    return DocumentExtractor(tmp_path), hashlib.sha256(raw).hexdigest()


def test_all_visible_text_in_order_without_truncation_and_create_only(tmp_path):
    long_text = "😀" * 20_001 + "\n  tail  "
    extractor, digest = export(tmp_path, [
        ("user", long_text, {}), ("assistant", "PRIVATE", {"metadata": {"channel": "analysis"}}),
        ("assistant", "TOOL", {"recipient": "python"}), ("assistant", "Final answer", {}),
    ])
    first = inspect_complete_part(extractor, "export.json", "fixture@0", digest, 0)
    second = inspect_complete_part(extractor, "export.json", "fixture@0", digest, 1)
    assert first["total_parts"] == second["total_parts"] == 2
    assert "😀" * 16_000 in first["content"]
    assert "😀" * 4_001 + "\n  tail  " in second["content"]
    assert "Message 1 · user (continued)" in second["content"]
    assert "Message 2 · assistant" in second["content"] and "Final answer" in second["content"]
    assert "PRIVATE" not in str(first) + str(second) and "TOOL" not in str(first) + str(second)
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(ConversationImportError, match="exact reviewed"):
        import_complete_part(extractor, vault, "export.json", "fixture@0", digest, 1, "0" * 64, "part.md")
    result = import_complete_part(extractor, vault, "export.json", "fixture@0", digest, 1,
                                  second["note_sha256"], "part.md")
    assert vault.read(result["path"]) == second["content"]
    with pytest.raises(VaultError):
        import_complete_part(extractor, vault, "export.json", "fixture@0", digest, 1,
                             second["note_sha256"], "part.md")
    (tmp_path / "export.json").write_text("[]")
    with pytest.raises(ConversationImportError, match="changed"):
        import_complete_part(extractor, vault, "export.json", "fixture@0", digest, 1,
                             second["note_sha256"], "other.md")
    assert not (tmp_path / "vault" / "other.md").exists()


def test_limits_and_invalid_positions_fail_without_writing(tmp_path):
    extractor, digest = export(tmp_path, [("user", "x" * 500_001, {})])
    for part in (-1, True, 40, 0):
        with pytest.raises(ConversationImportError):
            inspect_complete_part(extractor, "export.json", "fixture@0", digest, part)
    extractor, digest = export(tmp_path, [("user", "x", {})])
    with pytest.raises(ConversationImportError):
        inspect_complete_part(extractor, "export.json", "fixture@0", digest, 1)


def test_each_saved_complete_part_discloses_omitted_media(tmp_path):
    export(tmp_path, [("user", "Visible question", {})])
    source = tmp_path / "export.json"
    rows = json.loads(source.read_text(encoding="utf-8"))
    rows[0]["mapping"]["0"]["message"]["content"]["parts"].append(
        {"type": "image", "asset_pointer": "PRIVATE synthetic pointer"})
    raw = json.dumps(rows).encode("utf-8")
    source.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    extractor = DocumentExtractor(tmp_path)
    reviewed = inspect_complete_part(extractor, "export.json", "fixture@0", digest, 0)
    assert "[Media omitted: 1 recognised visible block(s) were not imported." in reviewed["content"]
    assert "PRIVATE synthetic pointer" not in reviewed["content"]
    saved = import_complete_part(extractor, MarkdownVault(tmp_path / "vault"), "export.json", "fixture@0",
                                 digest, 0, reviewed["note_sha256"], "part-with-media.md")
    assert (tmp_path / "vault" / saved["path"]).read_text(encoding="utf-8") == reviewed["content"]
