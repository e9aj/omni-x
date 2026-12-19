from pathlib import Path
import base64
import sys
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from omnix.document_intelligence import DocumentError, DocumentExtractor, local_ocr_prerequisites, review_clipboard_png


def test_extracts_text_and_docx_without_leaving_workspace(tmp_path: Path):
    (tmp_path / "note.txt").write_text("local document", encoding="utf-8")
    result = DocumentExtractor(tmp_path).extract("note.txt")
    assert result["text"] == "local document"
    document_xml = """<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body><w:p><w:r><w:t>DOCX text</w:t></w:r></w:p></w:body></w:document>"""
    with ZipFile(tmp_path / "note.docx", "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document_xml)
    assert DocumentExtractor(tmp_path).extract("note.docx")["text"] == "DOCX text"
    with pytest.raises(DocumentError):
        DocumentExtractor(tmp_path).extract("../outside.pdf")


def test_pdf_extraction_uses_local_pypdf(tmp_path: Path):
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with (tmp_path / "blank.pdf").open("wb") as handle:
        writer.write(handle)
    result = DocumentExtractor(tmp_path).extract("blank.pdf")
    assert result["type"] == "pdf"
    assert result["pages"] == 1


def test_pdf_stops_accumulating_when_response_limit_reached(tmp_path: Path, monkeypatch):
    import pypdf
    calls = []
    class Page:
        def extract_text(self):
            calls.append(1)
            return "x" * 1_000_000
    class Reader:
        def __init__(self, *_args, **_kwargs):
            self.pages = [Page() for _ in range(30)]
    monkeypatch.setattr(pypdf, "PdfReader", Reader)
    (tmp_path / "many.pdf").write_bytes(b"fixture")
    result = DocumentExtractor(tmp_path).extract("many.pdf")
    assert len(result["text"]) <= 10_000_000
    assert result["truncated"] is True
    assert len(calls) < 30


def test_pdf_page_limit_rejects_before_extracting_pages(tmp_path: Path, monkeypatch):
    import pypdf

    class Page:
        def extract_text(self):
            raise AssertionError("page text must not be extracted after the document page limit")

    class Reader:
        def __init__(self, *_args, **_kwargs):
            self.pages = [Page() for _ in range(1001)]

    monkeypatch.setattr(pypdf, "PdfReader", Reader)
    (tmp_path / "too-many-pages.pdf").write_bytes(b"synthetic fixture")
    with pytest.raises(DocumentError, match="1000-page limit"):
        DocumentExtractor(tmp_path).extract("too-many-pages.pdf")


def test_docx_archive_limits_reject_zip_bomb_shape(tmp_path: Path):
    with ZipFile(tmp_path / "large.docx", "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "x" * 10_000_001)
    with pytest.raises(DocumentError, match="entry exceeds"):
        DocumentExtractor(tmp_path).extract("large.docx")


def test_ocr_is_disabled_by_default_for_images(tmp_path: Path):
    (tmp_path / "scan.png").write_bytes(b"not-an-image")
    with pytest.raises(DocumentError, match="OCR is disabled"):
        DocumentExtractor(tmp_path).extract("scan.png")


def test_local_ocr_prerequisite_check_is_read_only_and_does_not_claim_execution(monkeypatch):
    from omnix import document_intelligence
    looked_up = []
    available = {"PIL", "pytesseract"}
    monkeypatch.setattr(document_intelligence.importlib.util, "find_spec",
                        lambda name: looked_up.append(name) or (object() if name in available else None))
    monkeypatch.setattr(document_intelligence.shutil, "which", lambda name: None)
    missing_engine = local_ocr_prerequisites()
    assert missing_engine == {"pillow": True, "pytesseract": True, "tesseract_executable": False,
                              "status": "missing_engine", "manual_transcription": True}
    assert looked_up == ["PIL", "pytesseract"]
    monkeypatch.setattr(document_intelligence.shutil, "which", lambda name: "synthetic-present" if name == "tesseract" else None)
    assert local_ocr_prerequisites()["status"] == "detected"
    available.clear()
    assert local_ocr_prerequisites()["status"] == "missing_python_packages"


def test_explicit_clipboard_png_review_is_bounded_and_does_not_store_image(monkeypatch, tmp_path: Path):
    synthetic_png = b"\x89PNG\r\n\x1a\nsynthetic-local-only-image"
    observed = []
    monkeypatch.setattr(DocumentExtractor, "_ocr", lambda self, raw: observed.append(raw) or "Synthetic visible text")
    result = review_clipboard_png(base64.b64encode(synthetic_png).decode("ascii"))
    assert result == {"text": "Synthetic visible text", "characters": 22, "truncated": False}
    assert observed == [synthetic_png]
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(DocumentError, match="PNG image"):
        review_clipboard_png(base64.b64encode(b"not an image").decode("ascii"))
    with pytest.raises(DocumentError, match="local review limit"):
        review_clipboard_png("A" * 950_001)


def test_local_ocr_audits_only_image_type(monkeypatch, tmp_path: Path):
    class ImageFixture:
        size = (10, 10)
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def load(self): return None
    monkeypatch.setitem(sys.modules, "PIL", SimpleNamespace(Image=SimpleNamespace(open=lambda _raw: ImageFixture())))
    monkeypatch.setitem(sys.modules, "pytesseract", SimpleNamespace(image_to_string=lambda _image, timeout: "Synthetic words"))
    events = []
    assert DocumentExtractor(tmp_path, allow_ocr=True, audit=lambda *item: events.append(item))._ocr(b"synthetic") == "Synthetic words"
    assert events == [("document_ocr", "image")]


def test_document_reader_rejects_redirects_and_hardlinks(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("private outside file", encoding="utf-8")
    try:
        (workspace / "redirect.txt").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    extractor = DocumentExtractor(workspace)
    with pytest.raises(DocumentError):
        extractor.read_bytes("redirect.txt")
    hardlink = workspace / "linked.txt"
    try:
        hardlink.hardlink_to(outside)
    except OSError:
        pytest.skip("hardlink creation is unavailable")
    with pytest.raises(DocumentError, match="missing, redirected or unavailable"):
        extractor.read_bytes("linked.txt")


def test_document_reader_rejects_traversal_and_non_json_suffixes(tmp_path: Path):
    with pytest.raises(DocumentError, match="escapes workspace"):
        DocumentExtractor(tmp_path).read_bytes("../outside.json")
    with pytest.raises(DocumentError, match="unsupported document type"):
        DocumentExtractor(tmp_path).read_bytes("unsupported.exe")
