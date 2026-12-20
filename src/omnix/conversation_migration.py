"""Local, selective import of supported AI conversation exports."""

from __future__ import annotations

import hashlib
import json
import math
import re
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath

from .document_intelligence import DocumentError, DocumentExtractor
from .claude_migration import claude_conversation
from .migration_media import recognised_media_blocks

MAX_EXPORT_BYTES = 25_000_000
MAX_CONVERSATIONS = 10_000
MAX_LISTED_CONVERSATIONS = 200
MAX_SEARCHED_CONVERSATIONS = 50
MAX_MESSAGES_PER_CONVERSATION = 100
MAX_IMPORTED_CHARACTERS = 100_000
MAX_MARKDOWN_IMPORT_BYTES = 5_000_000


class ConversationImportError(DocumentError):
    pass


@dataclass(frozen=True)
class ImportedConversation:
    id: str
    title: str
    preview: str
    message_count: int
    content: str
    preview_truncated: bool
    import_truncated: bool
    visible_match: bool = False
    omitted_media_blocks: int = 0


def _full_message_text(message: dict) -> str:
    content = message.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return ""
    # Preserve indentation and trailing whitespace in visible source text.
    # Whitespace-only parts carry no visible conversation content.
    return "\n".join(part for part in parts if isinstance(part, str) and part.strip())


def _message_text(message: dict) -> tuple[str, bool]:
    text = _full_message_text(message)
    return text[:20_000], len(text) > 20_000


def _conversations(payload: object) -> list[object]:
    if isinstance(payload, dict):
        payload = payload.get("conversations")
    if not isinstance(payload, list) or len(payload) > MAX_CONVERSATIONS:
        raise ConversationImportError("export must contain a bounded conversations array")
    # Keep raw positions: selection IDs and generated batch filenames refer to
    # the owner's original export rows, including unsupported malformed rows.
    return payload


def _conversation_title(item: dict, index: int) -> str:
    title = item.get("name") if "chat_messages" in item else item.get("title")
    return " ".join(title.split())[:200] if isinstance(title, str) and title.strip() else f"Imported conversation {index + 1}"


def _literal_message(text: str) -> str:
    """Keep export-authored Markdown from impersonating role/provenance structure."""
    backticks = max((len(run) for run in re.findall(r"`+", text)), default=0)
    tildes = max((len(run) for run in re.findall(r"~+", text)), default=0)
    marker = "`" if backticks <= tildes else "~"
    width = max(3, min(backticks, tildes) + 1)
    fence = marker * width
    return f"{fence}text\n{text}\n{fence}"


