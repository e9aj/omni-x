import base64
import os
from contextlib import contextmanager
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


@pytest.mark.skipif(os.name != "nt", reason="Windows handle verification")
def test_windows_rejects_opened_sibling_alias_inside_vault(tmp_path, monkeypatch):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("first.md", "first")
    vault.write("second.md", "second")
    monkeypatch.setattr("omnix.brain._windows_final_path", lambda source: vault.root / "second.md")
    with pytest.raises(VaultError, match="outside"):
        vault.read("first.md")


@pytest.mark.skipif(os.name != "nt", reason="Windows file-handle delete sharing")
def test_windows_pins_final_note_against_relocation_while_open(tmp_path):
    import omnix.brain as brain

    vault = MarkdownVault(tmp_path / "vault")
    vault.write("note.md", "bounded synthetic content")
    path = vault.root / "note.md"
    fd = brain._windows_open_pinned_regular_file(path)
    with os.fdopen(fd, "rb") as source:
        with pytest.raises(OSError):
            path.rename(path.with_name("moved-note.md"))
        assert source.read() == b"bounded synthetic content"
    assert path.read_text(encoding="utf-8") == "bounded synthetic content"


@pytest.mark.skipif(os.name != "nt", reason="Windows directory-handle delete sharing")
def test_windows_pins_note_ancestors_during_read(tmp_path, monkeypatch):
    import omnix.brain as brain

    vault = MarkdownVault(tmp_path / "vault")
    vault.write("nested/note.md", "bounded synthetic content")
    parent = vault.root / "nested"
    original_open = brain._windows_open_pinned_regular_file

    def check_parent_pinned(path):
        with pytest.raises(OSError):
            parent.rename(parent.with_name("nested-moved"))
        return original_open(path)

    monkeypatch.setattr(brain, "_windows_open_pinned_regular_file", check_parent_pinned)
    assert vault.read("nested/note.md") == "bounded synthetic content"
    assert parent.is_dir()


