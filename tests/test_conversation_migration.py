import hashlib
import hashlib
import json
import threading
import urllib.error
import urllib.request
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from omnix.brain import MarkdownVault, VaultError
from omnix.conversation_migration import ConversationImportError, import_conversation as _import_conversation, import_conversation_batch as _import_conversation_batch, import_markdown_source, inspect_conversation, inspect_export, inspect_markdown_source, search_export_titles
from omnix.document_intelligence import DocumentExtractor


def _review_digest(extractor, path, conversation_id, source_sha256):
    reviewed = inspect_conversation(extractor, path, conversation_id, source_sha256)
    return hashlib.sha256(reviewed["content"].encode("utf-8")).hexdigest()


def test_review_and_import_preserve_visible_message_indentation(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    payload = export_payload()
    source_text = "    def example():\n        return 1  \n"
    payload[0]["mapping"]["a"]["message"]["content"]["parts"] = [source_text]
    (workspace / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    page = inspect_export(extractor, "conversations.json")
    ident = page["conversations"][0]["id"]
    review = inspect_conversation(extractor, "conversations.json", ident, page["source_sha256"])
    assert source_text in review["content"]
    vault = MarkdownVault(tmp_path / "vault")
    _import_conversation(extractor, vault, "conversations.json", ident, page["source_sha256"],
                         "indentation.md", hashlib.sha256(review["content"].encode()).hexdigest())
    assert source_text in vault.read("indentation.md")


def import_conversation(extractor, vault, path, conversation_id, source_sha256, destination):
    return _import_conversation(extractor, vault, path, conversation_id, source_sha256, destination,
                                _review_digest(extractor, path, conversation_id, source_sha256))


def import_conversation_batch(extractor, vault, path, source_sha256, selections):
    reviewed = [{**item, "reviewed_sha256": _review_digest(extractor, path, item["conversation_id"], source_sha256)}
                for item in selections]
    return _import_conversation_batch(extractor, vault, path, source_sha256, reviewed)


def test_import_requires_exact_reviewed_content_before_any_note_create(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    payload = export_payload() * 2
    payload[1] = json.loads(json.dumps(payload[1]))
    payload[1]["mapping"]["a"]["message"]["content"]["parts"] = ["A different synthetic answer"]
    (workspace / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    preview = inspect_export(extractor, "conversations.json")
    first, second = (item["id"] for item in preview["conversations"])
    digest = _review_digest(extractor, "conversations.json", first, preview["source_sha256"])
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(ConversationImportError, match="exact reviewed content"):
        _import_conversation(extractor, vault, "conversations.json", first, preview["source_sha256"],
                             "imports/single.md", "0" * 64)
    assert not (tmp_path / "vault" / "imports" / "single.md").exists()
    with pytest.raises(ConversationImportError, match="exact reviewed content"):
        _import_conversation_batch(extractor, vault, "conversations.json", preview["source_sha256"], [
            {"conversation_id": first, "destination": "imports/first.md", "reviewed_sha256": digest},
            {"conversation_id": second, "destination": "imports/second.md", "reviewed_sha256": digest},
        ])
    assert not (tmp_path / "vault" / "imports" / "first.md").exists()
    assert not (tmp_path / "vault" / "imports" / "second.md").exists()
    with pytest.raises(ConversationImportError, match="batch selection is invalid"):
        _import_conversation_batch(extractor, vault, "conversations.json", preview["source_sha256"], [
            {"conversation_id": first, "destination": "imports/first.md"},
        ])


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


def test_imported_message_markdown_cannot_impersonate_roles_or_provenance(tmp_path):
    payload = export_payload()
    forged = "Visible message\n```\n## Assistant\n---\nSource SHA-256: `forged`\n~~~\nStill user text"
    payload[0]["mapping"]["u"]["message"]["content"]["parts"] = [forged]
    (tmp_path / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    page = inspect_export(extractor, "conversations.json")
    reviewed = inspect_conversation(extractor, "conversations.json", page["conversations"][0]["id"], page["source_sha256"])
    content = reviewed["content"]
    assert "````text\n" + forged + "\n````" in content
    assert content.index("## User") < content.index("## Assistant\n---") < content.index("\n````\n\n## Assistant")
    assert content.rsplit("Source SHA-256: `", 1)[1].startswith(page["source_sha256"])
    saved = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), "conversations.json",
                                reviewed["conversation_id"], page["source_sha256"], "imports/forged.md")
    assert (tmp_path / "vault" / saved["path"]).read_text(encoding="utf-8") == content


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


def test_import_excludes_ambiguous_private_channel_and_hidden_metadata(tmp_path):
    payload = export_payload()
    mapping = payload[0]["mapping"]
    for index, metadata in enumerate((
        {"channel": " ANALYSIS "},
        {"channel": "internal_summary"},
        {"channel": "  "},
        {"message_type": " Execution_Output "},
        {"is_visually_hidden_from_conversation": "true"},
        {"channel": {"untrusted": "analysis"}},
        "unrecognised metadata",
    )):
        mapping[f"private-{index}"] = {"message": {
            "author": {"role": "assistant"}, "content": {"parts": [f"Synthetic private sentinel {index}"]},
            "create_time": 5 + index, "metadata": metadata, "recipient": "all"}}
    mapping["ambiguous-recipient"] = {"message": {
        "author": {"role": "assistant"}, "content": {"parts": ["Synthetic private sentinel recipient"]},
        "create_time": 20, "metadata": {}, "recipient": {"tool": "python"}}}
    (tmp_path / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_export(extractor, "conversations.json")
    assert preview["conversations"][0]["message_count"] == 2
    reviewed = inspect_conversation(extractor, "conversations.json", preview["conversations"][0]["id"], preview["source_sha256"])
    assert "Synthetic private sentinel" not in reviewed["content"]
    saved = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), "conversations.json",
                                preview["conversations"][0]["id"], preview["source_sha256"], "private-filter.md")
    assert "Synthetic private sentinel" not in (tmp_path / "vault" / saved["path"]).read_text(encoding="utf-8")


def test_hidden_message_and_content_flags_never_enter_review_or_note(tmp_path):
    payload = export_payload()
    mapping = payload[0]["mapping"]
    for index, field in enumerate(("is_hidden", "is_visually_hidden_from_conversation")):
        mapping[f"message-hidden-{index}"] = {"message": {
            "author": {"role": "assistant"}, "content": {"parts": [f"Private message sentinel {index}"]},
            "create_time": 30 + index, "metadata": {}, "recipient": "all", field: True}}
        mapping[f"content-hidden-{index}"] = {"message": {
            "author": {"role": "assistant"},
            "content": {"parts": [f"Private content sentinel {index}"], field: "true"},
            "create_time": 40 + index, "metadata": {}, "recipient": "all"}}
    source = tmp_path / "conversations.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_export(extractor, source.name)
    selected = preview["conversations"][0]
    assert selected["message_count"] == 2
    assert "Private" not in selected["preview"]
    reviewed = inspect_conversation(extractor, source.name, selected["id"], preview["source_sha256"])
    assert "Private message sentinel" not in reviewed["content"]
    assert "Private content sentinel" not in reviewed["content"]
    saved = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), source.name,
                                selected["id"], preview["source_sha256"], "visible-only.md")
    note = (tmp_path / "vault" / saved["path"]).read_text(encoding="utf-8")
    assert "Private message sentinel" not in note and "Private content sentinel" not in note


