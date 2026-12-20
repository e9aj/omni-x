"""Bounded local semantic-style indexing for the Brain vault.

This deliberately uses deterministic feature hashing rather than a downloaded
model. It provides local similarity ranking without sending note contents or
requiring credentials. It is not presented as neural semantic understanding.
"""

from __future__ import annotations

import hashlib
import math
import re
from itertools import islice
from pathlib import Path
from typing import Iterable

from .store import Store, _LEARNING_SECRET_MARKERS

_TOKEN = re.compile(r"[\w][\w'-]{1,63}", re.UNICODE)


def _vector(text: str, dimensions: int = 128) -> list[float]:
    values = [0.0] * dimensions
    tokens = [item.casefold() for item in _TOKEN.findall(text)][:20_000]
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] & 1 else -1.0
        values[index] += sign
    magnitude = math.sqrt(sum(value * value for value in values))
    return [value / magnitude for value in values] if magnitude else values


def _similarity(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


class SemanticIndex:
    """Persist deterministic local vectors and rank bounded Brain sources."""

    def __init__(self, store: Store, vault_root: Path):
        self.store = store
        self.vault_root = vault_root.expanduser().resolve()

    @staticmethod
    def neural_available() -> bool:
        try:
            import importlib.util
            return importlib.util.find_spec("sentence_transformers") is not None
        except (ImportError, ModuleNotFoundError):
            return False

    @staticmethod
    def neural_vector(text: str, model_dir: Path) -> list[float]:
        """Embed with an already-downloaded local model; never fetch weights."""
        model_dir = model_dir.expanduser().resolve()
        if not model_dir.is_dir():
            raise ValueError("a local embedding model directory is required")
        if not SemanticIndex.neural_available():
            raise RuntimeError("sentence-transformers is not installed")
        from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]
        model = SentenceTransformer(str(model_dir), device="cpu", local_files_only=True)
        values = [float(item) for item in model.encode([text], normalize_embeddings=True)[0]]
        if not values or len(values) > 4096:
            raise ValueError("embedding dimensions are invalid")
        return values

    def rebuild(self, sources: Iterable[tuple[str, str]], *, model_dir: Path | None = None) -> int:
        count = 0
        for path, content in list(sources)[:1000]:
            if not isinstance(path, str) or not isinstance(content, str):
                continue
            if len(content.encode("utf-8")) > 5_000_000:
                continue
            vector = self.neural_vector(content, model_dir) if model_dir is not None else _vector(content)
            self.store.upsert_embedding(path, "brain-note-neural" if model_dir else "brain-note-local", content, vector)
            count += 1
        return count

    def search(self, query: str, limit: int = 20) -> list[dict[str, object]]:
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise ValueError("semantic search query is invalid")
        query_vector = _vector(query)
        ranked = []
        for row in self.store.embeddings(limit=1000):
            score = _similarity(query_vector, row["vector"])
            ranked.append({"path": row["source_id"], "source": row["source_type"], "score": round(score, 6)})
        ranked.sort(key=lambda item: (-float(item["score"]), str(item["path"])))
        return ranked[:max(1, min(int(limit), 100))]


def _note_search_terms(query: str) -> list[str]:
    if not isinstance(query, str) or not query.strip() or len(query) > 200:
        raise ValueError("search query is invalid")
    terms = list(dict.fromkeys(token.casefold() for token in _TOKEN.findall(query)))[:20]
    if not terms:
        raise ValueError("search query must contain a word of at least two characters")
    return terms


def _rank_current_note(path: str, content: str, terms: list[str]) -> dict | None:
    words = set(token.casefold() for token in _TOKEN.findall(content[:200_000]))
    title_words = set(token.casefold() for token in _TOKEN.findall(path))
    matched = [term for term in terms if term in words or term in title_words]
    if not matched:
        return None
    score = len(matched) + sum(term in title_words for term in matched)
    # Redact the whole note before slicing so credentials cannot cross a boundary.
    safe_content = _LEARNING_SECRET_MARKERS.sub("[redacted]", content)
    folded_content = safe_content.casefold()
    positions = [folded_content.find(term) for term in matched]
    first = min((position for position in positions if position >= 0), default=0)
    start = max(0, first - 100)
    return {"path": path, "snippet": safe_content[start:start + 300], "matched_terms": len(matched), "score": score}


def search_current_notes(vault, query: str) -> dict[str, object]:
    """Rank current vault notes locally without persisting or trusting old vectors."""
    terms = _note_search_terms(query)
    notes = vault.list_notes()
    ranked = []
    skipped = 0
    characters = 0
    truncated = len(notes) > 250
    for item in islice(notes, 250):
        path = str(item["path"])
        try:
            content = vault.read(path)
        except (OSError, ValueError, UnicodeError):
            skipped += 1
            continue
        characters += len(content)
        if characters > 10_000_000:
            truncated = True
            break
        match = _rank_current_note(path, content, terms)
        if match:
            ranked.append(match)
    ranked.sort(key=lambda result: (-result["score"], result["path"].casefold(), result["path"]))
    return {"results": ranked[:20], "method": "local-keyword-ranking", "truncated": truncated or len(ranked) > 20, "skipped": skipped}