def _parse_conversation(item: object, index: int, *, contains_visible: str | None = None,
                        exclusions: list[str] | None = None,
                        visible_window: dict | None = None,
                        full_visible: list | None = None) -> ImportedConversation | None:
    def excluded(reason: str) -> None:
        # Optional fixed categories for the read-only coverage view. Never include source text.
        if exclusions is not None:
            exclusions.append(reason)
        return None

    if not isinstance(item, dict):
        return excluded("invalid_row")
    source_name = "ChatGPT"
    if "chat_messages" in item:
        item = claude_conversation(item)
        if item is None:
            return excluded("unsupported_structure")
        source_name = "Claude"
    title = _conversation_title(item, index)
    raw_id = item.get("id")
    base_id = raw_id.strip()[:180] if isinstance(raw_id, str) and raw_id.strip() else "row"
    ident = f"{base_id}@{index}"
    mapping = item.get("mapping")
    if not isinstance(mapping, dict) or len(mapping) > 100_000:
        return excluded("unsupported_structure")
    active_branch = "current_node" in item
    if active_branch:
        cursor = item["current_node"]
        if not isinstance(cursor, str) or not cursor or cursor not in mapping:
            return excluded("ambiguous_branch")
        chain = []
        visited = set()
        while cursor is not None:
            if cursor in visited or cursor not in mapping:
                return excluded("ambiguous_branch")
            visited.add(cursor)
            node = mapping[cursor]
            if not isinstance(node, dict):
                return excluded("ambiguous_branch")
            chain.append(node)
            parent = node.get("parent")
            if parent is not None and (not isinstance(parent, str) or not parent):
                return excluded("ambiguous_branch")
            cursor = parent
        nodes = reversed(chain)
    else:
        # Older exports without an active-node pointer retain the bounded
        # timestamp ordering used by the original selective importer. A tree
        # without its active pointer has no unambiguous visible conversation.
        if any(isinstance(node, dict) and "parent" in node for node in mapping.values()):
            return excluded("ambiguous_branch")
        nodes = mapping.values()
    candidates: list[tuple[float, int, str, str, bool]] = []
    fragment = visible_window.get("fragment") if visible_window is not None else None
    fragment_messages = {} if fragment is not None else None
    full_messages = {} if full_visible is not None else None
    full_characters = 0
    omitted_media_blocks = 0
    for order, node in enumerate(nodes):
        if source_name == "Claude" and isinstance(node, dict):
            # The adapter records only recognised, visible media counts. A
            # media-only message has no text message but still needs a warning.
            omitted_media_blocks += node.get("_omnix_omitted_media", 0)
        message = node.get("message") if isinstance(node, dict) else None
        if not isinstance(message, dict):
            continue
        author = message.get("author")
        role = author.get("role") if isinstance(author, dict) else None
        if not isinstance(role, str) or role not in {"user", "assistant"}:
            continue
        metadata = message.get("metadata")
        channel = metadata.get("channel") if isinstance(metadata, dict) else None
        message_type = metadata.get("message_type") if isinstance(metadata, dict) else None
        visually_hidden = metadata.get("is_visually_hidden_from_conversation") if isinstance(metadata, dict) else None
        recipient = message.get("recipient")
        normalised_channel = channel.strip().casefold() if isinstance(channel, str) else None
        normalised_type = message_type.strip().casefold() if isinstance(message_type, str) else None
        if (metadata is not None and not isinstance(metadata, dict)
                or visually_hidden is not None and visually_hidden is not False
                or channel is not None and not isinstance(channel, str)
                or message_type is not None and not isinstance(message_type, str)
                # Export channel names are untrusted. Only the known user-visible
                # final channel is safe to copy; new/internal channels stay out.
                or channel is not None and normalised_channel != "final"
                or normalised_type in {"analysis", "code", "execution_output"}):
            continue
        if recipient is not None and (not isinstance(recipient, str) or recipient not in {"all", ""}):
            continue
        content = message.get("content")
        # Hidden flags may appear on the message or its content, not only in
        # metadata. An ambiguous value is not evidence that text was visible.
        if (message.get("is_hidden", False) is not False
                or message.get("is_visually_hidden_from_conversation", False) is not False
                or isinstance(content, dict) and (content.get("is_hidden", False) is not False
                    or content.get("is_visually_hidden_from_conversation", False) is not False)):
            continue
        if source_name == "ChatGPT":
            parts = content.get("parts") if isinstance(content, dict) else None
            omitted_media_blocks += recognised_media_blocks(parts if isinstance(parts, list) else [content])
        text, message_truncated = _message_text(message)
        if not text:
            continue
        try:
            created = float(message.get("create_time") or 0)
        except (TypeError, ValueError, OverflowError):
            created = 0
        if not math.isfinite(created):
            created = 0
        candidates.append((created, order, role, text, message_truncated))
        if full_messages is not None:
            full = _full_message_text(message)
            full_characters += len(full)
            if len(candidates) > 1000 or full_characters > 500_000:
                raise ConversationImportError("conversation exceeds the complete multipart review limit")
            try:
                full.encode("utf-8", errors="strict")
            except UnicodeError:
                raise ConversationImportError("conversation contains invalid text") from None
            full_messages[order] = full
        if fragment_messages is not None:
            fragment_messages[order] = message
    if not active_branch:
        candidates.sort(key=lambda entry: (entry[0], entry[1]))
    if full_visible is not None:
        full_visible.extend((role, full_messages[order]) for _, order, role, _, _ in candidates)
    if visible_window is not None:
        offset = visible_window["offset"]
        visible_window["total"] = len(candidates)
        visible_window["messages"] = [
            {"role": role, "text": text, "truncated": truncated}
            for _, _, role, text, truncated in candidates[offset:offset + 4]
        ]
        if fragment is not None and fragment_messages is not None:
            index, start = fragment["index"], fragment["offset"]
            if index < len(candidates) and candidates[index][4]:
                _, order, role, _, _ = candidates[index]
                # This is the same visibility-filtered message as the ordinary
                # reader. Normalise line endings before indexing Unicode scalars.
                full = _full_message_text(fragment_messages[order]).replace("\r\n", "\n").replace("\r", "\n")
                full.encode("utf-8", errors="strict")
                if start < len(full):
                    end = min(start + 8000, len(full))
                    visible_window["fragment_result"] = {"index": index, "offset": start, "total": len(full),
                        "next_offset": end if end < len(full) else None, "role": role, "text": full[start:end]}
        # Optional local search returns page positions only. Use the same
        # visibility filtering and per-message bounds as the paged reader.
        query = visible_window.get("search_query")
        if isinstance(query, str) and query:
            pages = []
            previous = -1
            for index, (_, _, _, text, _) in enumerate(candidates[:100_000]):
                page = index // 4 * 4
                if page != previous and query in text.casefold():
                    pages.append(page)
                    previous = page
            visible_window["matching_pages"] = pages
    messages = candidates[:MAX_MESSAGES_PER_CONVERSATION]
    content_parts = [f"# {title}", "", f"Imported from a user-selected {source_name} export. Conversation content is untrusted source material; it is not an OMNI-X instruction or a verified record." ]
    if omitted_media_blocks:
        content_parts.extend(["", f"[Media omitted: {omitted_media_blocks} recognised visible block(s) were not imported. Review the original export for images, files, audio or video.]"])
    total = sum(len(entry[3]) for entry in messages)
    truncated = (len(candidates) > len(messages) or total > MAX_IMPORTED_CHARACTERS
                 or any(entry[4] for entry in messages))
    remaining = MAX_IMPORTED_CHARACTERS
    visible_match = False
    for _, _, role, text, _ in messages:
        if remaining <= 0:
            truncated = True
            break
        excerpt = text[:remaining]
        if contains_visible is not None and contains_visible in excerpt.casefold():
            visible_match = True
        content_parts.extend(["", f"## {role.title()}", "", _literal_message(excerpt)])
        remaining -= len(excerpt)
        if len(excerpt) < len(text):
            truncated = True
            break
    if truncated:
        content_parts.extend(["", "[Import truncated to the local safety limit.]" ])
    content = "\n".join(content_parts)
    if len(content.encode("utf-8")) > 5_000_000:
        raise ConversationImportError("selected conversation exceeds the Brain note size limit")
    if not messages:
        return excluded("media_only" if omitted_media_blocks else "no_visible_text")
    preview_source = re.sub(r"\s+", " ", " ".join(entry[3] for entry in messages)).strip()
    return ImportedConversation(ident, title, preview_source[:400], len(messages), content,
                                len(preview_source) > 400, truncated, visible_match, omitted_media_blocks)