def test_chatgpt_preview_limit_and_actual_import_limit_are_disclosed_separately(tmp_path):
    payload = export_payload()
    payload[0]["mapping"]["a"]["message"]["content"]["parts"] = ["Visible " + "x" * 500]
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    selected = inspect_export(extractor, export.name)["conversations"][0]
    assert selected["preview_truncated"] is True
    assert selected["import_truncated"] is False
    assert len(selected["preview"]) == 400

    for index in range(101):
        payload[0]["mapping"][f"visible-{index}"] = {"message": {
            "author": {"role": "user"}, "content": {"parts": [f"Visible message {index}"]},
            "create_time": index + 10, "metadata": {}}}
    export.write_text(json.dumps(payload), encoding="utf-8")
    preview = inspect_export(extractor, export.name)
    selected = preview["conversations"][0]
    assert selected["message_count"] == 100
    assert selected["preview_truncated"] is True
    assert selected["import_truncated"] is True
    saved = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), export.name,
                                selected["id"], preview["source_sha256"], "limited.md")
    note = (tmp_path / "vault" / saved["path"]).read_text(encoding="utf-8")
    assert "[Import truncated to the local safety limit.]" in note
    assert "private chain of thought" not in note and "hidden tool call" not in note


def test_single_visible_message_cap_is_disclosed_in_preview_and_saved_note(tmp_path):
    payload = export_payload()
    payload[0]["mapping"]["u"]["message"]["content"]["parts"] = ["A" * 12_000, "B" * 12_000]
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_export(extractor, export.name)
    selected = preview["conversations"][0]
    assert selected["import_truncated"] is True
    review = inspect_conversation(extractor, export.name, selected["id"], preview["source_sha256"])
    assert review["import_truncated"] is True
    assert "[Import truncated to the local safety limit.]" in review["content"]
    saved = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), export.name,
                                selected["id"], preview["source_sha256"], "capped.md")
    note = (tmp_path / "vault" / saved["path"]).read_text(encoding="utf-8")
    assert "[Import truncated to the local safety limit.]" in note
    assert "B" * 8_001 not in note


