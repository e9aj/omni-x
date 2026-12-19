import hashlib
import os

import pytest

from omnix.document_intelligence import DocumentError, DocumentExtractor
from omnix.local_html_review import MAX_HTML_REVIEW_BYTES, review_local_html


def test_offline_review_excludes_form_values_destinations_and_scripts(tmp_path):
    raw = b"""<html><h1>Guide</h1><p>Visible text</p>
    <a href="https://private.invalid/token">Reference</a>
    <script>secretScript()</script><style>secretStyle</style>
    <div hidden>secretHidden</div>
    <form action="https://private.invalid/submit"><input type="password" name="secretName" value="secretValue" required>
    <textarea>secretText</textarea><select><option>secretOption</option></select>
    <button>secretButton</button></form></html>"""
    (tmp_path / "guide.html").write_bytes(raw)
    result = review_local_html(DocumentExtractor(tmp_path), "guide.html")
    assert result["source_sha256"] == hashlib.sha256(raw).hexdigest()
    assert "Visible text" in result["text"] and "secret" not in str(result).lower()
    assert result["outline"] == [{"type": "heading", "label": "Guide", "level": 1},
                                 {"type": "link", "label": "Reference"}]
    assert result["forms"][0]["controls"][0] == {"type": "password", "required": True, "disabled": False}
    assert "private.invalid" not in str(result)


def test_review_is_workspace_only_bounded_and_opt_in(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (tmp_path / "outside.html").write_text("<p>outside</p>", encoding="utf-8")
    extractor = DocumentExtractor(root)
    for path in ("../outside.html", str(tmp_path / "outside.html"), "notes.txt", "file.html:stream"):
        with pytest.raises((DocumentError, ValueError)):
            review_local_html(extractor, path)
    (root / "large.html").write_bytes(b"x" * (MAX_HTML_REVIEW_BYTES + 1))
    with pytest.raises(DocumentError):
        review_local_html(extractor, "large.html")
    (root / "bad.htm").write_bytes(b"\xff")
    with pytest.raises(ValueError, match="UTF-8"):
        review_local_html(extractor, "bad.htm")
    (root / "valid.html").write_text("<p>ok</p>", encoding="utf-8")
    with pytest.raises(DocumentError):
        extractor.read_bytes("valid.html")
    with pytest.raises(DocumentError):
        extractor.read_bytes("valid.html", html_review=True, source_review=True)


def test_redirected_file_is_rejected(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.html"
    outside.write_text("outside", encoding="utf-8")
    try:
        os.symlink(outside, root / "link.html")
    except OSError:
        pytest.skip("Symbolic link creation unavailable")
    with pytest.raises(DocumentError):
        review_local_html(DocumentExtractor(root), "link.html")


def test_bounded_display_strips_directional_controls(tmp_path):
    (tmp_path / "long.html").write_text("<h1>safe\u202eevil</h1><p>" + "x" * 30_000 + "</p>", encoding="utf-8")
    result = review_local_html(DocumentExtractor(tmp_path), "long.html")
    assert len(result["text"]) == 20_000 and result["text_limited"]
    assert "\u202e" not in str(result)
