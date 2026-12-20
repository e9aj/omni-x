import hashlib
import sqlite3

import pytest

from omnix.backup_archive_comparison import compare_backup_archives
from omnix.brain import MarkdownVault
from omnix.portable_backup import create_encrypted_export

PASSWORD_A = "synthetic first archive password"
PASSWORD_B = "synthetic second archive password"


def archives(tmp_path, count=1):
    database = tmp_path / "fixture.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE sample (value TEXT)")
    connection.execute("INSERT INTO sample VALUES ('private fixture')")
    connection.commit()
    connection.close()
    vault = MarkdownVault(tmp_path / "brain")
    vault.create("same.md", "same private fixture")
    vault.create("changed.md", "original private fixture")
    vault.create("removed.md", "removed private fixture")
    a, b = tmp_path / "a.omx", tmp_path / "b.omx"
    create_encrypted_export(database, vault.root, a, PASSWORD_A)
    vault.write("changed.md", "different private fixture")
    (vault.root / "removed.md").unlink()
    for index in range(count):
        vault.create(f"added-{index:03}.md", "added private fixture")
    create_encrypted_export(database, vault.root, b, PASSWORD_B)
    return a, b


def request(a, b, **extra):
    return {"archive_a": str(a), "archive_b": str(b), "passphrase_a": PASSWORD_A,
            "passphrase_b": PASSWORD_B, "offset": 0, **extra}


def test_authenticated_read_only_comparison(tmp_path):
    a, b = archives(tmp_path)
    original = (a.read_bytes(), b.read_bytes())
    result = compare_backup_archives(request(a, b))
    assert result["database_bytes_equal"] and result["writes_performed"] is False
    assert result["counts"] == {"only_a": 1, "only_b": 1, "different": 1, "same": 1}
    assert [(item["path"], item["state"]) for item in result["changes"]] == [
        ("added-000.md", "only_b"), ("changed.md", "different"), ("removed.md", "only_a")]
    assert "private fixture" not in str(result)
    assert (a.read_bytes(), b.read_bytes()) == original


def test_pages_require_exact_authenticated_archive_fingerprints(tmp_path):
    a, b = archives(tmp_path, 55)
    first = compare_backup_archives(request(a, b))
    assert len(first["changes"]) == 50 and first["next_offset"] == 50
    with pytest.raises(ValueError):
        compare_backup_archives(request(a, b, offset=50))
    bound = {"offset": 50, "sha256_a": first["sha256_a"], "sha256_b": first["sha256_b"]}
    last = compare_backup_archives(request(a, b, **bound))
    assert len(last["changes"]) == 7 and last["next_offset"] is None
    with pytest.raises(ValueError):
        compare_backup_archives(request(a, b, **{**bound, "sha256_b": "0" * 64}))
    assert first["sha256_a"] == hashlib.sha256(a.read_bytes()).hexdigest()


def test_rejects_bad_password_tampering_paths_and_unbounded_requests(tmp_path):
    a, b = archives(tmp_path)
    with pytest.raises(ValueError):
        compare_backup_archives(request(a, b, passphrase_b="wrong synthetic password"))
    for extra in ({"archive_a": "relative.omx"}, {"offset": True}, {"offset": 51},
                  {"offset": 2050}, {"unexpected": True}, {"sha256_a": "0" * 64}):
        with pytest.raises(ValueError):
            compare_backup_archives(request(a, b, **extra))
    b.write_bytes(b.read_bytes()[:-1] + bytes([b.read_bytes()[-1] ^ 1]))
    with pytest.raises(ValueError, match="authenticated"):
        compare_backup_archives(request(a, b))
