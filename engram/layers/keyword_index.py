"""Keyword (lexical) index — SQLite FTS5 sidecar to the vector store.

Vector search alone misses exact identifiers: error codes, function
names, flags like `assembleDebug`. This index gives BM25 keyword recall
over the same memories, fused with vector results in Engram.recall via
reciprocal rank fusion.

Kept in sync by SemanticIndex on every add/delete/clear. If the sidecar
DB is lost, `rebuild()` regenerates it from the ChromaDB collection.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
from typing import List, Tuple

logger = logging.getLogger(__name__)

_DB_FILE = "keyword_index.db"

# FTS5 query syntax is easy to break with user input (quotes, NEAR, *).
# We tokenize and build an OR-of-quoted-terms query instead.
_TOKEN_RE = re.compile(r"[A-Za-z0-9_\.\-]{2,}")


class KeywordIndex:
    """BM25 keyword index over memory content."""

    def __init__(self, persist_dir: str):
        os.makedirs(persist_dir, exist_ok=True)
        self._path = os.path.join(persist_dir, _DB_FILE)
        # The HTTP server is threaded; serialize sqlite access.
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS memories USING fts5("
            "memory_id UNINDEXED, content, category UNINDEXED)"
        )
        self._conn.commit()

    # ── writes ─────────────────────────────────────────────────────

    def add(self, memory_id: str, content: str, category: str = "") -> None:
        with self._lock:
            # Idempotent: replace any existing row for this id
            self._conn.execute(
                "DELETE FROM memories WHERE memory_id = ?", (memory_id,))
            self._conn.execute(
                "INSERT INTO memories (memory_id, content, category) VALUES (?, ?, ?)",
                (memory_id, content, category),
            )
            self._conn.commit()

    def add_batch(self, items: List[Tuple[str, str, str]]) -> None:
        """items: list of (memory_id, content, category)."""
        with self._lock:
            self._conn.executemany(
                "DELETE FROM memories WHERE memory_id = ?",
                [(i[0],) for i in items],
            )
            self._conn.executemany(
                "INSERT INTO memories (memory_id, content, category) VALUES (?, ?, ?)",
                items,
            )
            self._conn.commit()

    def delete(self, memory_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM memories WHERE memory_id = ?", (memory_id,))
            self._conn.commit()

    def clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM memories")
            self._conn.commit()

    # ── reads ──────────────────────────────────────────────────────

    def search(self, query: str, limit: int = 20) -> List[Tuple[str, float]]:
        """Return [(memory_id, bm25_score)] ranked best-first.

        bm25_score is positive (sqlite bm25() returns lower-is-better
        negatives; we negate). Returns [] on empty/unusable queries —
        keyword search is best-effort, never an error path.
        """
        tokens = _TOKEN_RE.findall(query or "")
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:16])
        try:
            with self._lock:
                rows = self._conn.execute(
                    "SELECT memory_id, bm25(memories) FROM memories "
                    "WHERE memories MATCH ? ORDER BY bm25(memories) LIMIT ?",
                    (fts_query, limit),
                ).fetchall()
            return [(r[0], -float(r[1])) for r in rows]
        except sqlite3.Error as e:
            logger.warning("keyword search failed: %s", e)
            return []

    def count(self) -> int:
        with self._lock:
            return self._conn.execute(
                "SELECT COUNT(*) FROM memories").fetchone()[0]

    # ── maintenance ────────────────────────────────────────────────

    def rebuild(self, chroma_collection) -> int:
        """Regenerate the whole index from a ChromaDB collection."""
        data = chroma_collection.get(include=["documents", "metadatas"])
        items = []
        for mem_id, doc, meta in zip(
            data.get("ids", []),
            data.get("documents") or [],
            data.get("metadatas") or [],
        ):
            items.append((mem_id, doc or "", (meta or {}).get("category", "")))
        with self._lock:
            self._conn.execute("DELETE FROM memories")
            if items:
                self._conn.executemany(
                    "INSERT INTO memories (memory_id, content, category) VALUES (?, ?, ?)",
                    items,
                )
            self._conn.commit()
        return len(items)

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
