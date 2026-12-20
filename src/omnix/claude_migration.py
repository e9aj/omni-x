"""Conservative adapter for the observed Claude conversations.json subset.

Claude does not publish a stable export schema. Ambiguous message trees and
unknown content blocks are never flattened into a visible conversation.
"""
from __future__ import annotations

from .migration_media import recognised_media_blocks

_ZERO_ID = "00000000-0000-0000-0000-000000000000"


def claude_conversation(item: dict) -> dict | None:
    messages = item.get("chat_messages")
    if (not isinstance(messages, list) or not messages or len(messages) > 100_000
            or "mapping" in item or not isinstance(item.get("uuid"), str)
            or not item["uuid"].strip()):
        return None
    if any(not isinstance(message, dict) for message in messages):
        return None
    has_parent = ["parent_message_uuid" in message for message in messages]
    if not all(has_parent):
        # Without a complete parent chain we cannot prove a single visible branch.
        return None
    by_id = {}
    children = {}
    for message in messages:
        ident, parent = message.get("uuid"), message.get("parent_message_uuid")
        if not isinstance(ident, str) or not ident or ident == _ZERO_ID or ident in by_id:
            return None
        if parent == _ZERO_ID:
            parent = None
        if parent is not None and (not isinstance(parent, str) or not parent):
            return None
        if parent in children:
            return None
        by_id[ident] = message
        children[parent] = ident
    cursor = children.get(None)
    ordered = []
    seen = set()
    while cursor is not None and cursor in by_id and cursor not in seen:
        seen.add(cursor)
        ordered.append(by_id[cursor])
        cursor = children.get(cursor)
    if len(ordered) != len(messages) or cursor is not None:
        return None

    mapping = {}
    previous = None
    for index, message in enumerate(ordered):
        ident = str(index)
        sender = message.get("sender")
        visible = (sender in ("human", "assistant")
                   and message.get("is_hidden", False) is False
                   and message.get("is_visually_hidden_from_conversation", False) is False)
        content = message.get("content")
        text = ""
        if visible and isinstance(content, list):
            text = "\n".join(block["text"] for block in content
                             if isinstance(block, dict) and block.get("type") == "text"
                             and block.get("is_hidden", False) is False
                             and block.get("is_visually_hidden_from_conversation", False) is False
                             and isinstance(block.get("text"), str))
        elif visible and content is None and isinstance(message.get("text"), str):
            text = message["text"]
        mapping[ident] = {"parent": previous, "_omnix_omitted_media": recognised_media_blocks(content) if visible else 0, "message": {
            "author": {"role": "user" if sender == "human" else "assistant"},
            "content": {"parts": [text]},
        } if text else None}
        previous = ident
    return {"id": item["uuid"], "title": item.get("name"), "mapping": mapping,
            "current_node": previous}
