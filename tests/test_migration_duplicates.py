import hashlib
import json
import threading
import urllib.error
import urllib.request

import pytest

from omnix.brain import MarkdownVault
from omnix.conversation_migration import _conversation_source_note, inspect_conversation, inspect_export
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_duplicates import find_exact_conversation_notes


def fixture_source(root):
    root.mkdir(exist_ok=True)
    export = root / "conversations.json"
    export.write_text(json.dumps([{"id": "fixture", "title": "Synthetic", "mapping": {
        "u": {"message": {"author": {"role": "user"}, "content": {"parts": ["Local test text"]}, "create_time": 1}}
    }}]), encoding="utf-8")
    extractor = DocumentExtractor(root)
    page = inspect_export(extractor, export.name)
    ident = page["conversations"][0]["id"]
    note = inspect_conversation(extractor, export.name, ident, page["source_sha256"])["content"]
    return extractor, ident, page["source_sha256"], note


def test_exact_duplicate_check_is_scoped_read_only_and_source_bound(tmp_path):
    extractor, ident, digest, content = fixture_source(tmp_path / "workspace")
    vault = MarkdownVault(tmp_path / "vault")
    vault.create("imports/exact.md", content)
    vault.create("imports/edited.md", content + "edited")
    vault.create("imports/nested/other.md", content)
    vault.create("outside.md", content)
    result = find_exact_conversation_notes(extractor, vault, "conversations.json", ident, digest, "imports")
    assert result["matches"] == ["imports/exact.md"]
    assert result["checked"] == 2 and result["complete"]
    assert content not in json.dumps(result)
    assert vault.read("imports/edited.md") == content + "edited"
    assert find_exact_conversation_notes(extractor, vault, "conversations.json", ident, digest, "")["matches"] == ["outside.md"]
    for folder in ("../outside", "/imports", ".history", "Attachments", "imports/../", "C:/temp", "imports\\nested"):
        with pytest.raises(ValueError):
            find_exact_conversation_notes(extractor, vault, "conversations.json", ident, digest, folder)
    (tmp_path / "workspace" / "conversations.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        find_exact_conversation_notes(extractor, vault, "conversations.json", ident, digest, "imports")


def test_duplicate_check_refuses_over_limit_and_never_follows_links(tmp_path):
    extractor, ident, digest, content = fixture_source(tmp_path / "workspace")
    vault = MarkdownVault(tmp_path / "vault")
    outside = tmp_path / "outside.md"
    outside.write_text(content, encoding="utf-8")
    try:
        (vault.root / "linked.md").symlink_to(outside)
    except OSError:
        pass  # Windows may prohibit creating a symlink for this fixture.
    result = find_exact_conversation_notes(extractor, vault, "conversations.json", ident, digest, "")
    assert result["matches"] == []
    if (vault.root / "linked.md").is_symlink():
        assert not result["complete"] and result["skipped"] == 1
    for index in range(201):
        (vault.root / f"{index}.md").write_text("fixture", encoding="utf-8")
    with pytest.raises(ValueError, match="more than 200"):
        find_exact_conversation_notes(extractor, vault, "conversations.json", ident, digest, "")


def test_moved_export_body_matches_are_separate_and_never_modify_notes(tmp_path):
    extractor, ident, digest, content = fixture_source(tmp_path / "workspace")
    export = tmp_path / "workspace" / "conversations.json"
    (export.parent / "renamed.json").write_bytes(export.read_bytes())
    vault = MarkdownVault(tmp_path / "vault")
    body = content.removesuffix(_conversation_source_note("conversations.json", digest))
    vault.create("imports/old.md", content)
    vault.create("imports/other-source.md", body + _conversation_source_note("elsewhere.json", "b" * 64))
    vault.create("imports/edited.md", body + "edited" + _conversation_source_note("elsewhere.json", digest))
    vault.create("imports/malformed.md", body + '\n\n---\nSource export: `"elsewhere.json"`\nSource SHA-256: `bad`\n')
    vault.create("imports/exact.md", inspect_conversation(extractor, "renamed.json", ident, digest)["content"])
    vault.create("imports/nested/old.md", content)
    result = find_exact_conversation_notes(extractor, vault, "renamed.json", ident, digest, "imports")
    assert result["matches"] == ["imports/exact.md"]
    assert result["body_matches"] == ["imports/old.md", "imports/other-source.md"]
    assert result["checked"] == 5 and result["complete"]
    assert body not in json.dumps(result)
    assert vault.read("imports/old.md") == content


def test_duplicate_endpoint_requires_auth_and_exact_fields(monkeypatch, tmp_path):
    from omnix.desktop_server import DesktopServer, Handler

    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-ipc")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        extractor, ident, digest, content = fixture_source(tmp_path / "data" / "workspace")
        MarkdownVault(tmp_path / "vault").create("exact.md", content)
        body = {"path": "conversations.json", "conversation_id": ident, "source_sha256": digest, "folder": ""}
        url = f"http://127.0.0.1:{server.server_port}/v1/brain/import/conversations/duplicates"
        headers = {"Authorization": "Bearer fixture-ipc", "Origin": "tauri://localhost", "Content-Type": "application/json"}

        def post(value, auth):
            return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(value).encode(),
                headers=auth, method="POST"), timeout=5)  # nosec B310

        with pytest.raises(urllib.error.HTTPError) as denied:
            post(body, {})
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            post({**body, "extra": True}, headers)
        assert invalid.value.code == 400
        with post(body, headers) as response:
            assert json.load(response)["matches"] == ["exact.md"]
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
