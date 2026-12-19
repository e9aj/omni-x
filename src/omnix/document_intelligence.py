"""Contained local document extraction for Brain indexing."""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import base64
import binascii
import zipfile
from contextlib import nullcontext
from pathlib import Path
from defusedxml import ElementTree

from .brain import (
    VaultError,
    _open_posix_beneath,
    _reject_windows_devices,
    _require_private_regular_file,
    _windows_final_path,
    _windows_open_pinned_regular_file,
    _windows_pin_directories,
)

_DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".png", ".jpg", ".jpeg", ".json", ".zip"}
_SOURCE_REVIEW_EXTENSIONS = {".py"}
_MANIFEST_REVIEW_EXTENSIONS = {".toml"}
_HTML_REVIEW_EXTENSIONS = {".html", ".htm"}


class DocumentError(ValueError):
    pass


def local_ocr_prerequisites() -> dict[str, object]:
    """Detect optional local OCR prerequisites without importing or running them."""
    def installed(module: str) -> bool:
        try:
            return importlib.util.find_spec(module) is not None
        except (ImportError, ValueError, AttributeError):
            return False

    pillow = installed("PIL")
    pytesseract = installed("pytesseract")
    engine = shutil.which("tesseract") is not None
    status = ("detected" if pillow and pytesseract and engine else
              "missing_python_packages" if not pillow or not pytesseract else "missing_engine")
    return {"pillow": pillow, "pytesseract": pytesseract, "tesseract_executable": engine,
            "status": status, "manual_transcription": True}


