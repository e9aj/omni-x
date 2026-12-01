import base64
import os
from concurrent.futures import ThreadPoolExecutor
import pytest

from omnix.brain import MarkdownVault, VaultError
from omnix.store import Store
from omnix.semantic_index import SemanticIndex


def test_vault_writes_reads_lists_and_searches(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("projects/alpha.md", "# Alpha\nOMNI-X Brain evidence")
    assert vault.read("projects/alpha.md").startswith("# Alpha")
    assert vault.search("evidence")[0]["path"] == "projects/alpha.md"
    assert vault.list_notes()[0]["path"] == "projects/alpha.md"


def test_read_rejects_directory_redirected_after_path_check(tmp_path, monkeypatch):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("folder/note.md", "public")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "note.md").write_text("private fixture", encoding="utf-8")
    original = vault._read_opened

    def redirect(path, *, history):
        directory = vault.root / "folder"
        directory.rename(vault.root / "original-folder")
        try:
            directory.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("directory symlinks are unavailable")
        return original(path, history=history)

    monkeypatch.setattr(vault, "_read_opened", redirect)
    with pytest.raises((VaultError, OSError)):
        vault.read("folder/note.md")


def test_read_enforces_limit_on_opened_content(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    (vault.root / "large.md").write_bytes(b"a" * 5_000_001)
    with pytest.raises(VaultError, match="5 MB"):
        vault.read("large.md")


@pytest.mark.skipif(os.name != "nt", reason="Windows handle verification")
def test_read_checks_opened_handle_before_reading(tmp_path, monkeypatch):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("note.md", "public")
    monkeypatch.setattr("omnix.brain._windows_final_path", lambda source: tmp_path / "outside.md")
    with pytest.raises(VaultError, match="outside"):
        vault.read("note.md")


def test_vault_rejects_escape_and_non_markdown(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(VaultError):
        vault.write("../outside.md", "no")
    with pytest.raises(VaultError):
        vault.write("unsafe.txt", "no")


def test_create_never_replaces_existing_note_under_concurrency(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    def create(content):
        try:
            vault.create("shared.md", content)
            return True
        except VaultError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(create, ["first", "second"]))
    assert sum(outcomes) == 1
    original = vault.read("shared.md")
    assert original in {"first", "second"}
    with pytest.raises(VaultError, match="already exists"):
        vault.create("shared.md", "replacement")
    assert vault.read("shared.md") == original


def test_search_shows_match_context_beyond_start_of_note(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("long.md", "x" * 600 + " important evidence " + "y" * 600)
    assert "important evidence" in vault.search("important evidence")[0]["snippet"]


def test_listing_excludes_links_outside_vault_and_into_history(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    outside = tmp_path / "outside.md"
    outside.write_text("private", encoding="utf-8")
    archived = vault.history_root / "archived.md"
    archived.write_text("historical", encoding="utf-8")
    try:
        (vault.root / "outside.md").symlink_to(outside)
        (vault.root / "history-link.md").symlink_to(archived)
    except OSError:
        pytest.skip("file symlinks are unavailable")
    assert vault.list_notes() == []


def test_brain_graph_backlinks_and_document_inspection(tmp_path):
    vault = MarkdownVault(tmp_path / "brain")
    vault.write("alpha.md", "# Alpha\nLinks to [[beta]].")
    vault.write("beta.md", "## Beta\nKnowledge.")
    assert vault.graph()["edges"] == [{"source": "alpha.md", "target": "beta.md"}]
    assert vault.backlinks("beta.md") == ["alpha.md"]
    inspected = vault.inspect("beta.md")
    assert inspected["headings"] == ["Beta"]
    assert inspected["word_count"] == 3


def test_graph_resolves_relative_links_and_reports_missing_without_code_or_duplicates(tmp_path):
    vault = MarkdownVault(tmp_path / "brain")
    vault.write("projects/index.md", "[[detail]] [[detail|again]] [[missing]]\n```md\n[[not-a-link]]\n```\n[[../root]]")
    vault.write("projects/detail.md", "# Detail")
    vault.write("root.md", "# Root")
    graph = vault.graph()
    assert graph["edges"] == [{"source": "projects/index.md", "target": "projects/detail.md"}, {"source": "projects/index.md", "target": "root.md"}]
    assert graph["unresolved"] == [{"source": "projects/index.md", "target": "missing"}]
    assert graph["truncated"] is False
    assert vault.backlinks("projects/detail.md") == ["projects/index.md"]


def test_graph_bounds_unresolved_references(tmp_path):
    vault = MarkdownVault(tmp_path / "brain")
    vault.write("index.md", " ".join(f"[[missing-{i}]]" for i in range(1100)))
    graph = vault.graph()
    assert len(graph["unresolved"]) == 1000
    assert graph["truncated"] is True


def test_brain_attachment_is_contained_and_bounded(tmp_path):
    vault = MarkdownVault(tmp_path / "brain")
    path = vault.save_attachment("source.txt", base64.b64encode(b"evidence").decode())
    assert path == "source.txt"
    assert vault.list_attachments()[0]["path"] == "source.txt"
    with pytest.raises(VaultError):
        vault.save_attachment("../escape.txt", base64.b64encode(b"no").decode())


def test_history_cannot_be_used_as_an_editable_note(tmp_path):
    vault = MarkdownVault(tmp_path / "brain")
    with pytest.raises(VaultError, match="history"):
        vault.write(".history/forged.md", "forged")
    assert not (vault.history_root / "forged.md").exists()


@pytest.mark.parametrize("internal", ["attachments", ".history"])
def test_vault_rejects_redirected_internal_directories(tmp_path, internal):
    root = tmp_path / "brain"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    try:
        (root / internal).symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable")
    with pytest.raises(VaultError, match="redirected"):
        MarkdownVault(root)


def test_attachment_listing_does_not_report_external_symlink(tmp_path):
    vault = MarkdownVault(tmp_path / "brain")
    outside = tmp_path / "outside.txt"
    outside.write_text("fixture", encoding="utf-8")
    try:
        (vault.attachments / "external.txt").symlink_to(outside)
    except OSError:
        pytest.skip("file symlinks are unavailable")
    assert vault.list_attachments() == []


def test_brain_note_history_is_portable_and_excludes_history_from_notes(tmp_path):
    vault = MarkdownVault(tmp_path / "brain")
    vault.write("note.md", "first")
    vault.write("note.md", "second")
    assert vault.read("note.md") == "second"
    assert len(vault.history("note.md")) == 1
    assert [item["path"] for item in vault.list_notes()] == ["note.md"]


def test_history_preview_is_bound_to_note_and_preserves_current_version(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("nested/note.md", "first")
    vault.write("nested/note.md", "second")
    version = vault.history("nested/note.md")[0]["path"]
    vault.write("nested__note.md", "other")
    with pytest.raises(ValueError):
        vault.read_history("nested__note.md", version)
    assert vault.read_history("nested/note.md", version) == "first"
    assert vault.read("nested/note.md") == "second"
    vault.write("nested/note.md", vault.read_history("nested/note.md", version))
    assert vault.read("nested/note.md") == "first"
    assert any(vault.read_history("nested/note.md", entry["path"]) == "second" for entry in vault.history("nested/note.md"))


def test_local_semantic_index_is_persistent_and_deterministic(tmp_path):
    vault = MarkdownVault(tmp_path / "brain")
    vault.write("python.md", "Python packaging and Windows installer")
    vault.write("garden.md", "Tomatoes and herbs in the garden")
    store = Store(tmp_path / "state.sqlite3")
    index = SemanticIndex(store, tmp_path / "brain")
    assert index.rebuild(((str(item["path"]), vault.read(str(item["path"]))) for item in vault.list_notes())) == 2
    assert index.search("Windows Python")[0]["path"] == "python.md"
    reopened = SemanticIndex(Store(tmp_path / "state.sqlite3"), tmp_path / "brain")
    assert reopened.search("garden")[0]["path"] == "garden.md"


def test_neural_embedding_requires_an_existing_local_model(tmp_path):
    with pytest.raises(ValueError, match="local embedding model"):
        SemanticIndex.neural_vector("private note", tmp_path / "missing-model")