def test_note_symlink_alias_cannot_redirect_a_write(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("original.md", "original")
    alias = vault.root / "alias.md"
    try:
        alias.symlink_to(vault.root / "original.md")
    except OSError:
        pytest.skip("file symlinks are unavailable")
    with pytest.raises((VaultError, OSError)):
        vault.write("alias.md", "replacement")
    assert vault.read("original.md") == "original"
    assert alias.is_symlink()


def test_attachment_symlink_alias_cannot_redirect_a_write(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    vault.save_attachment("original.txt", base64.b64encode(b"original").decode())
    alias = vault.attachments / "alias.txt"
    try:
        alias.symlink_to(vault.attachments / "original.txt")
    except OSError:
        pytest.skip("file symlinks are unavailable")
    with pytest.raises((VaultError, OSError)):
        vault.save_attachment("alias.txt", base64.b64encode(b"replacement").decode())
    assert (vault.attachments / "original.txt").read_bytes() == b"original"
    assert alias.is_symlink()


@pytest.mark.parametrize("operation", ["note", "attachment"])
def test_atomic_brain_publish_does_not_follow_last_moment_hardlink_swap(tmp_path, monkeypatch, operation):
    """A leaf swapped after validation must not redirect the final write."""
    import omnix.brain as brain

    vault = MarkdownVault(tmp_path / "vault")
    outside = tmp_path / "outside.txt"
    outside.write_text("synthetic external fixture", encoding="utf-8")
    if operation == "note":
        relative = "note.md"
        vault.write(relative, "original note")
        target = vault.root / relative
        expected = "revised note"
        write = lambda: vault.write(relative, expected)
        read = lambda: vault.read(relative)
    else:
        relative = "attachment.txt"
        vault.save_attachment(relative, base64.b64encode(b"original attachment").decode())
        target = vault.attachments / relative
        expected = b"revised attachment"
        write = lambda: vault.save_attachment(relative, base64.b64encode(expected).decode())
        read = lambda: target.read_bytes()

    original_replace = brain.os.replace
    swapped = False

    def swap_leaf_then_publish(source, destination, *args, **kwargs):
        nonlocal swapped
        if not swapped and Path(str(destination)).name == target.name:
            target.unlink()
            os.link(outside, target)
            swapped = True
        return original_replace(source, destination, *args, **kwargs)

    from pathlib import Path
    monkeypatch.setattr(brain.os, "replace", swap_leaf_then_publish)
    write()

    assert swapped
    assert read() == expected
    assert outside.read_text(encoding="utf-8") == "synthetic external fixture"
    assert target.stat().st_nlink == 1
    if operation == "note":
        versions = vault.history("note.md")
        assert len(versions) == 1
        assert vault.read_history("note.md", versions[0]["path"]) == "original note"


def test_vault_rejects_escape_and_non_markdown(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(VaultError):
        vault.write("../outside.md", "no")
    with pytest.raises(VaultError):
        vault.write("unsafe.txt", "no")


@pytest.mark.skipif(os.name != "nt", reason="Windows device names and alternate streams")
@pytest.mark.parametrize("name", ["CON.md", "COM1.md", "note:secret.md"])
def test_windows_rejects_devices_and_alternate_streams_before_writing(tmp_path, name):
    vault = MarkdownVault(tmp_path / "vault")
    with pytest.raises(VaultError, match="invalid"):
        vault.write(name, "no")
    with pytest.raises(VaultError, match="invalid"):
        vault.create(name, "no")
    with pytest.raises(VaultError, match="invalid"):
        vault.save_attachment(name, base64.b64encode(b"no").decode())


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


@pytest.mark.skipif(os.name != "nt", reason="Windows directory-handle protection")
def test_windows_note_write_pins_note_history_and_vault_directories(tmp_path, monkeypatch):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("folder/note.md", "original")
    original = vault._write_pinned

    def attempt_replacement(path, content):
        for directory in (vault.root, vault.root / "folder", vault.history_root):
            with pytest.raises(OSError):
                directory.rename(directory.with_name(directory.name + "-moved"))
        return original(path, content)

    monkeypatch.setattr(vault, "_write_pinned", attempt_replacement)
    vault.write("folder/note.md", "revised")
    assert vault.read("folder/note.md") == "revised"
    assert vault.read_history("folder/note.md", vault.history("folder/note.md")[0]["path"]) == "original"


@pytest.mark.skipif(os.name != "nt", reason="Windows directory-handle protection")
def test_windows_create_and_attachment_pin_parent_directories(tmp_path, monkeypatch):
    vault = MarkdownVault(tmp_path / "vault")
    original_create = vault._create_pinned
    original_save = vault._save_attachment_pinned

    def attack_create(path, content):
        with pytest.raises(OSError):
            path.parent.rename(path.parent.with_name("stolen"))
        return original_create(path, content)

    def attack_attachment(path, data):
        with pytest.raises(OSError):
            vault.attachments.rename(vault.root / "stolen-attachments")
        with pytest.raises(OSError):
            path.parent.rename(path.parent.with_name("stolen-subdir"))
        return original_save(path, data)

    monkeypatch.setattr(vault, "_create_pinned", attack_create)
    monkeypatch.setattr(vault, "_save_attachment_pinned", attack_attachment)
    vault.create("folder/note.md", "text")
    vault.save_attachment("nested/file.txt", base64.b64encode(b"data").decode())
    assert vault.read("folder/note.md") == "text"
    assert (vault.attachments / "nested/file.txt").read_bytes() == b"data"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction protection")
@pytest.mark.parametrize("attachment", [False, True])
def test_windows_rejects_existing_internal_junction_alias(tmp_path, attachment):
    import _winapi
    if not hasattr(_winapi, "CreateJunction"):
        pytest.skip("this Python does not expose junction creation")
    vault = MarkdownVault(tmp_path / "vault")
    if attachment:
        vault.save_attachment("real/file.txt", base64.b64encode(b"original").decode())
        _winapi.CreateJunction(str(vault.attachments / "real"), str(vault.attachments / "alias"))
        with pytest.raises((VaultError, OSError)):
            vault.save_attachment("alias/file.txt", base64.b64encode(b"replacement").decode())
        assert (vault.attachments / "real/file.txt").read_bytes() == b"original"
    else:
        vault.write("real/note.md", "original")
        _winapi.CreateJunction(str(vault.root / "real"), str(vault.root / "alias"))
        with pytest.raises((VaultError, OSError)):
            vault.read("alias/note.md")
        with pytest.raises((VaultError, OSError)):
            vault.write("alias/note.md", "replacement")
        assert vault.read("real/note.md") == "original"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction protection")
@pytest.mark.parametrize("redirect_history", [False, True])
def test_windows_rejects_junction_swapped_after_note_path_validation(tmp_path, monkeypatch, redirect_history):
    import _winapi
    import omnix.brain as brain
    if not hasattr(_winapi, "CreateJunction"):
        pytest.skip("this Python does not expose junction creation")
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("folder/note.md", "original")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "note.md").write_text("outside fixture", encoding="utf-8")
    original_pin = brain._windows_pin_directories

    @contextmanager
    def swap_then_pin(root, *directories):
        target = vault.history_root if redirect_history else vault.root / "folder"
        target.rename(target.with_name(target.name + "-moved"))
        _winapi.CreateJunction(str(outside), str(target))
        with original_pin(root, *directories):
            yield

    monkeypatch.setattr(brain, "_windows_pin_directories", swap_then_pin)
    with pytest.raises((VaultError, OSError)):
        vault.write("folder/note.md", "revised")
    assert (outside / "note.md").read_text(encoding="utf-8") == "outside fixture"
    assert sorted(path.name for path in outside.iterdir()) == ["note.md"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX descriptor-relative protection")
@pytest.mark.parametrize("operation", ["write", "create", "attachment", "history"])
def test_posix_rejects_parent_swapped_to_symlink_after_validation(tmp_path, monkeypatch, operation):
    import omnix.brain as brain
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("folder/note.md", "original")
    (vault.attachments / "folder").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "note.md").write_text("outside fixture", encoding="utf-8")
    original_directory = brain._posix_directory
    attacked = False

    @contextmanager
    def swap_then_open(root, directory):
        nonlocal attacked
        target = vault.history_root if operation == "history" else (
            vault.attachments / "folder" if operation == "attachment" else vault.root / "folder"
        )
        if not attacked and directory == target:
            attacked = True
            target.rename(target.with_name(target.name + "-moved"))
            target.symlink_to(outside, target_is_directory=True)
        with original_directory(root, directory) as fd:
            yield fd

    monkeypatch.setattr(brain, "_posix_directory", swap_then_open)
    with pytest.raises((VaultError, OSError)):
        if operation in {"write", "history"}:
            vault.write("folder/note.md", "revised")
        elif operation == "create":
            vault.create("folder/new.md", "revised")
        else:
            vault.save_attachment("folder/file.txt", base64.b64encode(b"revised").decode())
    assert attacked
    assert (outside / "note.md").read_text(encoding="utf-8") == "outside fixture"
    assert sorted(path.name for path in outside.iterdir()) == ["note.md"]


def test_note_hardlink_to_external_file_cannot_be_read_or_snapshotted(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    outside = tmp_path / "outside.md"
    outside.write_text("synthetic external content", encoding="utf-8")
    link = vault.root / "linked.md"
    try:
        os.link(outside, link)
    except OSError as exc:
        pytest.skip(f"hard links unavailable: {type(exc).__name__}")
    with pytest.raises(VaultError, match="multiple links"):
        vault.read("linked.md")
    with pytest.raises(VaultError, match="multiple links"):
        vault.write("linked.md", "replacement")
    assert outside.read_text(encoding="utf-8") == "synthetic external content"
    assert not list(vault.history_root.iterdir())


def test_history_hardlink_to_external_file_cannot_be_read(tmp_path):
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("note.md", "synthetic note")
    outside = tmp_path / "outside.md"
    outside.write_text("synthetic external content", encoding="utf-8")
    version = f"{vault._history_key(vault.root / 'note.md')}.{'a' * 32}.md"
    try:
        os.link(outside, vault.history_root / version)
    except OSError as exc:
        pytest.skip(f"hard links unavailable: {type(exc).__name__}")
    with pytest.raises(VaultError, match="multiple links"):
        vault.read_history("note.md", version)
    assert outside.read_text(encoding="utf-8") == "synthetic external content"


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
