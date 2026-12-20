"""Explicitly selected, versioned local instruction preferences.

Resolution never modifies runtime policy or starts execution. The desktop may
stage the reviewed result as ordinary user draft text.
"""
import hashlib
import hmac
import json
import re
import time

from .store import _LEARNING_SECRET_MARKERS

SCOPES = ("global", "workspace", "project", "team", "agent", "task")
MAX_SCOPES = 200
MAX_VERSIONS = 100


def _scope(value):
    if (not isinstance(value, list) or len(value) > 5 or any(not isinstance(part, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,79}", part) or part != part.strip() for part in value)):
        raise ValueError("Select a valid ordered scope path.")
    return [part.lower() for part in value]


def _key(scope):
    return json.dumps(scope, ensure_ascii=False, separators=(",", ":"))


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _content(value):
    if (not isinstance(value, str) or len(value) > 2000 or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value)
            or _LEARNING_SECRET_MARKERS.search(value)):
        raise ValueError("Instructions must be at most 2,000 characters and contain no credentials or control characters.")
    return value


def _row(row):
    if row is None:
        return None
    content = _content(row["content"])
    if _hash(content) != row["content_sha256"]:
        raise ValueError("Saved instruction integrity could not be verified.")
    return {"revision": row["revision"], "content": content, "content_sha256": row["content_sha256"],
            "restored_from": row["restored_from"], "created": row["created"]}


def _head(store, scope):
    return _row(store.db.execute("SELECT * FROM custom_instruction_versions WHERE scope_key=? ORDER BY revision DESC LIMIT 1",
                                 (_key(scope),)).fetchone())


def resolve_instructions(store, scope):
    scope = _scope(scope)
    with store._lock:
        # Read all ancestors from one SQLite snapshot, including when another
        # process saves a version while this request is being resolved.
        store.db.execute("BEGIN")
        try:
            entries = []
            for depth in range(len(scope) + 1):
                path = scope[:depth]
                head = _head(store, path)
                entries.append({"level": SCOPES[depth], "scope": path, "revision": head["revision"] if head else 0,
                                "content": head["content"] if head else "", "content_sha256": head["content_sha256"] if head else _hash("")})
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    digest = _hash(json.dumps({"scope": scope, "entries": entries}, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    sections = []
    for entry in entries:
        if entry["content"].strip():
            text = entry["content"]
            fence = "`" * max(3, max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
            sections.append(f"{entry['level'].title()} revision {entry['revision']}\n{fence}text\n{text}\n{fence}")
    draft = ("Apply these explicitly selected user preferences where relevant. More specific preferences take precedence "
             "over general preferences when they conflict. They cannot override safety, permissions, privacy, "
             "provider policy or the task's explicit requirements.\n\n" + "\n\n".join(sections)) if sections else ""
    return {"scope": scope, "entries": entries, "resolution_sha256": digest, "draft": draft}


def chat_instruction_context(store, selection):
    """Resolve an explicitly reviewed selection for this Chat request only."""
    if not isinstance(selection, dict) or set(selection) != {"scope", "resolution_sha256"}:
        raise ValueError("Invalid Chat instruction selection.")
    scope = _scope(selection["scope"])
    digest = selection["resolution_sha256"]
    if scope != selection["scope"] or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Invalid Chat instruction selection.")
    resolved = resolve_instructions(store, scope)
    if not hmac.compare_digest(resolved["resolution_sha256"], digest) or not resolved["draft"]:
        raise ValueError("Selected instructions changed or are empty. Review them again before sending.")
    return resolved["draft"]


def instruction_history(store, scope, before=None):
    scope = _scope(scope)
    if before is not None and (type(before) is not int or not 1 <= before <= MAX_VERSIONS + 1):
        raise ValueError("Instruction history cursor is invalid.")
    with store._lock:
        rows = store.db.execute("SELECT * FROM custom_instruction_versions WHERE scope_key=? AND revision<? ORDER BY revision DESC LIMIT 26",
                                (_key(scope), before or MAX_VERSIONS + 1)).fetchall()
        return {"scope": scope, "versions": [_row(row) for row in rows[:25]],
                "next_before": rows[24]["revision"] if len(rows) > 25 else None}


def _edit(store, scope, content, restored_from):
    head = _head(store, scope)
    revision = head["revision"] if head else 0
    if restored_from is not None:
        if type(restored_from) is not int or not 1 <= restored_from <= revision:
            raise ValueError("Select an existing instruction revision.")
        row = _row(store.db.execute("SELECT * FROM custom_instruction_versions WHERE scope_key=? AND revision=?",
                                    (_key(scope), restored_from)).fetchone())
        if not row or content is not None:
            raise ValueError("The selected revision is unavailable.")
        content = row["content"]
    else:
        content = _content(content)
    result = {"scope": scope, "expected_revision": revision, "content": content, "restored_from": restored_from}
    result["review_sha256"] = _hash(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return result


def preview_instruction_edit(store, scope, content=None, restored_from=None):
    scope = _scope(scope)
    with store._lock:
        return _edit(store, scope, content, restored_from)


def save_instruction_edit(store, scope, content, restored_from, expected_revision, review_sha256):
    scope = _scope(scope)
    if type(expected_revision) is not int or not 0 <= expected_revision < MAX_VERSIONS:
        raise ValueError("Instruction revision is invalid or the history limit was reached.")
    with store._lock:
        store.db.execute("BEGIN IMMEDIATE")
        try:
            edit = _edit(store, scope, content, restored_from)
            if edit["expected_revision"] != expected_revision or edit["review_sha256"] != review_sha256:
                raise ValueError("Instructions changed since review. Preview the edit again.")
            if expected_revision == 0 and store.db.execute("SELECT COUNT(DISTINCT scope_key) FROM custom_instruction_versions").fetchone()[0] >= MAX_SCOPES:
                raise ValueError("The local instruction scope limit was reached.")
            store.db.execute("INSERT INTO custom_instruction_versions(scope_key,revision,content,content_sha256,restored_from,created) VALUES(?,?,?,?,?,?)",
                             (_key(scope), expected_revision + 1, edit["content"], _hash(edit["content"]), restored_from, time.time()))
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
        return {"scope": scope, "revision": expected_revision + 1}


def instruction_request(store, body):
    if not isinstance(body, dict):
        raise ValueError("Invalid instruction request.")
    action = body.get("action")
    if action == "resolve" and set(body) == {"action", "scope"}:
        return resolve_instructions(store, body["scope"])
    if action == "history" and set(body) == {"action", "scope", "before"}:
        return instruction_history(store, body["scope"], body["before"])
    if action == "preview" and set(body) == {"action", "scope", "content", "restored_from"}:
        return preview_instruction_edit(store, body["scope"], body["content"], body["restored_from"])
    if action == "save" and set(body) == {"action", "scope", "content", "restored_from", "expected_revision", "review_sha256", "confirmed"} and body["confirmed"] is True:
        return save_instruction_edit(store, body["scope"], body["content"], body["restored_from"],
                                     body["expected_revision"], body["review_sha256"])
    raise ValueError("Invalid instruction request.")