def test_later_export_pages_support_reviewed_single_and_batch_import(tmp_path):
    payload = [json.loads(json.dumps(export_payload()[0])) for _ in range(202)]
    for index, item in enumerate(payload):
        item["id"] = f"conversation-{index}"
    (tmp_path / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    first = inspect_export(extractor, "conversations.json")
    assert first["offset"] == 0 and first["total_conversations"] == 202
    assert first["next_offset"] == 200 and len(first["conversations"]) == 200
    later = inspect_export(extractor, "conversations.json", 200)
    assert later["source_sha256"] == first["source_sha256"]
    assert later["offset"] == 200 and later["next_offset"] is None
    assert [item["id"] for item in later["conversations"]] == ["conversation-200@200", "conversation-201@201"]
    vault = MarkdownVault(tmp_path / "vault")
    saved = import_conversation(extractor, vault, "conversations.json", later["conversations"][0]["id"], later["source_sha256"], "imports/later.md")
    assert saved["path"] == "imports/later.md"
    batch = import_conversation_batch(extractor, vault, "conversations.json", later["source_sha256"],
                                      [{"conversation_id": later["conversations"][1]["id"], "destination": "imports/last.md"}])
    assert batch["complete"] and batch["imported"][0]["path"] == "imports/last.md"
    for invalid in (-200, 1, 10_200, True):
        with pytest.raises(ConversationImportError, match="page is invalid"):
            inspect_export(extractor, "conversations.json", invalid)


def test_reviewed_batch_can_select_from_different_pages_with_exact_source_hash(tmp_path):
    payload = [json.loads(json.dumps(export_payload()[0])) for _ in range(201)]
    for index, conversation in enumerate(payload):
        conversation["id"] = f"conversation-{index}"
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    first = inspect_export(extractor, export.name, 0)
    later = inspect_export(extractor, export.name, 200)
    assert first["source_sha256"] == later["source_sha256"]
    selected = [first["conversations"][0], later["conversations"][0]]
    vault = MarkdownVault(tmp_path / "vault")
    result = import_conversation_batch(extractor, vault, export.name, first["source_sha256"], [
        {"conversation_id": item["id"], "destination": f"imports/conversation-{index + 1:03d}.md"}
        for index, item in zip((0, 200), selected)
    ])
    assert result["complete"] is True
    assert [entry["conversation_id"] for entry in result["imported"]] == [item["id"] for item in selected]
    for entry in result["imported"]:
        note = (tmp_path / "vault" / entry["path"]).read_text(encoding="utf-8")
        assert "Review the proposal" in note
        assert "private chain of thought" not in note
        assert "hidden tool call" not in note
    with pytest.raises(ConversationImportError, match="already exists"):
        import_conversation_batch(extractor, vault, export.name, first["source_sha256"], [
            {"conversation_id": selected[0]["id"], "destination": result["imported"][0]["path"]},
        ])


def test_title_search_finds_later_page_without_returning_message_text_and_rejects_changed_source(tmp_path):
    payload = [json.loads(json.dumps(export_payload()[0])) for _ in range(201)]
    for index, conversation in enumerate(payload):
        conversation["id"] = f"conversation-{index}"
        conversation["title"] = "Project decision" if index == 200 else "Other discussion"
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    digest = inspect_export(extractor, export.name)["source_sha256"]
    found = search_export_titles(extractor, export.name, digest, "project")
    assert found == {"source_sha256": digest, "matches": [{
        "id": "conversation-200@200", "title": "Project decision", "message_count": 2,
        "import_truncated": False, "page_offset": 200,
    }], "title_matches": 1, "offset": 0, "limit": 50,
        "next_offset": None, "truncated": False}
    assert "private chain of thought" not in json.dumps(found)
    assert "Review the proposal" not in json.dumps(found)
    page = inspect_export(extractor, export.name, found["matches"][0]["page_offset"])
    assert page["source_sha256"] == digest and page["conversations"][0]["id"] == found["matches"][0]["id"]
    full = inspect_conversation(extractor, export.name, found["matches"][0]["id"], digest)
    saved = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), export.name,
                                full["conversation_id"], digest, "imports/found.md")
    assert (tmp_path / "vault" / saved["path"]).read_text(encoding="utf-8") == full["content"]
    assert "private chain of thought" not in full["content"]
    assert search_export_titles(extractor, export.name, digest, "other")["limit"] == 50
    second_page = search_export_titles(extractor, export.name, digest, "other", 50)
    assert second_page["offset"] == 50 and second_page["next_offset"] == 100
    assert second_page["title_matches"] == 200 and len(second_page["matches"]) == 50
    assert second_page["matches"][0]["id"] == "conversation-50@50"
    last_page = search_export_titles(extractor, export.name, digest, "other", 150)
    assert last_page["next_offset"] is None and last_page["matches"][-1]["id"] == "conversation-199@199"
    assert "Review the proposal" not in json.dumps(second_page)
    for invalid in ("", "x", "a" * 81, "x\nsecret"):
        with pytest.raises(ConversationImportError, match="title search"):
            search_export_titles(extractor, export.name, digest, invalid)
    for invalid_offset in (-50, 1, 10_050, True):
        with pytest.raises(ConversationImportError, match="page is invalid"):
            search_export_titles(extractor, export.name, digest, "other", invalid_offset)
    payload[200]["title"] = "Changed project decision"
    export.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ConversationImportError, match="export changed"):
        search_export_titles(extractor, export.name, digest, "project")


