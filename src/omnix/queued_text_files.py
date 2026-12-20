"""Encrypted, session-bound queue attachments from explicitly supplied text."""
import base64
import hashlib
import hmac
import json
import re

from . import secrets
from .store import _LEARNING_SECRET_MARKERS

MAX_BYTES = 4000
MAX_BUNDLE_BYTES = 8000


def _metadata(value):
    if (not isinstance(value, dict) or set(value) != {"path", "sha256", "bytes"}
            or not isinstance(value["path"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.()-]{0,115}\.(?:txt|md|markdown)", value["path"], re.IGNORECASE)
            or _LEARNING_SECRET_MARKERS.search(value["path"])
            or not isinstance(value["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", value["sha256"])
            or type(value["bytes"]) is not int or not 1 <= value["bytes"] <= MAX_BYTES):
        raise ValueError("Invalid queued text file metadata.")
    return value


def public_text_attachment(value):
    if (not isinstance(value, dict) or set(value) != {"version", "file", "sealed"}
            or type(value["version"]) is not int or value["version"] != 3):
        raise ValueError("Invalid encrypted queued attachment.")
    file = _metadata(value["file"])
    sealed = value["sealed"]
    if (not isinstance(sealed, dict) or sealed.get("kind") not in {"dpapi", "aesgcm-v1"}
            or set(sealed) != ({"kind", "value"} if sealed["kind"] == "dpapi" else {"kind", "value", "nonce"})
            or any(not isinstance(part, str) or not 1 <= len(part) <= 16_000 for part in sealed.values())):
        raise ValueError("Invalid encrypted queued attachment.")
    return {"version": 3, "file": dict(file)}


def _text(value):
    if (not isinstance(value, str) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", value)
            or _LEARNING_SECRET_MARKERS.search(value)):
        raise ValueError("Queued text must contain no credentials or control characters.")
    try:
        data = value.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("Queued text must be valid UTF-8.") from exc
    if not 1 <= len(data) <= MAX_BYTES:
        raise ValueError("Queued text must contain 1 to 4000 UTF-8 bytes.")
    return data


def seal_text_attachment(session_id, supplied):
    if not isinstance(supplied, dict) or set(supplied) != {"name", "content", "sha256"}:
        raise ValueError("Invalid selected text file.")
    data = _text(supplied["content"])
    file = _metadata({"path": supplied["name"], "sha256": supplied["sha256"], "bytes": len(data)})
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), file["sha256"]):
        raise ValueError("Selected text file changed. Review it again.")
    payload = json.dumps({"session_id": session_id, "file": file, "content": supplied["content"]},
                         ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    protected = secrets._dpapi_protect(payload)
    if protected:
        sealed = {"kind": "dpapi", "value": base64.b64encode(protected).decode("ascii")}
    elif secrets._is_windows():
        raise RuntimeError("Windows could not protect the selected file.")
    else:
        sealed = secrets._protect_fallback(f"queued-file:{session_id}:{file['sha256']}", payload)
    attachment = {"version": 3, "file": file, "sealed": sealed}
    public_text_attachment(attachment)
    return attachment


def open_text_attachment(session_id, attachment):
    try:
        public = public_text_attachment(attachment)
        file, sealed = public["file"], attachment["sealed"]
        raw = base64.b64decode(sealed["value"], validate=True)
        if sealed["kind"] == "dpapi":
            payload = secrets._dpapi_unprotect(raw)
        else:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            payload = AESGCM(secrets._fallback_key()).decrypt(base64.b64decode(sealed["nonce"], validate=True), raw,
                secrets._secret_aad(f"queued-file:{session_id}:{file['sha256']}"))
        if payload is None:
            raise ValueError("Cannot decrypt.")
        decoded = json.loads(payload)
        if (not isinstance(decoded, dict) or set(decoded) != {"session_id", "file", "content"}
                or decoded["session_id"] != session_id or decoded["file"] != file):
            raise ValueError("Binding mismatch.")
        data = _text(decoded["content"])
        if len(data) != file["bytes"] or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), file["sha256"]):
            raise ValueError("Digest mismatch.")
        return {"path": file["path"], "content": decoded["content"]}
    except Exception as exc:
        raise ValueError("The queued text file could not be verified. Remove it and import a fresh copy.") from exc


def public_text_bundle(value):
    """Validate an ordered bundle of independently protected files."""
    if (not isinstance(value, dict) or set(value) != {"version", "files"}
            or type(value["version"]) is not int or value["version"] != 4
            or not isinstance(value["files"], list) or not 2 <= len(value["files"]) <= 3):
        raise ValueError("Invalid queued text file bundle.")
    files = [public_text_attachment(item) for item in value["files"]]
    metadata = [item["file"] for item in files]
    if (len({item["path"].casefold() for item in metadata}) != len(metadata)
            or sum(item["bytes"] for item in metadata) > MAX_BUNDLE_BYTES):
        raise ValueError("Queued text files must have distinct names and total at most 8000 bytes.")
    return {"version": 4, "files": metadata}


def seal_text_bundle(session_id, supplied):
    if not isinstance(supplied, list) or not 2 <= len(supplied) <= 3:
        raise ValueError("Select two or three queued text files.")
    # Validate all supplied content and aggregate bounds before protecting anything.
    metadata = []
    for item in supplied:
        if not isinstance(item, dict) or set(item) != {"name", "content", "sha256"}:
            raise ValueError("Invalid selected text file.")
        data = _text(item["content"])
        file = _metadata({"path": item["name"], "sha256": item["sha256"], "bytes": len(data)})
        if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), file["sha256"]):
            raise ValueError("Selected text file changed. Review it again.")
        metadata.append(file)
    if len({item["path"].casefold() for item in metadata}) != len(metadata) or sum(item["bytes"] for item in metadata) > MAX_BUNDLE_BYTES:
        raise ValueError("Queued text files must have distinct names and total at most 8000 bytes.")
    bundle = {"version": 4, "files": [seal_text_attachment(session_id, item) for item in supplied]}
    public_text_bundle(bundle)
    return bundle


def open_text_bundle(session_id, attachment):
    public_text_bundle(attachment)
    return {"files": [open_text_attachment(session_id, item) for item in attachment["files"]]}


def read_queued_text_file(store, session_id, ident):
    if not isinstance(ident, str) or not re.fullmatch(r"[a-f0-9-]{36}", ident):
        raise ValueError("Invalid queued attachment identifier.")
    with store._lock:
        row = store.db.execute("SELECT attachment_json,dispatch_state FROM session_message_queue WHERE session_id=? AND id=?",
                               (session_id, ident)).fetchone()
        if not row or row["dispatch_state"] not in {"pending", "review"} or not row["attachment_json"]:
            raise ValueError("The queued text file is unavailable for review.")
        attachment = json.loads(row["attachment_json"])
        if isinstance(attachment, dict) and attachment.get("version") == 4:
            return open_text_bundle(session_id, attachment)
        return open_text_attachment(session_id, attachment)