class DocumentExtractor:
    def __init__(self, root: Path, *, allow_ocr: bool = False, audit=None):
        self.root = root.expanduser().resolve()
        self.allow_ocr, self.audit = allow_ocr, audit

    def _path(self, path: str, *, source_review: bool = False, manifest_review: bool = False,
              html_review: bool = False) -> Path:
        if sum((source_review, manifest_review, html_review)) > 1:
            raise DocumentError("document review type is ambiguous")
        if not isinstance(path, str) or not path.strip() or len(path) > 400 or "\x00" in path:
            raise DocumentError("document path is invalid")
        portable = path.replace("\\", "/")
        relative = Path(portable)
        if relative.is_absolute() or ".." in relative.parts:
            raise DocumentError("document path escapes workspace")
        candidate = self.root / relative
        if not candidate.is_relative_to(self.root):
            raise DocumentError("document path escapes workspace")
        allowed_extensions = (_HTML_REVIEW_EXTENSIONS if html_review else _MANIFEST_REVIEW_EXTENSIONS if manifest_review else
                              _SOURCE_REVIEW_EXTENSIONS if source_review else _DOCUMENT_EXTENSIONS)
        if candidate.suffix.lower() not in allowed_extensions:
            raise DocumentError("unsupported document type")
        return candidate

    def read_bytes(self, path: str, *, max_bytes: int = 25_000_000,
                   source_review: bool = False, manifest_review: bool = False, html_review: bool = False) -> bytes:
        """Read a workspace file through a verified handle beneath the workspace root."""
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= 25_000_000:
            raise DocumentError("document size limit is invalid")
        candidate = self._path(path, source_review=source_review, manifest_review=manifest_review, html_review=html_review)
        if os.name == "nt":
            _reject_windows_devices(candidate)
            pinned = _windows_pin_directories(self.root, candidate.parent)
        else:
            pinned = nullcontext()
        try:
            with pinned:
                fd = _windows_open_pinned_regular_file(candidate) if os.name == "nt" else _open_posix_beneath(candidate, self.root)
                with os.fdopen(fd, "rb") as source:
                    _require_private_regular_file(source.fileno())
                    if os.name == "nt":
                        opened = _windows_final_path(source)
                        if opened != candidate or not opened.is_relative_to(self.root):
                            raise DocumentError("document is outside the workspace")
                    if os.fstat(source.fileno()).st_size > max_bytes:
                        raise DocumentError("document is missing or exceeds the 25 MB limit")
                    raw = source.read(max_bytes + 1)
        except DocumentError:
            raise
        except (OSError, VaultError) as exc:
            raise DocumentError("document is missing, redirected or unavailable") from exc
        if len(raw) > max_bytes:
            raise DocumentError("document is missing or exceeds the 25 MB limit")
        return raw

    def read_source_text(self, path: str, *, max_bytes: int = 2_000_000) -> str:
        """Read one explicitly selected Python source file without following redirects."""
        raw = self.read_bytes(path, max_bytes=max_bytes, source_review=True)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentError("source file is not UTF-8") from exc

    def extract(self, path: str) -> dict[str, object]:
        candidate = self._path(path)
        suffix = candidate.suffix.lower()
        if suffix in {".json", ".zip"}:
            raise DocumentError("JSON and ZIP are supported only by the selective conversation importer")
        raw = self.read_bytes(path)
        truncated = False
        if suffix in {".txt", ".md"}:
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise DocumentError("text document is not UTF-8") from exc
            pages = 1
        elif suffix in {".png", ".jpg", ".jpeg"}:
            if not self.allow_ocr:
                raise DocumentError("OCR is disabled; enable it explicitly for this local image")
            text = self._ocr(raw)
            pages = 1
        elif suffix == ".docx":
            text = self._docx(raw)
            pages = 1
        else:
            if importlib.util.find_spec("pypdf") is None:
                raise DocumentError("pypdf is not installed")
            from pypdf import PdfReader
            try:
                reader = PdfReader(io.BytesIO(raw), strict=True)
                pages = len(reader.pages)
                if pages > 1000:
                    raise DocumentError("PDF exceeds the 1000-page limit")
                # Bound the accumulated result before joining it. Joining all
                # 1,000 page slices could otherwise allocate almost 1 GB
                # before the final 10 MB response limit was applied.
                chunks = []
                remaining = 10_000_000
                for page in reader.pages:
                    if remaining <= 0:
                        truncated = True
                        break
                    page_text = page.extract_text() or ""
                    separator = "\n\n" if chunks else ""
                    available = max(0, remaining - len(separator))
                    clipped = page_text[:min(1_000_000, available)]
                    chunks.append(separator + clipped)
                    remaining -= len(separator) + len(clipped)
                    truncated = truncated or len(page_text) > len(clipped)
                text = "".join(chunks)
            except DocumentError:
                raise
            except Exception as exc:
                raise DocumentError("PDF extraction failed") from exc
        if self.audit:
            self.audit("document_extracted", candidate.suffix.lower())
        return {"path": path, "type": suffix[1:], "pages": pages, "text": text[:10_000_000], "characters": len(text), "truncated": truncated or len(text) > 10_000_000}

    def _ocr(self, raw: bytes) -> str:
        try:
            from PIL import Image  # type: ignore[import-not-found]
            import pytesseract  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DocumentError("local OCR requires Pillow and pytesseract") from exc
        try:
            with Image.open(io.BytesIO(raw)) as image:
                width, height = image.size
                if width < 1 or height < 1 or width * height > 20_000_000:
                    raise DocumentError("image exceeds the OCR pixel limit")
                image.load()
                text = pytesseract.image_to_string(image, timeout=30)
        except DocumentError:
            raise
        except Exception as exc:
            raise DocumentError("local OCR failed") from exc
        if self.audit:
            self.audit("document_ocr", "image")
        return text[:5_000_000]


    def _docx(self, raw: bytes) -> str:
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                entries = archive.infolist()
                if len(entries) > 1000 or sum(item.file_size for item in entries) > 25_000_000:
                    raise DocumentError("DOCX archive exceeds safe extraction limits")
                if any(item.file_size > 10_000_000 for item in entries):
                    raise DocumentError("DOCX entry exceeds the 10 MB limit")
                xml = archive.read("word/document.xml")
            root = ElementTree.fromstring(xml)
        except DocumentError:
            raise
        except (KeyError, OSError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
            raise DocumentError("DOCX document is invalid") from exc
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = []
        for paragraph in root.iter(namespace + "p"):
            paragraphs.append("".join(node.text or "" for node in paragraph.iter(namespace + "t")))
        return "\n".join(item for item in paragraphs if item)


def review_clipboard_png(encoded: object) -> dict[str, object]:
    """OCR one explicitly supplied PNG locally, without writing or retaining it."""
    if not isinstance(encoded, str) or not 1 <= len(encoded) <= 950_000:
        raise DocumentError("clipboard image exceeds the local review limit")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise DocumentError("clipboard image data is invalid") from exc
    if len(raw) > 700_000 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise DocumentError("clipboard review requires a PNG image up to 700 KB")
    text = DocumentExtractor(Path.cwd(), allow_ocr=True)._ocr(raw)
    return {"text": text[:20_000], "characters": len(text), "truncated": len(text) > 20_000}