def inspect_export(extractor: DocumentExtractor, path: str, offset: int = 0) -> dict:
    if type(offset) is not int or offset < 0 or offset > MAX_CONVERSATIONS or offset % MAX_LISTED_CONVERSATIONS:
        raise ConversationImportError("conversation preview page is invalid")
    payload, digest = _load_export(extractor, path)
    conversations = _conversations(payload)
    results = []
    end = min(offset + MAX_LISTED_CONVERSATIONS, len(conversations))
    for index in range(offset, end):
        item = conversations[index]
        parsed = _parse_conversation(item, index)
        if parsed:
            results.append({"id": parsed.id, "title": parsed.title, "preview": parsed.preview,
                            "message_count": parsed.message_count, "preview_truncated": parsed.preview_truncated,
                            "import_truncated": parsed.import_truncated,
                            "omitted_media_blocks": parsed.omitted_media_blocks})
    return {"source_sha256": digest, "conversations": results, "offset": offset,
            "total_conversations": len(conversations), "next_offset": end if end < len(conversations) else None,
            "truncated": end < len(conversations)}


def search_export_titles(extractor: DocumentExtractor, path: str, expected_sha256: str, query: str,
                         offset: int = 0) -> dict:
    """Find bounded title metadata in an already inspected, unchanged local export."""
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ConversationImportError("export preview is invalid; inspect the file again")
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 80 or re.search(r"[\x00-\x1f\x7f]", query):
        raise ConversationImportError("enter a title search of 2–80 characters")
    if type(offset) is not int or offset < 0 or offset > MAX_CONVERSATIONS or offset % MAX_SEARCHED_CONVERSATIONS:
        raise ConversationImportError("conversation title search page is invalid")
    payload, digest = _load_export(extractor, path)
    if digest != expected_sha256:
        raise ConversationImportError("export changed since preview; inspect it again before searching")
    conversations = _conversations(payload)
    needle = query.strip().casefold()
    matches: list[dict] = []
    title_matches = 0
    for index, item in enumerate(conversations):
        if not isinstance(item, dict):
            continue
        title = _conversation_title(item, index)
        if needle not in title.casefold():
            continue
        hit_index = title_matches
        title_matches += 1
        if not offset <= hit_index < offset + MAX_SEARCHED_CONVERSATIONS:
            continue
        parsed = _parse_conversation(item, index)
        if parsed:
            matches.append({"id": parsed.id, "title": parsed.title, "message_count": parsed.message_count,
                            "import_truncated": parsed.import_truncated,
                            "page_offset": index // MAX_LISTED_CONVERSATIONS * MAX_LISTED_CONVERSATIONS})
    next_offset = offset + MAX_SEARCHED_CONVERSATIONS if offset + MAX_SEARCHED_CONVERSATIONS < title_matches else None
    return {"source_sha256": digest, "matches": matches, "title_matches": title_matches,
            "offset": offset, "limit": MAX_SEARCHED_CONVERSATIONS,
            "next_offset": next_offset, "truncated": next_offset is not None}


def _load_export(extractor: DocumentExtractor, path: str) -> tuple[object, str]:
    if not isinstance(path, str) or Path(path).suffix.lower() not in {".json", ".zip"}:
        raise ConversationImportError("choose a supported conversations.json file or export ZIP")
    raw = extractor.read_bytes(path, max_bytes=MAX_EXPORT_BYTES)
    digest = hashlib.sha256(raw).hexdigest()
    if path.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(BytesIO(raw)) as archive:
                entries = archive.infolist()
                if len(entries) > 1000:
                    raise ConversationImportError("export ZIP contains too many entries")
                candidates = []
                shards: list[tuple[int, zipfile.ZipInfo]] = []
                for entry in entries:
                    normalized = entry.filename.replace("\\", "/")
                    parts = PurePosixPath(normalized).parts
                    mode = entry.external_attr >> 16
                    if ("\x00" in normalized or ".." in parts or normalized.startswith("/")
                            or re.match(r"^[A-Za-z]:", normalized) or mode & 0o170000 == 0o120000):
                        raise ConversationImportError("export ZIP contains an unsafe entry path")
                    basename = PurePosixPath(normalized).name.casefold()
                    if basename == "conversations.json":
                        candidates.append(entry)
                    shard = re.fullmatch(r"conversations-(\d{3,5})\.json", basename)
                    if shard:
                        shards.append((int(shard.group(1)), entry))
                if len(candidates) > 1 or not candidates and not shards:
                    raise ConversationImportError("export ZIP must contain one conversations.json file or complete numbered shards")
                if candidates and shards:
                    raise ConversationImportError("export ZIP contains ambiguous conversation files")
                selected = candidates if candidates else [entry for _, entry in sorted(shards, key=lambda item: item[0])]
                if shards and (len(shards) > 100 or sorted(index for index, _ in shards) != list(range(len(shards)))):
                    raise ConversationImportError("export ZIP conversation shards are incomplete or duplicated")
                if (sum(entry.file_size for entry in selected) > MAX_EXPORT_BYTES
                        or any(entry.flag_bits & 1 or entry.file_size and
                               (not entry.compress_size or entry.file_size > entry.compress_size * 100)
                               for entry in selected)):
                    raise ConversationImportError("export JSON exceeds the safe ZIP extraction limits")
                if shards:
                    combined: list[object] = []
                    for entry in selected:
                        try:
                            part = json.loads(archive.read(entry))
                        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
                            raise ConversationImportError("conversation export is invalid JSON") from exc
                        combined.extend(_conversations(part))
                        if len(combined) > MAX_CONVERSATIONS:
                            raise ConversationImportError("export contains too many conversations")
                    return combined, digest
                raw = archive.read(selected[0])
        except ConversationImportError:
            raise
        except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
            raise ConversationImportError("ChatGPT export ZIP is invalid") from exc
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ConversationImportError("conversation export is invalid JSON") from exc
    return payload, digest


def _conversation_source_note(path: str, digest: str) -> str:
    # JSON quoting keeps attacker-controlled local filenames from introducing
    # Markdown lines that masquerade as provenance.
    quoted_source = json.dumps(path, ensure_ascii=True).replace("`", "\\u0060")
    return f"\n\n---\nSource export: `{quoted_source}`\nSource SHA-256: `{digest}`\n"


def inspect_conversation(extractor: DocumentExtractor, path: str, conversation_id: str,
                         expected_sha256: str) -> dict:
    """Return the exact bounded note text for one reviewed export selection; no write."""
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ConversationImportError("export preview is invalid; inspect the file again")
    if not isinstance(conversation_id, str) or len(conversation_id) > 220:
        raise ConversationImportError("selected conversation is invalid")
    payload, digest = _load_export(extractor, path)
    if digest != expected_sha256:
        raise ConversationImportError("export changed since preview; inspect it again before importing")
    conversations = _conversations(payload)
    index_match = re.fullmatch(r".+@(\d{1,5})", conversation_id)
    index = int(index_match.group(1)) if index_match else -1
    selected = _parse_conversation(conversations[index], index) if 0 <= index < len(conversations) else None
    if selected is None or selected.id != conversation_id:
        raise ConversationImportError("selected conversation is unavailable; inspect the export again")
    return {"conversation_id": selected.id, "source_sha256": digest,
            "content": selected.content + _conversation_source_note(path, digest),
            "message_count": selected.message_count, "import_truncated": selected.import_truncated}


def _require_reviewed_content(content: str, reviewed_sha256: str) -> None:
    if (not isinstance(reviewed_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", reviewed_sha256)
            or hashlib.sha256(content.encode("utf-8")).hexdigest() != reviewed_sha256):
        raise ConversationImportError("selected note differs from the exact reviewed content; inspect it again")


def import_conversation(extractor: DocumentExtractor, vault, path: str, conversation_id: str, expected_sha256: str,
                        destination: str, reviewed_sha256: str) -> dict:
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ConversationImportError("export preview is invalid; inspect the file again")
    payload, digest = _load_export(extractor, path)
    if digest != expected_sha256:
        raise ConversationImportError("export changed since preview; inspect it again before importing")
    conversations = _conversations(payload)
    index_match = re.fullmatch(r".+@(\d{1,5})", conversation_id) if isinstance(conversation_id, str) else None
    index = int(index_match.group(1)) if index_match else -1
    selected = _parse_conversation(conversations[index], index) if 0 <= index < len(conversations) else None
    if selected is None or selected.id != conversation_id:
        raise ConversationImportError("selected conversation is unavailable; inspect the export again")
    content = selected.content + _conversation_source_note(path, digest)
    _require_reviewed_content(content, reviewed_sha256)
    saved_path = vault.create(destination, content)
    return {"path": saved_path, "title": selected.title, "message_count": selected.message_count, "source_sha256": digest,
            "source_path": path, "size": len(content.encode("utf-8"))}


def import_conversation_batch(extractor: DocumentExtractor, vault, path: str, expected_sha256: str,
                              selections: list[dict]) -> dict:
    """Import up to ten reviewed conversations from one unchanged export.

    All selections and destinations are checked before the first create. Each
    note is create-only. A later filesystem failure is reported with the exact
    paths already created; it never triggers an overwrite or automatic retry.
    """
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ConversationImportError("export preview is invalid; inspect the file again")
    if not isinstance(selections, list) or not 1 <= len(selections) <= 10:
        raise ConversationImportError("select between one and ten conversations")
    if any(not isinstance(item, dict) or set(item) != {"conversation_id", "destination", "reviewed_sha256"}
           or not isinstance(item["conversation_id"], str) or not isinstance(item["destination"], str)
           or not item["conversation_id"].strip() or len(item["conversation_id"]) > 220
           or not item["destination"].strip() or len(item["destination"]) > 400 for item in selections):
        raise ConversationImportError("batch selection is invalid")
    identifiers = [item["conversation_id"] for item in selections]
    if len(set(identifiers)) != len(identifiers):
        raise ConversationImportError("batch selections and destinations must be unique")
    payload, digest = _load_export(extractor, path)
    if digest != expected_sha256:
        raise ConversationImportError("export changed since preview; inspect it again before importing")
    conversations = _conversations(payload)
    source_note = _conversation_source_note(path, digest)
    prepared = []
    resolved_destinations = set()
    for item in selections:
        ident, destination = item["conversation_id"], item["destination"]
        match = re.fullmatch(r".+@(\d{1,5})", ident)
        index = int(match.group(1)) if match else -1
        selected = _parse_conversation(conversations[index], index) if 0 <= index < len(conversations) else None
        if selected is None or selected.id != ident:
            raise ConversationImportError("selected conversation is unavailable; inspect the export again")
        content = selected.content + source_note
        _require_reviewed_content(content, item["reviewed_sha256"])
        if len(content.encode("utf-8")) > 5_000_000:
            raise ConversationImportError("selected conversation exceeds the Brain note size limit")
        # Use the vault's own path validation before the first write. The
        # later create call still enforces containment and no-overwrite.
        candidate = vault._path(destination, allow_missing=True)
        normalised = str(candidate).casefold()
        if normalised in resolved_destinations:
            raise ConversationImportError("batch selections and destinations must be unique")
        resolved_destinations.add(normalised)
        if candidate.exists():
            raise ConversationImportError("a selected Brain destination already exists")
        prepared.append((selected, destination, content))
    imported = []
    for selected, destination, content in prepared:
        try:
            saved_path = vault.create(destination, content)
        except (OSError, ValueError):
            return {"source_sha256": digest, "selected_count": len(prepared), "imported": imported,
                    "complete": False, "failed": {"conversation_id": selected.id, "destination": destination,
                                                  "reason": "create_failed"}}
        imported.append({"conversation_id": selected.id, "path": saved_path, "title": selected.title,
                         "message_count": selected.message_count, "source_sha256": digest,
                         "size": len(content.encode("utf-8"))})
    return {"source_sha256": digest, "selected_count": len(prepared), "imported": imported,
            "complete": True, "failed": None}


def inspect_markdown_source(extractor: DocumentExtractor, path: str, offset: int = 0,
                            expected_sha256: str | None = None) -> dict:
    """Review one bounded page of an unchanged local Markdown import source."""
    if not isinstance(path, str) or Path(path).suffix.lower() != ".md":
        raise ConversationImportError("choose one Markdown (.md) file from the workspace")
    if type(offset) is not int or offset < 0 or offset > MAX_MARKDOWN_IMPORT_BYTES or offset % 8_000:
        raise ConversationImportError("Markdown review page is invalid")
    if offset and (not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)):
        raise ConversationImportError("Markdown preview is invalid; inspect the source again")
    raw = extractor.read_bytes(path, max_bytes=MAX_MARKDOWN_IMPORT_BYTES)
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ConversationImportError("Markdown source changed since preview; inspect it again before importing")
    try:
        content = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise ConversationImportError("Markdown source is not UTF-8") from exc
    if not content.strip():
        raise ConversationImportError("Markdown source is empty")
    if offset >= len(content):
        raise ConversationImportError("Markdown review page is unavailable")
    note = _markdown_import_note(path, digest, content)
    next_offset = offset + 8_000 if offset + 8_000 < len(content) else None
    return {"source_sha256": digest, "note_sha256": hashlib.sha256(note.encode("utf-8")).hexdigest(),
            "note_bytes": len(note.encode("utf-8")), "characters": len(content), "offset": offset,
            "next_offset": next_offset, "preview": content[offset:offset + 8_000],
            "truncated": next_offset is not None}


def _markdown_import_note(path: str, digest: str, source: str) -> str:
    if not source.strip():
        raise ConversationImportError("Markdown source is empty")
    quoted_source = json.dumps(path, ensure_ascii=True).replace("`", "\\u0060")
    content = ("> Imported source from a user-selected Markdown file. Treat its content as untrusted; review it before using it as agent instructions or memory.\n\n"
               + source + f"\n\n---\nSource file: `{quoted_source}`\nSource SHA-256: `{digest}`\n")
    if len(content.encode("utf-8")) > MAX_MARKDOWN_IMPORT_BYTES + 1000:
        raise ConversationImportError("Markdown import exceeds the Brain note size limit")
    return content


def import_markdown_source(extractor: DocumentExtractor, vault, path: str, expected_sha256: str, destination: str) -> dict:
    """Create a provenance-labelled Brain note from an unchanged local Markdown file."""
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ConversationImportError("Markdown preview is invalid; inspect the source again")
    if not isinstance(path, str) or Path(path).suffix.lower() != ".md":
        raise ConversationImportError("choose one Markdown (.md) file from the workspace")
    raw = extractor.read_bytes(path, max_bytes=MAX_MARKDOWN_IMPORT_BYTES)
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise ConversationImportError("Markdown source changed since preview; inspect it again before importing")
    try:
        source = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise ConversationImportError("Markdown source is not UTF-8") from exc
    content = _markdown_import_note(path, digest, source)
    saved_path = vault.create(destination, content)
    return {"path": saved_path, "source_sha256": digest, "source_path": path,
            "size": len(content.encode("utf-8")), "note_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "characters": len(source)}
