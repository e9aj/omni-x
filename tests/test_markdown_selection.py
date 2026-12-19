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

def test_disjoint_pages_are_exact_bound_and_create_only(tmp_path):
    source = ("A" * 8000 + "B" * 8000 + "C" * 8000 + "D").encode()
    (tmp_path / "source.md").write_bytes(source)
    digest = hashlib.sha256(source).hexdigest()
    extractor = DocumentExtractor(tmp_path)
    preview = inspect_markdown_selection(extractor, "source.md", digest, 1, 4, [1, 3, 4])
    assert preview["pages"] == [1, 3, 4] and preview["characters"] == 16001
    assert "B" * 20 not in preview["content"]
    assert "C" * 20 in preview["content"] and "Source page 4" in preview["content"]
    assert "Selected source pages: 1, 3, 4" in preview["content"]
    vault = MarkdownVault(tmp_path / "Brain")
    with pytest.raises(ConversationImportError, match="exact reviewed"):
        import_markdown_selection(extractor, vault, "source.md", digest, 1, 4,
                                  preview["note_sha256"], "selected.md", [1, 2, 4])
    assert not (vault.root / "selected.md").exists()
    receipt = import_markdown_selection(extractor, vault, "source.md", digest, 1, 4,
                                         preview["note_sha256"], "selected.md", [1, 3, 4])
    assert vault.read(receipt["path"]) == preview["content"]
    with pytest.raises(ValueError):
        import_markdown_selection(extractor, vault, "source.md", digest, 1, 4,
                                  preview["note_sha256"], "selected.md", [1, 3, 4])
    (tmp_path / "source.md").write_bytes(source + b"changed")
    with pytest.raises(ConversationImportError, match="changed"):
        inspect_markdown_selection(extractor, "source.md", digest, 1, 4, [1, 3, 4])


@pytest.mark.parametrize("pages", [[], [1, 1], [3, 1], [True, 3], [1, 4], [1, "3"], list(range(1, 12))])
def test_explicit_pages_reject_invalid_selection(tmp_path, pages):
    raw = b"x" * 16001
    (tmp_path / "source.md").write_bytes(raw)
    with pytest.raises(ConversationImportError):
        inspect_markdown_selection(DocumentExtractor(tmp_path), "source.md",
                                   hashlib.sha256(raw).hexdigest(), 1, 3, pages)

def test_authenticated_disjoint_selection_roundtrip(tmp_path, monkeypatch):
    import json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from omnix.desktop_server import Handler

    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "brain"))
    workspace = tmp_path / "data" / "workspace"
    workspace.mkdir(parents=True)
    raw = ("A" * 8000 + "B" * 8000 + "C" * 50).encode()
    (workspace / "source.md").write_bytes(raw)
    body = {"path": "source.md", "source_sha256": hashlib.sha256(raw).hexdigest(),
            "first_page": 1, "last_page": 3, "pages": [1, 3]}
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1/brain/import/markdown/selection"
    headers = {"Authorization": "Bearer synthetic-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    def post(url, data, authenticated=True):
        request = urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers if authenticated else {})
        with urllib.request.urlopen(request, timeout=3) as response:
            return json.load(response)
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            post(base + "/inspect", body, False)
        assert denied.value.code == 401
        preview = post(base + "/inspect", body)
        assert preview["pages"] == [1, 3] and "B" * 20 not in preview["content"]
        receipt = post(base, {**body, "destination": "selected.md", "note_sha256": preview["note_sha256"]})
        assert receipt["note_sha256"] == preview["note_sha256"]
        assert (tmp_path / "brain" / "selected.md").read_text(encoding="utf-8") == preview["content"]
        with pytest.raises(urllib.error.HTTPError):
            post(base, {**body, "destination": "selected.md", "note_sha256": preview["note_sha256"]})
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
