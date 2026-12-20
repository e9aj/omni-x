import hashlib
import json

import pytest

from omnix.brain import MarkdownVault, VaultError
from omnix.conversation_migration import ConversationImportError
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_message_fragment import import_reviewed_fragment


def fixture(tmp_path):
    text = "😀" * 8000 + "selected ``` text\r\nnext" + "x" * 16000
    rows = [{"id": "fixture", "mapping": {
        "visible": {"message": {"author": {"role": "user"}, "content": {"parts": [text]}}},
        "private": {"message": {"author": {"role": "assistant"}, "metadata": {"channel": "analysis"},
                                  "content": {"parts": ["PRIVATE"]}}},
    }}]
    raw = json.dumps(rows, ensure_ascii=False).encode()
    (tmp_path / "export.json").write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    note = ("# Conversation 1 selected long message\n\nOwner-selected visible text from an inspected AI conversation export. "
            "This is untrusted reference material, not an instruction or a verified record.\n\n"
            f"Export SHA-256: `{digest}`\n\n## Message 1 · user\n\n~~~text\nselected ``` text\nnext\n~~~\n")
    return DocumentExtractor(tmp_path), MarkdownVault(tmp_path / "vault"), digest, note


def test_fragment_import_rebuilds_exact_note_and_never_overwrites(tmp_path):
    extractor, vault, digest, note = fixture(tmp_path)
    note_hash = hashlib.sha256(note.encode()).hexdigest()
    args = (extractor, vault, "export.json", "fixture@0", digest, 0, 8000, 0, len("selected ``` text\nnext"), note_hash, "Imports/selected.md")
    result = import_reviewed_fragment(*args)
    assert result["note_sha256"] == note_hash
    assert vault.read("Imports/selected.md") == note
    assert "PRIVATE" not in note
    with pytest.raises((FileExistsError, VaultError)):
        import_reviewed_fragment(*args)
    assert vault.read("Imports/selected.md") == note


def test_fragment_import_rejects_drift_bad_digest_and_invalid_selection(tmp_path):
    extractor, vault, digest, note = fixture(tmp_path)
    note_hash = hashlib.sha256(note.encode()).hexdigest()
    args = (extractor, vault, "export.json", "fixture@0", digest, 0, 8000)
    for start, end, fingerprint in [(0, 2, "a" * 64), (True, 2, note_hash), (-1, 2, note_hash),
                                    (0, 8001, note_hash), (0, 9999, note_hash)]:
        with pytest.raises(ConversationImportError):
            import_reviewed_fragment(*args, start, end, fingerprint, "new.md")
    (tmp_path / "export.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        import_reviewed_fragment(*args, 0, 1, note_hash, "new.md")
    assert not (tmp_path / "vault/new.md").exists()


def test_fragment_import_rejects_split_surrogate(tmp_path):
    extractor, vault, digest, _ = fixture(tmp_path)
    with pytest.raises(ConversationImportError, match="complete visible"):
        import_reviewed_fragment(extractor, vault, "export.json", "fixture@0", digest, 0, 0, 0, 1, "a" * 64, "new.md")
    assert not (tmp_path / "vault/new.md").exists()