def test_title_search_pages_only_parse_bounded_matching_titles(monkeypatch, tmp_path):
    import omnix.conversation_migration as migration

    payload = [json.loads(json.dumps(export_payload()[0])) for _ in range(121)]
    for index, conversation in enumerate(payload):
        conversation["id"] = f"conversation-{index}"
        conversation["title"] = "Needle title"
    payload[75]["mapping"] = {}
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    digest = inspect_export(extractor, export.name)["source_sha256"]
    original = migration._parse_conversation
    parsed_positions = []

    def counted(item, index):
        parsed_positions.append(index)
        return original(item, index)

    monkeypatch.setattr(migration, "_parse_conversation", counted)
    page = search_export_titles(extractor, export.name, digest, "needle", 50)
    assert parsed_positions == list(range(50, 100))
    assert page["title_matches"] == 121 and len(page["matches"]) == 49
    assert page["next_offset"] == 100 and page["truncated"] is True
    assert all("mapping" not in match and "preview" not in match for match in page["matches"])
    parsed_positions.clear()
    last = search_export_titles(extractor, export.name, digest, "needle", 100)
    assert parsed_positions == list(range(100, 121))
    assert len(last["matches"]) == 21 and last["next_offset"] is None


def test_desktop_export_preview_page_is_authenticated_and_bounded(monkeypatch, tmp_path):
    from omnix.desktop_server import DesktopServer, Handler

    monkeypatch.setenv("OMNIX_IPC_TOKEN", "unit-test-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    payload = [json.loads(json.dumps(export_payload()[0])) for _ in range(201)]
    (workspace / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1/brain/import/conversations?path=conversations.json&offset="
    headers = {"Authorization": "Bearer unit-test-token", "Origin": "tauri://localhost"}
    try:
        with urllib.request.urlopen(urllib.request.Request(base + "200", headers=headers), timeout=2) as response:
            page = json.loads(response.read())
        assert page["offset"] == 200 and page["total_conversations"] == 201
        assert page["conversations"][0]["id"].endswith("@200")
        search_url = f"http://127.0.0.1:{server.server_port}/v1/brain/import/conversations/search"
        search_body = json.dumps({"path": "conversations.json", "source_sha256": page["source_sha256"], "query": "Synthetic", "offset": 0}).encode()
        with urllib.request.urlopen(urllib.request.Request(search_url, data=search_body, headers={**headers, "Content-Type": "application/json"}), timeout=2) as response:
            searched = json.loads(response.read())
        assert searched["source_sha256"] == page["source_sha256"]
        assert len(searched["matches"]) == 50 and searched["title_matches"] == 201
        assert searched["next_offset"] == 50
        later_search_body = json.dumps({"path": "conversations.json", "source_sha256": page["source_sha256"], "query": "Synthetic", "offset": 200}).encode()
        with urllib.request.urlopen(urllib.request.Request(search_url, data=later_search_body, headers={**headers, "Content-Type": "application/json"}), timeout=2) as response:
            later_search = json.loads(response.read())
        assert later_search["matches"][0]["id"].endswith("@200") and later_search["next_offset"] is None
        full_url = (f"http://127.0.0.1:{server.server_port}/v1/brain/import/conversations/full"
                    f"?path=conversations.json&conversation_id={page['conversations'][0]['id']}"
                    f"&source_sha256={page['source_sha256']}")
        with urllib.request.urlopen(urllib.request.Request(full_url, headers=headers), timeout=2) as response:
            full = json.loads(response.read())
        assert full["conversation_id"] == page["conversations"][0]["id"]
        assert full["source_sha256"] == page["source_sha256"]
        assert full["message_count"] == page["conversations"][0]["message_count"]
        assert "Review the proposal" in full["content"]
        assert "private chain of thought" not in full["content"]
        create_url = f"http://127.0.0.1:{server.server_port}/v1/brain/import/conversations"
        create = {"path": "conversations.json", "conversation_id": full["conversation_id"],
                  "source_sha256": page["source_sha256"], "destination": "imports/reviewed.md"}
        def post_create(body):
            return urllib.request.urlopen(urllib.request.Request(create_url, data=json.dumps(body).encode(),
                headers={**headers, "Content-Type": "application/json"}), timeout=3)
        with pytest.raises(urllib.error.HTTPError) as missing_review:
            post_create(create)
        assert missing_review.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as wrong_review:
            post_create({**create, "reviewed_sha256": "0" * 64})
        assert wrong_review.value.code == 400
        assert not (tmp_path / "vault" / "imports" / "reviewed.md").exists()
        with post_create({**create, "reviewed_sha256": hashlib.sha256(full["content"].encode()).hexdigest()}) as response:
            created = json.loads(response.read())
        assert created["path"] == create["destination"]
        assert (tmp_path / "vault" / created["path"]).read_text(encoding="utf-8") == full["content"]
        assert set(searched["matches"][0]) == {"id", "title", "message_count", "import_truncated", "page_offset"}
        with pytest.raises(urllib.error.HTTPError) as extra_field:
            urllib.request.urlopen(urllib.request.Request(search_url,
                data=json.dumps({"path": "conversations.json", "source_sha256": page["source_sha256"], "query": "Synthetic", "offset": 0, "preview": "not allowed"}).encode(),
                headers={**headers, "Content-Type": "application/json"}), timeout=2)
        assert extra_field.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as unauthorised_search:
            urllib.request.urlopen(urllib.request.Request(search_url, data=search_body, headers={"Content-Type": "application/json"}), timeout=2)
        assert unauthorised_search.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            urllib.request.urlopen(urllib.request.Request(base + "201", headers=headers), timeout=2)
        assert invalid.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as unauthorised:
            urllib.request.urlopen(base + "200", timeout=2)
        assert unauthorised.value.code == 401
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_chatgpt_import_uses_only_active_branch_in_parent_order(tmp_path):
    payload = export_payload()
    conversation = payload[0]
    mapping = conversation["mapping"]
    mapping["u"]["parent"] = None
    mapping["a"]["parent"] = "u"
    mapping["old"] = {"parent": "u", "message": {
        "author": {"role": "assistant"}, "content": {"parts": ["Abandoned regenerated answer"]},
        "create_time": 99, "metadata": {"channel": "final"}, "recipient": "all"}}
    mapping["hidden"] = {"parent": "a", "message": {
        "author": {"role": "assistant"}, "content": {"parts": ["Visually hidden internal text"]},
        "create_time": 50, "metadata": {"is_visually_hidden_from_conversation": True}, "recipient": "all"}}
    mapping["followup"] = {"parent": "hidden", "message": {
        "author": {"role": "user"}, "content": {"parts": ["Active follow-up"]},
        "create_time": 0, "metadata": {}, "recipient": "all"}}
    conversation["current_node"] = "followup"
    (tmp_path / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_export(extractor, "conversations.json")
    selected = preview["conversations"][0]
    assert selected["message_count"] == 3
    assert "Abandoned" not in selected["preview"]
    result = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), "conversations.json",
                                 selected["id"], preview["source_sha256"], "active.md")
    note = (tmp_path / "vault" / result["path"]).read_text(encoding="utf-8")
    assert "Abandoned regenerated answer" not in note
    assert "Visually hidden internal text" not in note
    assert note.index("Review the proposal") < note.index("The proposal has two risks.") < note.index("Active follow-up")


@pytest.mark.parametrize("broken", ["missing", "cycle", "no_pointer"])
def test_chatgpt_import_omits_broken_active_chains(tmp_path, broken):
    payload = export_payload()
    conversation = payload[0]
    if broken == "no_pointer":
        conversation["mapping"]["a"]["parent"] = "u"
    else:
        conversation["current_node"] = "a"
        conversation["mapping"]["a"]["parent"] = "unknown" if broken == "missing" else "a"
    (tmp_path / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    assert inspect_export(DocumentExtractor(tmp_path), "conversations.json")["conversations"] == []


def test_reviewed_batch_imports_only_selected_conversations_and_preserves_private_exclusion(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    payload = export_payload()
    for index in range(2, 4):
        item = json.loads(json.dumps(payload[0]))
        item["id"] = f"conversation-{index}"
        item["title"] = f"Synthetic conversation {index}"
        payload.append(item)
    (workspace / "conversations.json").write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    preview = inspect_export(extractor, "conversations.json")
    selected = [preview["conversations"][0], preview["conversations"][2]]
    result = import_conversation_batch(extractor, MarkdownVault(tmp_path / "vault"), "conversations.json",
                                       preview["source_sha256"], [
                                           {"conversation_id": selected[0]["id"], "destination": "imports/conversation-001.md"},
                                           {"conversation_id": selected[1]["id"], "destination": "imports/conversation-003.md"},
                                       ])
    assert result["complete"] and result["selected_count"] == 2 and result["failed"] is None
    assert [item["conversation_id"] for item in result["imported"]] == [item["id"] for item in selected]
    assert not (tmp_path / "vault" / "imports" / "conversation-002.md").exists()
    for item in result["imported"]:
        text = (tmp_path / "vault" / item["path"]).read_text(encoding="utf-8")
        assert "Review the proposal" in text and "The proposal has two risks." in text
        assert "private chain of thought" not in text and "hidden tool call" not in text
        assert preview["source_sha256"] in text


def test_batch_preflight_rejects_changed_export_collision_and_alias_without_writing(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "conversations.json"
    source.write_text(json.dumps(export_payload() * 2), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    preview = inspect_export(extractor, source.name)
    chosen = [{"conversation_id": preview["conversations"][0]["id"], "destination": "imports/a.md"},
              {"conversation_id": preview["conversations"][1]["id"], "destination": "imports/b.md"}]
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(ConversationImportError, match="unique"):
        import_conversation_batch(extractor, vault, source.name, preview["source_sha256"],
                                  [chosen[0], {**chosen[1], "destination": "imports//a.md"}])
    assert not (tmp_path / "vault" / "imports" / "a.md").exists()
    vault.create("imports/b.md", "Owner note")
    with pytest.raises(ConversationImportError, match="already exists"):
        import_conversation_batch(extractor, vault, source.name, preview["source_sha256"], chosen)
    assert not (tmp_path / "vault" / "imports" / "a.md").exists()
    assert (tmp_path / "vault" / "imports" / "b.md").read_text(encoding="utf-8") == "Owner note"
    source.write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed since preview"):
        import_conversation_batch(extractor, vault, source.name, preview["source_sha256"], chosen)


def test_batch_reports_exact_created_notes_when_later_create_fails(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "conversations.json").write_text(json.dumps(export_payload() * 2), encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    preview = inspect_export(extractor, "conversations.json")

    class FailingVault(MarkdownVault):
        calls = 0

        def create(self, relative, content):
            self.calls += 1
            if self.calls == 2:
                raise OSError("synthetic local write failure")
            return super().create(relative, content)

    result = import_conversation_batch(extractor, FailingVault(tmp_path / "vault"), "conversations.json",
                                       preview["source_sha256"], [
                                           {"conversation_id": preview["conversations"][0]["id"], "destination": "imports/first.md"},
                                           {"conversation_id": preview["conversations"][1]["id"], "destination": "imports/second.md"},
                                       ])
    assert result["complete"] is False and result["selected_count"] == 2
    assert [item["path"] for item in result["imported"]] == ["imports/first.md"]
    assert result["failed"] == {"conversation_id": preview["conversations"][1]["id"],
                                "destination": "imports/second.md", "reason": "create_failed"}
    assert (tmp_path / "vault" / "imports" / "first.md").is_file()
    assert not (tmp_path / "vault" / "imports" / "second.md").exists()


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


def test_chatgpt_export_zip_previews_numbered_shards_in_order_and_imports_one(tmp_path):
    export = tmp_path / "chatgpt-sharded.zip"
    first = export_payload()
    second = json.loads(json.dumps(first))
    second[0]["id"] = "conversation-2"
    second[0]["title"] = "Second shard"
    second[0]["mapping"]["a"]["message"]["content"]["parts"] = ["Only the second shard answer"]
    with ZipFile(export, "w", ZIP_DEFLATED) as archive:
        archive.writestr("export/conversations-001.json", json.dumps(second))
        archive.writestr("export/conversations-000.json", json.dumps(first))
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_export(extractor, export.name)
    assert [item["title"] for item in preview["conversations"]] == ["Synthetic migration fixture", "Second shard"]
    selected = preview["conversations"][1]
    full_review = inspect_conversation(extractor, export.name, selected["id"], preview["source_sha256"])
    assert "Only the second shard answer" in full_review["content"]
    assert "The proposal has two risks." not in full_review["content"]
    assert "private chain of thought" not in full_review["content"]
    result = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), export.name,
                                 selected["id"], preview["source_sha256"], "sharded.md")
    note = (tmp_path / "vault" / result["path"]).read_text(encoding="utf-8")
    assert note == full_review["content"]
    assert "Only the second shard answer" in note
    assert "The proposal has two risks." not in note


def test_malformed_export_rows_do_not_renumber_reviewed_conversations(tmp_path):
    supported = export_payload()[0]
    payload = [None, "unsupported row", supported]
    source = tmp_path / "conversations.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    page = inspect_export(extractor, source.name)
    assert page["total_conversations"] == 3
    assert [item["id"] for item in page["conversations"]] == ["conversation-1@2"]
    found = search_export_titles(extractor, source.name, page["source_sha256"], "synthetic")
    assert [item["id"] for item in found["matches"]] == ["conversation-1@2"]
    reviewed = inspect_conversation(extractor, source.name, "conversation-1@2", page["source_sha256"])
    assert "The proposal has two risks." in reviewed["content"]
    with pytest.raises(ConversationImportError, match="unavailable"):
        inspect_conversation(extractor, source.name, "conversation-1@0", page["source_sha256"])
    saved = import_conversation(extractor, MarkdownVault(tmp_path / "vault"), source.name,
                                "conversation-1@2", page["source_sha256"], "position-003.md")
    assert (tmp_path / "vault" / saved["path"]).read_text(encoding="utf-8") == reviewed["content"]


def test_sharded_export_keeps_positions_of_unsupported_rows(tmp_path):
    archive_path = tmp_path / "sharded.zip"
    with ZipFile(archive_path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("conversations-000.json", json.dumps([None, export_payload()[0]]))
        archive.writestr("conversations-001.json", json.dumps([False, export_payload()[0]]))
    page = inspect_export(DocumentExtractor(tmp_path), archive_path.name)
    assert page["total_conversations"] == 4
    assert [item["id"] for item in page["conversations"]] == ["conversation-1@1", "conversation-1@3"]


@pytest.mark.parametrize("names", [
    ("conversations.json", "conversations-000.json"),
    ("conversations-000.json", "conversations-000.json"),
    ("conversations-000.json", "conversations-002.json"),
])
def test_chatgpt_export_zip_rejects_ambiguous_or_missing_shards(tmp_path, names):
    export = tmp_path / "ambiguous.zip"
    with ZipFile(export, "w", ZIP_DEFLATED) as archive:
        archive.writestr("a/" + names[0], json.dumps(export_payload()))
        archive.writestr("b/" + names[1], json.dumps(export_payload()))
    with pytest.raises(ConversationImportError, match="ambiguous|incomplete|duplicated"):
        inspect_export(DocumentExtractor(tmp_path), export.name)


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
    assert preview["note_sha256"] == result["note_sha256"] == hashlib.sha256(note.encode("utf-8")).hexdigest()
    assert preview["note_bytes"] == result["size"] == len(note.encode("utf-8"))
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


def test_markdown_review_pages_are_bounded_and_bound_to_exact_source(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "long-note.md"
    content = "A" * 8_000 + "Later approved content" + "B" * 8_000
    source.write_text(content, encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    first = inspect_markdown_source(extractor, source.name)
    assert first["offset"] == 0 and first["next_offset"] == 8_000
    assert first["preview"] == "A" * 8_000
    later = inspect_markdown_source(extractor, source.name, 8_000, first["source_sha256"])
    assert later["note_sha256"] == first["note_sha256"] and later["note_bytes"] == first["note_bytes"]
    assert later["offset"] == 8_000 and later["next_offset"] == 16_000
    assert later["preview"].startswith("Later approved content")
    final = inspect_markdown_source(extractor, source.name, 16_000, first["source_sha256"])
    assert final["next_offset"] is None and final["truncated"] is False
    with pytest.raises(ConversationImportError, match="page is invalid"):
        inspect_markdown_source(extractor, source.name, 8_001, first["source_sha256"])
    source.write_text(content + " changed", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed since preview"):
        inspect_markdown_source(extractor, source.name, 8_000, first["source_sha256"])
    assert not (tmp_path / "vault").exists()
    source.write_text("😀" * 8_000 + "Visible after Unicode page", encoding="utf-8")
    unicode_first = inspect_markdown_source(extractor, source.name)
    assert len(unicode_first["preview"]) == 8_000 and unicode_first["next_offset"] == 8_000
    assert inspect_markdown_source(extractor, source.name, 8_000, unicode_first["source_sha256"])["preview"] == "Visible after Unicode page"


def test_markdown_import_preserves_trailing_hard_breaks_and_blank_lines(tmp_path):
    source = tmp_path / "source.md"
    original = "First line  \nSecond line  \n\n"
    source.write_text(original, encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_markdown_source(extractor, source.name)
    assert preview["preview"] == original
    vault = MarkdownVault(tmp_path / "vault")
    result = import_markdown_source(extractor, vault, source.name, preview["source_sha256"], "note.md")
    saved = vault.read("note.md")
    assert original in saved
    assert hashlib.sha256(saved.encode()).hexdigest() == preview["note_sha256"] == result["note_sha256"]


def test_direct_markdown_import_rejects_empty_source_without_creating_note(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "empty.md"
    source.write_text(" \r\n\t ", encoding="utf-8")
    extractor = DocumentExtractor(workspace)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ConversationImportError, match="Markdown source is empty"):
        import_markdown_source(extractor, MarkdownVault(tmp_path / "vault"), source.name, digest, "imports/empty.md")
    assert not (tmp_path / "vault" / "imports" / "empty.md").exists()


def test_markdown_review_page_api_requires_auth_and_exact_hash(monkeypatch, tmp_path):
    from omnix.desktop_server import DesktopServer, Handler

    monkeypatch.setenv("OMNIX_IPC_TOKEN", "unit-test-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "note.md").write_text("A" * 8_000 + "Later private local text", encoding="utf-8")
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1/brain/import/markdown?path=note.md"
    headers = {"Authorization": "Bearer unit-test-token", "Origin": "tauri://localhost"}
    try:
        with urllib.request.urlopen(urllib.request.Request(base, headers=headers), timeout=3) as response:
            first = json.loads(response.read())
        page_url = base + f"&offset=8000&source_sha256={first['source_sha256']}"
        with urllib.request.urlopen(urllib.request.Request(page_url, headers=headers), timeout=3) as response:
            later = json.loads(response.read())
        assert later["preview"] == "Later private local text"
        assert later["next_offset"] is None
        with pytest.raises(urllib.error.HTTPError) as unauthorised:
            urllib.request.urlopen(page_url, timeout=3)
        assert unauthorised.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as missing_hash:
            urllib.request.urlopen(urllib.request.Request(base + "&offset=8000", headers=headers), timeout=3)
        assert missing_hash.value.code == 400
        assert not (tmp_path / "vault").exists()
    finally:
        server.shutdown()
        thread.join(3)
        server.server_close()
