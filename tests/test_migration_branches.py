import json

import pytest

from omnix.brain import MarkdownVault, VaultError
from omnix.conversation_migration import ConversationImportError, inspect_export
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_branches import import_migration_branch, review_migration_branches


def node(parent, role, text, **metadata):
    return {"parent": parent, "message": {"author": {"role": role}, "content": {"parts": [text]},
                                          "metadata": metadata}}


def fixture(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    path = workspace / "conversations.json"
    row = {"id": "fixture", "title": "Example", "current_node": "active", "mapping": {
        "root": {"parent": None, "message": None},
        "question": node("root", "user", "Visible question"),
        "active": node("question", "assistant", "Active answer"),
        "alternate": node("question", "assistant", "Alternate answer"),
        "hidden": node("question", "assistant", "Secret internal", channel="analysis"),
    }}
    path.write_text(json.dumps([row]), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    page = inspect_export(extractor, path.name)
    request = {"action": "list", "path": path.name, "conversation_id": page["conversations"][0]["id"],
               "source_sha256": page["source_sha256"]}
    return extractor, path, row, request


def test_only_distinct_visible_branches_are_listed_and_previewed(tmp_path):
    extractor, path, _, request = fixture(tmp_path)
    original = path.read_bytes()
    result = review_migration_branches(extractor, request)
    assert len(result["branches"]) == 1
    branch = result["branches"][0]
    assert set(branch) == {"branch_id", "message_count", "import_truncated"}
    preview = review_migration_branches(extractor, {**request, "action": "preview", "branch_id": branch["branch_id"]})
    assert "Alternate answer" in preview["content"] and "Visible question" in preview["content"]
    assert "Active answer" not in preview["content"] and "Secret internal" not in preview["content"]
    assert "Source SHA-256" in preview["content"] and preview["content_sha256"]
    assert path.read_bytes() == original


def test_changed_source_invalid_selection_and_disconnected_cycles_fail_closed(tmp_path):
    extractor, path, row, request = fixture(tmp_path)
    branch = review_migration_branches(extractor, request)["branches"][0]["branch_id"]
    with pytest.raises(ConversationImportError):
        review_migration_branches(extractor, {**request, "action": "preview", "branch_id": "0" * 64})
    with pytest.raises(ConversationImportError):
        review_migration_branches(extractor, {**request, "extra": True})
    row["mapping"]["cycle-a"] = node("cycle-b", "assistant", "hidden cycle")
    row["mapping"]["cycle-b"] = node("cycle-a", "assistant", "hidden cycle")
    path.write_text(json.dumps([row]), encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        review_migration_branches(extractor, {**request, "action": "preview", "branch_id": branch})
    page = inspect_export(extractor, path.name)
    with pytest.raises(ConversationImportError, match="tree"):
        review_migration_branches(extractor, {**request, "source_sha256": page["source_sha256"]})


def test_large_branch_count_and_missing_active_pointer_are_rejected(tmp_path):
    extractor, path, row, request = fixture(tmp_path)
    for index in range(17):
        row["mapping"][f"leaf-{index}"] = node("question", "assistant", f"Answer {index}")
    path.write_text(json.dumps([row]), encoding="utf-8")
    page = inspect_export(extractor, path.name)
    with pytest.raises(ConversationImportError, match="limit"):
        review_migration_branches(extractor, {**request, "source_sha256": page["source_sha256"]})
    del row["current_node"]
    path.write_text(json.dumps([row]), encoding="utf-8")
    page = inspect_export(extractor, path.name)
    with pytest.raises(ConversationImportError, match="active"):
        review_migration_branches(extractor, {**request, "source_sha256": page["source_sha256"]})


def test_import_creates_only_exact_reviewed_branch_and_never_overwrites(tmp_path):
    extractor, path, _, request = fixture(tmp_path)
    branch = review_migration_branches(extractor, request)["branches"][0]["branch_id"]
    preview = review_migration_branches(extractor, {**request, "action": "preview", "branch_id": branch})
    body = {key: request[key] for key in ("path", "conversation_id", "source_sha256")}
    body.update(branch_id=branch, content_sha256=preview["content_sha256"], destination="recovered/branch.md")
    vault = MarkdownVault(tmp_path / "vault")
    result = import_migration_branch(extractor, vault, body)
    assert result["path"] == body["destination"]
    assert vault.read(body["destination"]) == preview["content"]
    assert result["size"] == len(preview["content"].encode("utf-8"))
    with pytest.raises(VaultError):
        import_migration_branch(extractor, vault, body)
    assert vault.read(body["destination"]) == preview["content"]


def test_import_rechecks_digest_and_source_before_opening_vault(tmp_path):
    extractor, path, _, request = fixture(tmp_path)
    branch = review_migration_branches(extractor, request)["branches"][0]["branch_id"]
    preview = review_migration_branches(extractor, {**request, "action": "preview", "branch_id": branch})
    body = {key: request[key] for key in ("path", "conversation_id", "source_sha256")}
    body.update(branch_id=branch, content_sha256=preview["content_sha256"], destination="branch.md")
    def unexpected():
        pytest.fail("Vault must remain unopened on invalid review")
    with pytest.raises(ConversationImportError):
        import_migration_branch(extractor, unexpected, {**body, "content_sha256": "0" * 64})
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError):
        import_migration_branch(extractor, unexpected, body)
