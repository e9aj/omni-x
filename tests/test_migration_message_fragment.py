import hashlib
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from omnix.conversation_migration import ConversationImportError
from omnix.document_intelligence import DocumentExtractor
from omnix.migration_message_fragment import FRAGMENT_SIZE, inspect_message_fragment


def message(role, text, **fields):
    return {"message": {"author": {"role": role}, "content": {"parts": [text]}, **fields}}


def fixture(tmp_path):
    visible = "😀" * 8000 + "\r\n" + "x" * 16000 + "END_VISIBLE"
    mapping = {
        "a": message("user", visible),
        "b": message("assistant", "PRIVATE_ANALYSIS" * 2000, metadata={"channel": "analysis"}),
        "c": message("assistant", "PRIVATE_TOOL" * 2000, recipient="python"),
        "d": message("system", "PRIVATE_SYSTEM" * 2000),
        "e": message("assistant", "ordinary visible"),
    }
    raw = json.dumps([{"id": "fixture", "mapping": mapping}], ensure_ascii=False).encode()
    (tmp_path / "export.json").write_bytes(raw)
    return DocumentExtractor(tmp_path), hashlib.sha256(raw).hexdigest(), visible.replace("\r\n", "\n")


def test_long_visible_message_is_paged_as_unicode_scalars_without_private_content(tmp_path):
    extractor, digest, expected = fixture(tmp_path)
    pages = [inspect_message_fragment(extractor, "export.json", "fixture@0", digest, 0, offset)
             for offset in (0, 8000, 16000, 24000)]
    assert "".join(page["text"] for page in pages) == expected
    assert all(page["total"] == len(expected) and page["role"] == "user" for page in pages)
    assert [page["next_offset"] for page in pages] == [8000, 16000, 24000, None]
    assert set(pages[0]) == {"conversation_id", "source_sha256", "index", "offset", "total", "next_offset", "role", "text"}
    assert "PRIVATE" not in json.dumps(pages)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["export.json"]


def test_invalid_or_changed_source_and_hidden_messages_fail_closed(tmp_path):
    extractor, digest, _ = fixture(tmp_path)
    for index, offset in [(True, 0), (-1, 0), (0, True), (0, 1), (0, 32000), (1, 0), (2, 0)]:
        with pytest.raises(ConversationImportError):
            inspect_message_fragment(extractor, "export.json", "fixture@0", digest, index, offset)
    with pytest.raises(ConversationImportError):
        inspect_message_fragment(extractor, "export.json", "other@0", digest, 0, 0)
    (tmp_path / "export.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        inspect_message_fragment(extractor, "export.json", "fixture@0", digest, 0, 0)


def test_claude_thinking_blocks_and_hidden_messages_remain_excluded(tmp_path):
    messages = [
        {"uuid": "1", "parent_message_uuid": None, "sender": "assistant",
         "content": [{"type": "thinking", "text": "PRIVATE"}, {"type": "text", "text": "a" * 20001}]},
        {"uuid": "2", "parent_message_uuid": "1", "sender": "human", "is_hidden": True,
         "content": [{"type": "text", "text": "HIDDEN" * 4000}]},
    ]
    raw = json.dumps([{"uuid": "claude", "chat_messages": messages}]).encode()
    (tmp_path / "export.json").write_bytes(raw)
    result = inspect_message_fragment(DocumentExtractor(tmp_path), "export.json", "claude@0", hashlib.sha256(raw).hexdigest(), 0, 16000)
    assert result["text"] == "a" * 4001
    assert "PRIVATE" not in json.dumps(result) and "HIDDEN" not in json.dumps(result)


def test_invalid_unicode_in_long_message_is_rejected(tmp_path):
    raw = json.dumps([{"id": "fixture", "mapping": {"a": message("user", "x" * 24000 + "\ud800")}}]).encode()
    (tmp_path / "export.json").write_bytes(raw)
    with pytest.raises(ConversationImportError, match="invalid Unicode"):
        inspect_message_fragment(DocumentExtractor(tmp_path), "export.json", "fixture@0", hashlib.sha256(raw).hexdigest(), 0, 0)


def test_authenticated_fragment_endpoint_rejects_unbound_requests(tmp_path, monkeypatch):
    from omnix.desktop_server import DesktopServer, Handler
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _, digest, _ = fixture(workspace)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "unit-test-token")
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    query = urllib.parse.urlencode({"path": "export.json", "conversation_id": "fixture@0",
                                    "source_sha256": digest, "index": 0, "offset": FRAGMENT_SIZE})
    url = f"http://127.0.0.1:{server.server_port}/v1/brain/import/conversations/message-fragment?{query}"
    headers = {"Authorization": "Bearer unit-test-token", "Origin": "tauri://localhost"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=3) as response:
            assert json.loads(response.read())["offset"] == FRAGMENT_SIZE
        with pytest.raises(urllib.error.HTTPError) as unauth:
            urllib.request.urlopen(url, timeout=3)
        assert unauth.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as extra:
            urllib.request.urlopen(urllib.request.Request(url + "&extra=1", headers=headers), timeout=3)
        assert extra.value.code == 400
    finally:
        server.shutdown()
        thread.join(3)
        server.server_close()
