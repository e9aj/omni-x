import hashlib
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.conversation_migration import ConversationImportError, inspect_conversation, inspect_export
from omnix.document_intelligence import DocumentExtractor
from omnix.desktop_server import Handler
from omnix.migration_recovery_locator import locate_reviewed_conversation


def fixture(title="Synthetic conversation", text="Visible fixture", ident="fixture"):
    return {"id": ident, "title": title, "mapping": {
        "visible": {"message": {"author": {"role": "user"}, "content": {"parts": [text]}}},
        "hidden": {"message": {"author": {"role": "assistant"}, "content": {"parts": ["private fixture"]},
                                "metadata": {"channel": "analysis"}}},
    }}


def test_locate_rechecks_exact_export_and_review_without_returning_content(tmp_path):
    source = tmp_path / "export.json"
    source.write_text(json.dumps([fixture(), fixture("Other", "Different", "other")]), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    page = inspect_export(extractor, "export.json")
    ident = page["conversations"][1]["id"]
    reviewed = inspect_conversation(extractor, "export.json", ident, page["source_sha256"])
    fingerprint = hashlib.sha256(reviewed["content"].encode()).hexdigest()
    located = locate_reviewed_conversation(extractor, "export.json", page["source_sha256"], fingerprint)
    assert located == {"source_sha256": page["source_sha256"], "content_sha256": fingerprint,
                       "status": "matched", "conversation_id": ident}
    assert "Different" not in json.dumps(located) and "private fixture" not in json.dumps(located)
    assert locate_reviewed_conversation(extractor, "export.json", page["source_sha256"], "0" * 64)["status"] == "not_found"
    (tmp_path / "renamed.json").write_bytes(source.read_bytes())
    assert locate_reviewed_conversation(extractor, "renamed.json", page["source_sha256"], fingerprint)["status"] == "not_found"
    source.write_text("[]", encoding="utf-8")
    with pytest.raises(ConversationImportError, match="changed"):
        locate_reviewed_conversation(extractor, "export.json", page["source_sha256"], fingerprint)
    with pytest.raises(ConversationImportError, match="fingerprints"):
        locate_reviewed_conversation(extractor, "export.json", "bad", fingerprint)


def test_duplicate_generated_notes_are_ambiguous(tmp_path):
    (tmp_path / "export.json").write_text(json.dumps([fixture(), fixture(ident="other")]), encoding="utf-8")
    extractor = DocumentExtractor(tmp_path)
    page = inspect_export(extractor, "export.json")
    reviewed = inspect_conversation(extractor, "export.json", page["conversations"][0]["id"], page["source_sha256"])
    fingerprint = hashlib.sha256(reviewed["content"].encode()).hexdigest()
    result = locate_reviewed_conversation(extractor, "export.json", page["source_sha256"], fingerprint)
    assert result["status"] == "ambiguous" and result["conversation_id"] is None


def test_locator_endpoint_is_authenticated_and_read_only(tmp_path, monkeypatch):
    source = tmp_path / "export.json"
    source.write_text(json.dumps([fixture()]), encoding="utf-8")
    monkeypatch.setattr("omnix.desktop_server.workspace_dir", lambda: tmp_path)
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-locator-token")
    extractor = DocumentExtractor(tmp_path)
    page = inspect_export(extractor, "export.json")
    ident = page["conversations"][0]["id"]
    content = inspect_conversation(extractor, "export.json", ident, page["source_sha256"])["content"]
    body = {"path": "export.json", "source_sha256": page["source_sha256"],
            "content_sha256": hashlib.sha256(content.encode()).hexdigest()}
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        def call(payload, authenticated=True):
            headers = {"Content-Type": "application/json", "Origin": "tauri://localhost"}
            if authenticated:
                headers["Authorization"] = "Bearer synthetic-locator-token"
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/brain/import/conversations/locate-reviewed",
                data=json.dumps(payload).encode(), headers=headers, method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)
        with pytest.raises(urllib.error.HTTPError) as denied:
            call(body, False)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            call(body | {"path": "../export.json"})
        assert invalid.value.code == 400
        result = call(body)
        assert result["status"] == "matched" and result["conversation_id"] == ident
        assert "Visible fixture" not in json.dumps(result) and "private fixture" not in json.dumps(result)
        assert list(tmp_path.iterdir()) == [source]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
