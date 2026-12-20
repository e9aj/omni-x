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
