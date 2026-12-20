"""Explicit, bounded review of alternate visible ChatGPT export branches."""
from __future__ import annotations

import hashlib
import re

from .conversation_migration import (
    ConversationImportError, _conversation_source_note, _conversations, _load_export, _parse_conversation,
    _require_reviewed_content,
)

MAX_LEAVES = 16


def _branches(extractor, path: str, conversation_id: str, source_sha256: str) -> list[dict]:
    if (not isinstance(path, str) or not 1 <= len(path) <= 400
            or not isinstance(source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha256)
            or not isinstance(conversation_id, str) or len(conversation_id) > 220):
        raise ConversationImportError("Invalid branch review selection.")
    match = re.fullmatch(r".+@(\d{1,5})", conversation_id)
    payload, digest = _load_export(extractor, path)
    rows = _conversations(payload)
    index = int(match.group(1)) if match else -1
    if digest != source_sha256 or not 0 <= index < len(rows):
        raise ConversationImportError("Export changed or selection is unavailable.")
    row = rows[index]
    if not isinstance(row, dict) or "chat_messages" in row:
        raise ConversationImportError("Alternate review requires a ChatGPT message tree.")
    mapping, active = row.get("mapping"), row.get("current_node")
    if (not isinstance(mapping, dict) or not 1 <= len(mapping) <= 100_000
            or not isinstance(active, str) or active not in mapping):
        raise ConversationImportError("A valid active branch is required.")
    selected = _parse_conversation(row, index)
    if selected is None or selected.id != conversation_id:
        raise ConversationImportError("Selected conversation is unavailable.")

    parents = {}
    for node_id, node in mapping.items():
        if (not isinstance(node_id, str) or not 1 <= len(node_id) <= 512 or not isinstance(node, dict)
                or "parent" not in node):
            raise ConversationImportError("Invalid message tree.")
        parent = node["parent"]
        if parent is not None and (not isinstance(parent, str) or parent not in mapping):
            raise ConversationImportError("Invalid message tree.")
        parents[node_id] = parent
    roots = [node for node, parent in parents.items() if parent is None]
    if len(roots) != 1:
        raise ConversationImportError("Invalid message tree.")
    # Reject disconnected cycles, including cycles outside the active branch.
    resolved = {roots[0]}
    for node_id in parents:
        trail = set()
        cursor = node_id
        while cursor not in resolved:
            if cursor in trail or cursor is None:
                raise ConversationImportError("Invalid message tree.")
            trail.add(cursor)
            cursor = parents[cursor]
        resolved.update(trail)
    leaves = sorted(set(parents) - {parent for parent in parents.values() if parent is not None})
    if active not in leaves:
        raise ConversationImportError("The active branch must end at a terminal message.")
    if len(leaves) > MAX_LEAVES:
        raise ConversationImportError("This message tree exceeds the alternate-branch limit.")
    seen = {hashlib.sha256(selected.content.encode("utf-8")).hexdigest()}
    options = []
    for leaf in leaves:
        if leaf == active:
            continue
        parsed = _parse_conversation({**row, "current_node": leaf}, index)
        if parsed is None:
            continue
        parent = parents[leaf]
        previous = _parse_conversation({**row, "current_node": parent}, index) if parent is not None else None
        if previous is not None and previous.content == parsed.content:
            # A hidden or internal terminal node must not create a selectable
            # branch merely because its visible prefix differs from the active one.
            continue
        visible_hash = hashlib.sha256(parsed.content.encode("utf-8")).hexdigest()
        if visible_hash in seen:
            continue
        seen.add(visible_hash)
        branch_id = hashlib.sha256((digest + "\0" + conversation_id + "\0" + leaf).encode("utf-8")).hexdigest()
        content = (parsed.content + f"\n\nAlternate visible branch selection: `{branch_id}`.\n"
                   + _conversation_source_note(path, digest))
        options.append({"branch_id": branch_id, "message_count": parsed.message_count,
                        "import_truncated": parsed.import_truncated, "content": content})
    return options


def review_migration_branches(extractor, body: dict) -> dict:
    common = {"action", "path", "conversation_id", "source_sha256"}
    if not isinstance(body, dict) or body.get("action") not in ("list", "preview"):
        raise ConversationImportError("Invalid branch review request.")
    expected = common if body["action"] == "list" else common | {"branch_id"}
    if set(body) != expected:
        raise ConversationImportError("Invalid branch review request.")
    if body["action"] == "preview" and (not isinstance(body["branch_id"], str)
                                       or not re.fullmatch(r"[a-f0-9]{64}", body["branch_id"])):
        raise ConversationImportError("Invalid branch selection.")
    options = _branches(extractor, body["path"], body["conversation_id"], body["source_sha256"])
    if body["action"] == "list":
        return {"source_sha256": body["source_sha256"], "conversation_id": body["conversation_id"],
                "branches": [{key: option[key] for key in ("branch_id", "message_count", "import_truncated")}
                             for option in options]}
    option = next((item for item in options if item["branch_id"] == body["branch_id"]), None)
    if option is None:
        raise ConversationImportError("Selected branch is no longer available.")
    return {"source_sha256": body["source_sha256"], "conversation_id": body["conversation_id"],
            **option, "content_sha256": hashlib.sha256(option["content"].encode("utf-8")).hexdigest()}


def import_migration_branch(extractor, vault, body: dict) -> dict:
    """Create a new note only from the exact reviewed branch of an unchanged export."""
    required = {"path", "conversation_id", "source_sha256", "branch_id", "content_sha256", "destination"}
    if (not isinstance(body, dict) or set(body) != required or not isinstance(body["destination"], str)
            or not 1 <= len(body["destination"]) <= 400):
        raise ConversationImportError("Invalid branch import request.")
    preview = review_migration_branches(extractor, {
        "action": "preview", **{key: body[key] for key in ("path", "conversation_id", "source_sha256", "branch_id")},
    })
    _require_reviewed_content(preview["content"], body["content_sha256"])
    target = vault() if callable(vault) else vault
    saved = target.create(body["destination"], preview["content"])
    return {"path": saved, "source_sha256": preview["source_sha256"], "note_sha256": preview["content_sha256"],
            "size": len(preview["content"].encode("utf-8"))}
