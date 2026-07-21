

"""Engram core — the main memory orchestrator.

Ties together all 5 layers with token-aware retrieval,
auto-consolidation, dedup, and L1 persistence.
"""

import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Callable
import json
import os
import threading
import time
from datetime import datetime, timedelta

from .layers.semantic_index import SemanticIndex, Memory, SearchResult
from .utils.embedding import EmbeddingModel
from .utils.token_budget import TokenBudget

logger = logging.getLogger(__name__)


# ── Constants ──────────────────────────────────────────────────────

_HOT_CACHE_MAX = 30          # max items in L1 before pruning
_HOT_CACHE_KEEP = 20         # items kept after pruning
_HOT_CACHE_RETURN = 15       # items returned on recall
_CONSOLIDATION_INTERVAL = 1800  # 30 minutes between consolidation ticks
_DEDUP_THRESHOLD = 0.85      # semantic similarity for merge-on-write
_DECAY_DAYS = 30             # after N days without access, start decaying
_MIN_IMPORTANCE = 0.05       # floor before auto-purge
_L1_PERSIST_FILE = "l1_hot_cache.json"

# Layer promotion thresholds (canonical — the single source of truth)
_L3_MIN_RECALLS = 2          # L2→L3: procedural
_L3_MIN_IMPORTANCE = 0.40
_L4_MIN_RECALLS = 4          # L3→L4: episodic
_L4_MIN_IMPORTANCE = 0.55
_L5_MIN_RECALLS = 8          # L4→L5: reflection
_L5_MIN_IMPORTANCE = 0.70
_HIGH_IMPORTANCE_BOOST = 0.8 # free promotion to L3 at this importance


@dataclass
class RecallResult:
    """Aggregated recall across all layers."""
    hot_cache: List[str] = field(default_factory=list)
    semantic_hits: List[SearchResult] = field(default_factory=list)
    procedural_matches: List[str] = field(default_factory=list)
    episodic_matches: List[str] = field(default_factory=list)
    reflection_matches: List[str] = field(default_factory=list)
    unified: List[dict] = field(default_factory=list)  # cross-layer ranked list

    @property
    def all_memories(self) -> List[str]:
        """All memory content as strings, ordered by priority."""
        results = list(self.hot_cache)
        for hit in self.semantic_hits:
            results.append(hit.memory.content)
        results.extend(self.procedural_matches)
        results.extend(self.episodic_matches)
        results.extend(self.reflection_matches)
        return results

    def format_for_prompt(self, budget: TokenBudget) -> str:
        """Format memories for the system prompt, respecting token budget."""
        budget.allocate()
        sections = []

        # Layer 1: Hot Cache
        if self.hot_cache:
            chars = 0
            lines = []
            for item in self.hot_cache:
                if chars + len(item) <= budget.allocations[0].remaining:
                    budget.consume(1, len(item))
                    lines.append(f"- {item}")
                    chars += len(item)
            if lines:
                sections.append("## Active Context\n" + "\n".join(lines))

        # Layer name → budget index mapping
        _LAYER_MAP = {
            "procedural": 3,
            "episodic": 4,
            "reflection": 5,
        }
        # "memory (category)" defaults to 2

        # Layers 2-5: Ranked unified list
        if self.unified:
            lines = []
            for item in self.unified:
                content = item.get("content", "")
                score = item.get("score", 0)
                layer_name = item.get("layer", "")
                label = f"[{score:.2f}] {content}" + (f" ({layer_name})" if layer_name else "")
                budget_layer = _LAYER_MAP.get(layer_name, 2)
                if budget.consume(budget_layer, len(label)):
                    lines.append(f"- {label}")
            if lines:
                sections.append("## Relevant Memories\n" + "\n".join(lines))

        return "\n\n".join(sections) if sections else ""


class Engram:
    """Multi-layered memory system with auto-consolidation and dedup.

    Features:
      - Dedup-on-write: semantically similar content merges instead of duplicates
      - Auto-consolidation: background thread decays old memories, purges cruft
      - L1 persistence: hot cache saves/loads on shutdown/startup
      - Unified recall: one query searches all 5 layers
      - Session-aware L1: recent topics stay hot
    """

    def __init__(
        self,
        persist_dir: str = "~/.hermes/engram",
        embedding_model: Optional[EmbeddingModel] = None,
        budget_max_chars: int = 2000,
        auto_bootstrap: bool = True,
        enable_consolidation: bool = True,
    ):
        self.persist_dir = os.path.expanduser(persist_dir)
        self.embedding_model = embedding_model or EmbeddingModel()
        self.budget_max_chars = budget_max_chars

        # Initialize layers
        self._semantic = SemanticIndex(
            persist_dir=os.path.join(self.persist_dir, "semantic_index"),
            embedding_model=self.embedding_model,
        )

        # Layer 1: Hot Cache (in-memory, now persisted)
        # Guarded by _l1_lock — the HTTP server is threaded and the
        # consolidation daemon also runs concurrently.
        self._l1_lock = threading.RLock()
        # Cadence trackers for LLM consolidation + snapshots (loop-owned)
        self._last_summarize_ts = time.time()
        self._last_snapshot_ts = time.time()
        self._hot_cache: List[str] = []
        self._load_l1()  # restore from disk if available

        # Session tracking for L1 awareness
        self._session_topic: str = ""
        self._session_keywords: List[str] = []

        # Bootstrap from existing Hermes memory if available
        if auto_bootstrap and self._semantic.count() == 0:
            self._bootstrap_from_hermes()

        # Background consolidation thread (daemon — auto-shutdown)
        self._consolidation_enabled = enable_consolidation
        self._consolidation_stop = threading.Event()
        self._consolidation_thread: Optional[threading.Thread] = None
        if enable_consolidation:
            self._start_consolidation()

        # Dedup tracking
        self._dedup_merged_count: int = 0

    def _fetch_hits_by_id(self, memory_ids: List[str]) -> List[SearchResult]:
        """Build SearchResult objects for keyword-only hits (no vector score)."""
        from .layers.semantic_index import Memory
        hits: List[SearchResult] = []
        if not memory_ids:
            return hits
        try:
            data = self._semantic.collection.get(
                ids=memory_ids, include=["documents", "metadatas"])
        except Exception:
            return hits
        for mem_id, doc, meta in zip(
            data.get("ids", []),
            data.get("documents") or [],
            data.get("metadatas") or [],
        ):
            meta = meta or {}
            hits.append(SearchResult(
                memory=Memory(
                    id=mem_id,
                    content=doc or "",
                    category=meta.get("category", "general"),
                    importance=float(meta.get("importance", 0.5)),
                    created_at=meta.get("created_at", datetime.now().isoformat()),
                    last_accessed_at=meta.get("last_accessed_at", datetime.now().isoformat()),
                    access_count=int(meta.get("access_count", 0)),
                    metadata=meta,
                ),
                score=0.0,  # keyword-only: no vector similarity
            ))
        return hits

    # ── Supersede / Feedback ───────────────────────────────────────

    def supersede(
        self,
        old_memory_id: str,
        new_content: str,
        category: Optional[str] = None,
        importance: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Replace a stale belief with an updated one.

        Stores new_content as a new memory, then archives the old memory
        (excluded from recall by default) with a link to its replacement.
        This is how "we switched from X to Y" stops X from being recalled
        alongside Y forever.

        Raises:
            KeyError: if old_memory_id doesn't exist.
            ValueError: if new_content is empty.
        """
        if not new_content or not new_content.strip():
            raise ValueError("new_content must be a non-empty string")

        got = self._semantic.collection.get(
            ids=[old_memory_id], include=["metadatas"])
        if not got or not got.get("ids"):
            raise KeyError(f"memory not found: {old_memory_id}")
        old_meta = (got.get("metadatas") or [{}])[0] or {}

        # Inherit category/importance from the old memory unless overridden.
        new_category = category or old_meta.get("category", "general")
        new_importance = importance if importance is not None else float(
            old_meta.get("importance", 0.5))

        new_meta = dict(metadata or {})
        new_meta["supersedes"] = old_memory_id
        # New memory bypasses dedup deliberately: it may be very similar
        # to the memory it replaces.
        new_id = self._semantic.remember(
            content=new_content.strip(),
            category=new_category,
            importance=max(0.0, min(1.0, new_importance)),
            metadata=new_meta,
        )

        old_meta.update({
            "archived": True,
            "superseded_by": new_id,
            "superseded_at": datetime.now().isoformat(),
        })
        self._semantic.collection.update(
            ids=[old_memory_id], metadatas=[old_meta])
        # Archived memories shouldn't surface in keyword search either.
        try:
            self._semantic.keyword_index.delete(old_memory_id)
        except Exception:
            pass

        self._push_hot(new_content.strip())
        return {"memory_id": new_id, "superseded": old_memory_id}

    def feedback(
        self,
        memory_id: str,
        helpful: bool,
        note: str = "",
    ) -> Dict[str, Any]:
        """Record whether a recalled memory actually helped.

        access_count measures retrieval, not value — this is the value
        signal. Adjusts importance (±0.05, clamped), keeps counters used
        by ranking and promotion, and archives memories that repeatedly
        prove unhelpful (3+ net-negative votes with zero helpful ones).

        Raises:
            KeyError: if memory_id doesn't exist.
        """
        got = self._semantic.collection.get(
            ids=[memory_id], include=["metadatas"])
        if not got or not got.get("ids"):
            raise KeyError(f"memory not found: {memory_id}")
        meta = (got.get("metadatas") or [{}])[0] or {}

        helpful_count = int(meta.get("helpful_count", 0))
        unhelpful_count = int(meta.get("unhelpful_count", 0))
        importance = float(meta.get("importance", 0.5))

        if helpful:
            helpful_count += 1
            importance = min(1.0, importance + 0.05)
        else:
            unhelpful_count += 1
            importance = max(0.0, importance - 0.05)

        archived = bool(meta.get("archived", False))
        if not helpful and unhelpful_count >= 3 and helpful_count == 0:
            archived = True
            try:
                self._semantic.keyword_index.delete(memory_id)
            except Exception:
                pass

        meta.update({
            "helpful_count": helpful_count,
            "unhelpful_count": unhelpful_count,
            "importance": importance,
            "archived": archived,
            "last_feedback_at": datetime.now().isoformat(),
        })
        if note:
            meta["last_feedback_note"] = str(note)[:500]
        self._semantic.collection.update(ids=[memory_id], metadatas=[meta])
        return {
            "memory_id": memory_id,
            "helpful_count": helpful_count,
            "unhelpful_count": unhelpful_count,
            "importance": importance,
            "archived": archived,
        }

    # ── True consolidation: distill episodes into reflections ─────

    # An L4 category with at least this many unarchived episodes older
    # than _SUMMARIZE_MIN_AGE_DAYS gets distilled into one L5 reflection.
    _SUMMARIZE_MIN_EPISODES = 6
    _SUMMARIZE_MAX_EPISODES = 12
    _SUMMARIZE_MIN_AGE_DAYS = 3.0
    # Within a category, episodes are clustered by embedding cosine
    # similarity so the LLM distills RELATED episodes, not a grab bag.
    _SUMMARIZE_CLUSTER_SIM = 0.5   # min cosine sim to the cluster seed
    _SUMMARIZE_MIN_CLUSTER = 3     # smallest cluster worth distilling
    # If no coherent cluster forms but the backlog doubles the gate,
    # fall back to the old oldest-chunk behavior for relief.
    _SUMMARIZE_BACKLOG_FACTOR = 2

    @staticmethod
    def _greedy_cluster(episodes: List[tuple], min_sim: float) -> List[List[tuple]]:
        """Greedy seed clustering over (id, doc, meta, embedding) tuples.

        Oldest-first seeds; each remaining episode joins the first
        cluster whose seed it matches with cosine >= min_sim. O(n²) but
        n is bounded by the per-category episode count of one tick.
        Episodes with missing embeddings each form singleton clusters.
        """
        import numpy as np
        clusters: List[List[tuple]] = []
        seeds: List[Optional[np.ndarray]] = []
        for ep in episodes:
            emb = ep[3]
            vec = None
            if emb is not None:
                vec = np.asarray(emb, dtype=float)
                norm = np.linalg.norm(vec)
                vec = vec / norm if norm > 0 else None
            placed = False
            if vec is not None:
                for ci, seed_vec in enumerate(seeds):
                    if seed_vec is None:
                        continue
                    if float(np.dot(vec, seed_vec)) >= min_sim:
                        clusters[ci].append(ep)
                        placed = True
                        break
            if not placed:
                clusters.append([ep])
                seeds.append(vec)
        return clusters

    def summarize_episodes(self, dry_run: bool = False) -> Dict[str, Any]:
        """Compress clusters of related L4 episodes into L5 reflections.

        The decay/purge/promote tick moves memories around but never
        *compresses* anything — this is the sleep phase. For each L4
        category with enough settled episodes, an LLM distills them into
        one durable reflection; the source episodes are archived with a
        link to it (recoverable, not deleted).

        No-op unless ENGRAM_LLM_URL is configured. Returns a report dict.
        """
        from .utils import llm

        report: Dict[str, Any] = {"llm_configured": llm.llm_configured(),
                                  "clusters": [], "reflections_created": 0,
                                  "episodes_archived": 0}
        if not llm.llm_configured():
            return report

        data = self._semantic.collection.get(
            include=["documents", "metadatas", "embeddings"])
        now = datetime.now()

        # Group unarchived, settled L4 episodes by category
        embeddings = data.get("embeddings")
        embeddings = list(embeddings) if embeddings is not None else []
        groups: Dict[str, List[tuple]] = {}
        for idx, (mem_id, doc, meta) in enumerate(zip(
            data.get("ids", []), data.get("documents") or [],
            data.get("metadatas") or [],
        )):
            meta = meta or {}
            cat = meta.get("category", "")
            if not cat.startswith("L4_") or meta.get("archived"):
                continue
            try:
                created = datetime.fromisoformat(meta.get("created_at", ""))
                age = (now - created).total_seconds() / 86400
            except (ValueError, TypeError):
                age = 0.0
            if age < self._SUMMARIZE_MIN_AGE_DAYS:
                continue
            emb = embeddings[idx] if idx < len(embeddings) else None
            groups.setdefault(cat, []).append((mem_id, doc or "", meta, emb))

        for cat, episodes in groups.items():
            if len(episodes) < self._SUMMARIZE_MIN_EPISODES:
                continue
            # Oldest first, then cluster semantically so one reflection
            # covers RELATED episodes instead of a category grab bag.
            episodes.sort(key=lambda e: e[2].get("created_at", ""))
            clusters = self._greedy_cluster(
                episodes, self._SUMMARIZE_CLUSTER_SIM)
            clusters.sort(key=len, reverse=True)
            mode = "semantic"
            if len(clusters[0]) >= self._SUMMARIZE_MIN_CLUSTER:
                chunk = clusters[0][: self._SUMMARIZE_MAX_EPISODES]
            elif len(episodes) >= (self._SUMMARIZE_BACKLOG_FACTOR
                                   * self._SUMMARIZE_MIN_EPISODES):
                # No coherent cluster but the backlog is piling up —
                # old oldest-chunk behavior as a relief valve.
                mode = "backlog-fallback"
                chunk = episodes[: self._SUMMARIZE_MAX_EPISODES]
            else:
                continue  # wait for a coherent cluster to form
            report["clusters"].append(
                {"category": cat, "episodes": len(chunk), "mode": mode})
            if dry_run:
                continue

            numbered = "\n".join(
                f"{i+1}. {doc[:400]}" for i, (_id, doc, _m, _e) in enumerate(chunk))
            summary = llm.chat(
                prompt=(
                    "Below are episodic memories from an AI agent's memory "
                    f"store (category: {cat[3:]}). Distill them into ONE "
                    "concise reflection (2-4 sentences) capturing the "
                    "durable lessons, patterns, or facts worth keeping "
                    "long-term. Drop one-off details. Reply with the "
                    "reflection text only.\n\n" + numbered
                ),
                system="You compress episodic memories into durable insights.",
                max_tokens=300,
            )
            if not summary or len(summary.strip()) < 20:
                continue  # bad/failed LLM output — leave episodes alone

            reflection_id = self._semantic.remember(
                content=summary.strip()[:2000],
                category=f"L5_reflection_{cat[3:]}",
                importance=0.75,
                metadata={
                    "source": "consolidation-summary",
                    "consolidated_from_count": len(chunk),
                    "consolidated_category": cat,
                },
            )
            for mem_id, _doc, meta, _emb in chunk:
                meta.update({
                    "archived": True,
                    "consolidated_into": reflection_id,
                    "consolidated_at": now.isoformat(),
                })
                try:
                    self._semantic.collection.update(ids=[mem_id], metadatas=[meta])
                    self._semantic.keyword_index.delete(mem_id)
                except Exception:
                    continue
            report["reflections_created"] += 1
            report["episodes_archived"] += len(chunk)

        return report

    # ── Snapshots ──────────────────────────────────────────────────

    def snapshot(self, keep: int = 7) -> Optional[str]:
        """Write a full JSON export to <persist_dir>/snapshots/, pruning
        to the newest `keep`. Returns the snapshot path, or None on failure.
        A corrupt ChromaDB store shouldn't be fatal — this is the backstop."""
        try:
            from .export import export_memories
            snap_dir = os.path.join(self.persist_dir, "snapshots")
            os.makedirs(snap_dir, exist_ok=True)
            path = os.path.join(
                snap_dir,
                f"engram-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.json",
            )
            memories = export_memories(self)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({
                    "exported_at": datetime.now().isoformat(),
                    "count": len(memories),
                    "memories": memories,
                }, f)
            snaps = sorted(
                f for f in os.listdir(snap_dir)
                if f.startswith("engram-") and f.endswith(".json"))
            for old in snaps[:-keep]:
                try:
                    os.remove(os.path.join(snap_dir, old))
                except OSError:
                    pass
            return path
        except Exception as e:
            logger.warning("snapshot failed: %s", e)
            return None

    # ── Hermes Bootstrap ───────────────────────────────────────────

    def _bootstrap_from_hermes(self) -> int:
        """Seed L2 from existing Hermes memory files on first run.

        Reads MEMORY.md / USER.md from $HERMES_HOME (or ~/.hermes) and
        stores each non-trivial paragraph as an L2 memory. Never raises —
        a missing or unreadable Hermes install is a normal condition
        (fresh machine, Docker, CI), not an error.

        Returns the number of memories seeded (0 if nothing found).
        """
        seeded = 0
        try:
            hermes_home = os.environ.get(
                "HERMES_HOME", os.path.expanduser("~/.hermes")
            )
            for fname, category in (
                ("MEMORY.md", "hermes_memory"),
                ("USER.md", "user_profile"),
            ):
                path = os.path.join(hermes_home, fname)
                if not os.path.isfile(path):
                    continue
                try:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        text = f.read()
                except OSError:
                    continue
                for para in text.split("\n\n"):
                    para = para.strip()
                    # Skip headings-only blocks and trivially short fragments
                    if len(para) < 20 or para.lstrip().startswith("#") and "\n" not in para:
                        continue
                    try:
                        self._semantic.remember(
                            content=para[:2000],
                            category=category,
                            importance=0.6,
                            metadata={"source": "hermes-bootstrap", "file": fname},
                        )
                        seeded += 1
                    except Exception:
                        continue
        except Exception:
            # Bootstrap is best-effort only — never block startup.
            pass
        return seeded

    # ── L1 Persistence ─────────────────────────────────────────────

    def _l1_path(self) -> str:
        return os.path.join(self.persist_dir, _L1_PERSIST_FILE)

    def _save_l1(self) -> None:
        """Dump hot cache to disk."""
        try:
            path = self._l1_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                with self._l1_lock:
                    snapshot = list(self._hot_cache)
                json.dump(snapshot, f)
        except Exception:
            pass

    def _load_l1(self) -> None:
        """Restore hot cache from disk."""
        try:
            path = self._l1_path()
            if os.path.exists(path):
                with open(path) as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self._hot_cache = data[-_HOT_CACHE_MAX:]
        except Exception:
            self._hot_cache = []

    # ── Dedup-on-Write ─────────────────────────────────────────────

    def _find_duplicate(self, content: str, category: str = "", scope: str = "shared") -> Optional[SearchResult]:
        """Check if semantically similar content already exists.

        Only memories in the SAME category count as duplicates. Without
        this scoping, a new episodic note that happens to resemble a
        skill (or any other category) silently merges into it, and the
        new content is lost — the merge only boosts the existing
        memory's importance, it never stores the new text.
        """
        results = self._semantic.recall(
            query=content,
            limit=5,
            min_score=_DEDUP_THRESHOLD,
        )
        for r in results:
            if category and r.memory.category != category:
                continue
            r_scope = (r.memory.metadata or {}).get("scope", "shared")
            if r_scope != (scope or "shared"):
                continue
            if (r.memory.metadata or {}).get("archived"):
                continue
            return r
        return None

    # Max chars of merged-variant text kept per memory (newest kept).
    _VARIANTS_MAX_CHARS = 2000

    def _merge_variant(self, existing, content: str, new_importance: float) -> None:
        """Merge a near-duplicate into an existing memory without losing it.

        The old behavior only bumped importance — the new phrasing was
        discarded, even when it carried detail the stored text lacked.
        Now the incoming text is appended to a newline-delimited
        ``content_variants`` metadata field (capped, newest kept), and
        the keyword-index row is refreshed with content + variants so
        merged phrasings stay keyword-searchable.
        """
        meta = dict(existing.metadata or {})
        meta["importance"] = new_importance
        variants = meta.get("content_variants", "") or ""
        lines = [l for l in variants.split("\n") if l.strip()]
        if content != existing.content and content not in lines:
            lines.append(content)
            joined = "\n".join(lines)
            # Cap by dropping oldest variants first
            while len(joined) > self._VARIANTS_MAX_CHARS and len(lines) > 1:
                lines.pop(0)
                joined = "\n".join(lines)
            meta["content_variants"] = joined[-self._VARIANTS_MAX_CHARS:]
        try:
            self._semantic.collection.update(ids=[existing.id], metadatas=[meta])
        except Exception:
            # Fall back to the old importance-only bump
            self._semantic.update_importance(existing.id, new_importance)
            return
        # Refresh keyword row so variant phrasings match in hybrid search
        if meta.get("content_variants"):
            try:
                self._semantic.keyword_index.add(
                    existing.id,
                    existing.content + "\n" + meta["content_variants"],
                    existing.category,
                )
            except Exception:
                pass

    def _push_hot(self, content: str) -> None:
        """Push into L1, pruning at capacity. Skips duplicates."""
        with self._l1_lock:
            if content in self._hot_cache:
                # Move to end (MRU position) instead of duplicating
                self._hot_cache.remove(content)
            self._hot_cache.append(content)
            if len(self._hot_cache) > _HOT_CACHE_MAX:
                self._hot_cache = self._hot_cache[-_HOT_CACHE_KEEP:]

    def remember(
        self,
        content: str,
        layer: int = 2,
        category: str = "general",
        importance: float = 0.5,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Store a memory with automatic dedup and L1 warmup.

        Returns the memory_id string for backward compatibility.
        Use remember_with_info() to get merge/dedup metadata.
        """
        info = self.remember_with_info(content, layer, category, importance, metadata)
        return info["memory_id"]

    def remember_with_info(
        self,
        content: str,
        layer: int = 2,
        category: str = "general",
        importance: float = 0.5,
        metadata: Optional[Dict[str, Any]] = None,
        scope: str = "shared",
        agent_id: str = "",
        session_id: str = "",
    ) -> dict:
        """Store a memory, returning full merge/dedup metadata.

        scope: namespace for multi-agent stores. "shared" (default) is
        visible to every scope; any other value (e.g. "atlas",
        "project:radar") is only returned when recall asks for that
        scope. Prevents one agent's implementation notes from
        contaminating another agent's recall.

        agent_id/session_id: provenance stamps — who wrote this belief
        and in which session. Stored as source_agent / source_session.

        Returns dict with:
          - memory_id: str
          - merged: bool — True if merged into existing, False if new
          - new_importance: float — resulting importance after merge (if merged)

        Raises:
            ValueError: if content is empty/whitespace-only.
        """
        if not content or not content.strip():
            raise ValueError("content must be a non-empty string")
        importance = max(0.0, min(1.0, float(importance)))

        metadata = dict(metadata or {})
        if scope and scope != "shared":
            metadata["scope"] = scope
        if agent_id:
            metadata["source_agent"] = str(agent_id)[:100]
        if session_id:
            metadata["source_session"] = str(session_id)[:100]

        self._push_hot(content)

        # Layer 1 is hot-cache only — no dedup against L2, no store.
        if layer == 1:
            return {"memory_id": "hot_cache", "merged": False}

        # Dedup is scoped to the category the caller is writing into.
        effective_category = category if layer == 2 else f"L{layer}_{category}"
        dup = self._find_duplicate(content, category=effective_category, scope=scope)
        if dup:
            existing = dup.memory
            new_importance = max(existing.importance, importance)
            new_importance = min(1.0, new_importance + 0.05)
            self._merge_variant(existing, content, new_importance)
            self._dedup_merged_count += 1
            self._stats_cache = None  # invalidate cache after write
            return {
                "memory_id": existing.id,
                "merged": True,
                "new_importance": new_importance,
            }

        mid = self._semantic.remember(
            content, category=effective_category, importance=importance,
            metadata=metadata,
        )
        self._stats_cache = None  # invalidate cache after write
        return {"memory_id": mid, "merged": False}

    # ── Unified Recall ─────────────────────────────────────────────

    def recall(
        self,
        query: str,
        layers: Optional[List[int]] = None,
        limit: int = 10,
        min_score: float = 0.3,
        category_filter: Optional[str] = None,
        scope: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        include_archived: bool = False,
        hybrid: bool = True,
    ) -> RecallResult:
        """Retrieve memories across all requested layers with unified ranking.

        When layers is None, ALL layers (1-5) are queried and results are
        merged into a single ranked list in ``unified``.  The per-layer
        buckets (hot_cache, semantic_hits, etc.) are still populated for
        backwards compat.

        When category_filter is set, only memories whose category
        matches the filter are returned (exact match on metadata).

        scope: if set, only memories with that scope (or "shared", or no
        scope at all — legacy memories) are returned. See remember_with_info.

        since/until: ISO 8601 bounds on created_at (inclusive).

        include_archived: superseded/consolidated memories are excluded by
        default; pass True to see them.

        hybrid: fuse vector similarity with BM25 keyword hits via
        reciprocal rank fusion. Keyword-only hits (exact identifiers the
        embedding missed) are pulled in even below min_score.
        """
        if layers is None:
            layers = [1, 2, 3, 4, 5]

        result = RecallResult()

        # Helper to map a category string to a bucketed list on result
        _CAT_BUCKETS = {
            "L3_": "procedural_matches",
            "L4_": "episodic_matches",
            "L5_": "reflection_matches",
        }

        # Layer 1: Hot Cache — filter by query relevance (word overlap)
        if 1 in layers:
            query_lower = query.lower()
            query_words = set(query_lower.split())
            with self._l1_lock:
                all_hot = list(self._hot_cache[-_HOT_CACHE_RETURN:])
            result.hot_cache = [
                h for h in all_hot
                if any(w in h.lower() for w in query_words if len(w) > 2)
            ] if query_words else all_hot

        # Layers 2-5: Query ChromaDB (+ keyword index), then bucket + unify
        if any(l in layers for l in (2, 3, 4, 5)):
            # Get a generous pool to cover all layers
            pool_limit = max(limit * 3, 30)
            all_hits = self._semantic.recall(query, limit=pool_limit, min_score=min_score)

            # Hybrid: BM25 keyword hits rescue exact identifiers (error
            # codes, function names, flags) that the embedding missed.
            keyword_ranks: Dict[str, int] = {}
            if hybrid:
                try:
                    kw = self._semantic.keyword_index.search(query, limit=pool_limit)
                except Exception:
                    kw = []
                keyword_ranks = {mid: rank for rank, (mid, _s) in enumerate(kw)}
                vector_ids = {h.memory.id for h in all_hits}
                missing = [mid for mid, _ in kw if mid not in vector_ids]
                if missing:
                    all_hits.extend(
                        self._fetch_hits_by_id(missing[: pool_limit // 2]))
            vector_ranks: Dict[str, int] = {
                h.memory.id: rank for rank, h in enumerate(all_hits)
            }

            # ── shared row-level filters ──────────────────────────
            def _passes_filters(hit) -> bool:
                meta = hit.memory.metadata or {}
                if not include_archived and meta.get("archived"):
                    return False
                if scope:
                    mem_scope = meta.get("scope", "shared")
                    if mem_scope not in (scope, "shared"):
                        return False
                if since or until:
                    created = meta.get("created_at", "")
                    if since and created and created < since:
                        return False
                    if until and created and created > until:
                        return False
                return True

            all_hits = [h for h in all_hits if _passes_filters(h)]

            # Apply category_filter if provided (used by memory provider plugin for per-profile isolation)
            if category_filter:
                filtered = []
                for hit in all_hits:
                    cat = hit.memory.category
                    # Match against direct category field
                    if cat == category_filter:
                        filtered.append(hit)
                        continue
                    # Match against source_profile in metadata for L-prefixed categories
                    meta = hit.memory.metadata or {}
                    if meta.get("source_profile") == category_filter:
                        filtered.append(hit)
                        continue
                    # Match profile_ prefix (e.g., "profile_sapiens" matches "sapiens")
                    if category_filter.startswith("profile_") and cat == category_filter:
                        filtered.append(hit)
                        continue
                    if cat == f"profile_{category_filter}":
                        filtered.append(hit)
                        continue
                all_hits = filtered

            # Map category prefix → (layer number, display name)
            _PREFIX_LAYERS = {
                "L3_": (3, "procedural"),
                "L4_": (4, "episodic"),
                "L5_": (5, "reflection"),
            }

            for hit in all_hits:
                cat = hit.memory.category

                layer_num, layer_name = 2, ""
                for prefix, (num, name) in _PREFIX_LAYERS.items():
                    if cat.startswith(prefix):
                        layer_num, layer_name = num, name
                        break

                # Honor the layers filter — previously all layers leaked
                # into the buckets and unified list regardless of what
                # the caller asked for.
                if layer_num not in layers:
                    continue

                if layer_num == 2:
                    result.semantic_hits.append(hit)
                    display_layer = "memory (" + cat + ")"
                    display_cat = cat
                else:
                    getattr(result, _CAT_BUCKETS[cat[:3]]).append(hit.memory.content)
                    display_layer = layer_name
                    display_cat = cat[3:]

                result.unified.append({
                    "content": hit.memory.content,
                    "score": hit.score,
                    "layer": display_layer,
                    "category": display_cat,
                    "importance": hit.memory.importance,
                    "memory_id": hit.memory.id,
                    "metadata": hit.memory.metadata or {},
                })

            # ── Ranking: reciprocal rank fusion of vector + keyword
            # lists, plus recency, importance, and feedback signals ──
            _RRF_K = 60.0
            now = datetime.now()
            for item in result.unified:
                mid = item["memory_id"]
                rrf = 0.0
                if mid in vector_ranks:
                    rrf += 1.0 / (_RRF_K + vector_ranks[mid])
                if mid in keyword_ranks:
                    rrf += 1.0 / (_RRF_K + keyword_ranks[mid])
                item["keyword_match"] = mid in keyword_ranks

                # Recency: half-life of 30 days, worth up to +0.1
                recency = 0.0
                created_str = (item.get("metadata") or {}).get("created_at", "")
                if created_str:
                    try:
                        age_days = max(
                            0.0,
                            (now - datetime.fromisoformat(created_str)).total_seconds() / 86400,
                        )
                        recency = 0.1 * (0.5 ** (age_days / 30.0))
                    except (ValueError, TypeError):
                        pass

                # Feedback: net helpful/unhelpful votes, worth ±0.1
                meta = item.get("metadata") or {}
                net_votes = int(meta.get("helpful_count", 0)) - int(meta.get("unhelpful_count", 0))
                feedback = max(-0.1, min(0.1, net_votes * 0.03))

                # RRF dominates ordering (scaled to ~0-2 range for the
                # top ranks); similarity/importance/recency/feedback
                # break ties and reward quality.
                item["combined_score"] = (
                    rrf * 60.0
                    + item["score"] * 0.4
                    + item["importance"] * 0.25
                    + recency
                    + feedback
                )
            result.unified.sort(key=lambda x: x["combined_score"], reverse=True)
            result.unified = result.unified[:limit]

            # Track access count ONLY for memories actually returned to the
            # caller. Counting the whole candidate pool (3x limit) inflated
            # access_count for memories nobody ever saw, which silently
            # fast-tracked them through the L3/L4/L5 promotion thresholds.
            returned_ids = [item["memory_id"] for item in result.unified]
            if returned_ids:
                self._semantic.batch_increment_access_count(returned_ids)

            # Warm L1 with the top returned hit
            if result.unified:
                self._push_hot(result.unified[0]["content"])

        return result

    # ── Auto-Consolidation (background thread) ─────────────────────

    def _start_consolidation(self) -> None:
        self._consolidation_thread = threading.Thread(
            target=self._consolidation_loop,
            daemon=True,
            name="engram-consolidation",
        )
        self._consolidation_thread.start()

    def _consolidation_loop(self) -> None:
        """Background loop: decay old memories, merge near-duplicates, prune cruft."""
        while not self._consolidation_stop.is_set():
            # Wait for the interval (check stop every 5s for responsive shutdown)
            waited = 0
            while waited < _CONSOLIDATION_INTERVAL:
                if self._consolidation_stop.wait(5):
                    return  # stop signalled
                waited += 5

            try:
                self._run_consolidation_tick()
            except Exception:
                pass  # never let the loop die

            # True consolidation (LLM distillation) and snapshots run on
            # their own cadences; both are best-effort and optional.
            now_ts = time.time()
            try:
                if (llm_configured_interval := float(os.environ.get(
                        "ENGRAM_SUMMARIZE_INTERVAL_HOURS", "6"))) > 0 and \
                        now_ts - self._last_summarize_ts >= llm_configured_interval * 3600:
                    self._last_summarize_ts = now_ts
                    report = self.summarize_episodes()
                    if report.get("reflections_created"):
                        logger.info("consolidation summarized: %s", report)
            except Exception:
                pass
            try:
                snap_hours = float(os.environ.get("ENGRAM_SNAPSHOT_INTERVAL_HOURS", "24"))
                if snap_hours > 0 and now_ts - self._last_snapshot_ts >= snap_hours * 3600:
                    self._last_snapshot_ts = now_ts
                    self.snapshot()
            except Exception:
                pass

    def _promote_memory(self, mem_id: str, meta: dict, importance: float, access_count: int) -> None:
        """Promote a memory to higher layers based on frequency and importance."""
        # Feedback gate: retrieval frequency alone isn't value. A memory
        # with net-negative feedback never promotes, and archived
        # memories are out of the running entirely.
        if meta.get("archived"):
            return
        if int(meta.get("unhelpful_count", 0)) > int(meta.get("helpful_count", 0)):
            return
        cat = meta.get("category", "general")
        # Don't re-promote already-promoted memories
        if cat.startswith("L3_") or cat.startswith("L4_") or cat.startswith("L5_"):
            return

        # High importance gate: anything >= threshold gets at least L3
        if importance >= _HIGH_IMPORTANCE_BOOST and access_count < _L3_MIN_RECALLS:
            access_count = _L3_MIN_RECALLS  # boost to L3 threshold

        if access_count >= _L5_MIN_RECALLS and importance >= _L5_MIN_IMPORTANCE:
            # Promote to L5 (reflection)
            new_cat = f"L5_reflection_{cat}"
            meta["importance"] = min(1.0, importance + 0.1)
        elif access_count >= _L4_MIN_RECALLS and importance >= _L4_MIN_IMPORTANCE:
            # Promote to L4 (episodic)
            new_cat = f"L4_episodic_{cat}"
            meta["importance"] = min(1.0, importance + 0.05)
        elif access_count >= _L3_MIN_RECALLS and importance >= _L3_MIN_IMPORTANCE:
            # Promote to L3 (procedural)
            new_cat = f"L3_procedural_{cat}"
        else:
            return  # Not eligible for promotion

        meta["category"] = new_cat
        try:
            self._semantic.collection.update(ids=[mem_id], metadatas=[meta])
        except Exception:
            pass

    def _run_consolidation_tick(self) -> None:
        """One tick of auto-consolidation. Decays old, purges cruft, promotes hot."""
        # Get ALL memories from ChromaDB
        all_data = self._semantic.collection.get(include=["metadatas"])
        if not all_data or not all_data["ids"]:
            return

        now = datetime.now()

        for i, mem_id in enumerate(all_data["ids"]):
            try:
                self._consolidate_one(all_data, i, mem_id, now)
            except Exception:
                # One malformed record (bad timestamp, corrupt metadata)
                # must not abort the tick for every other memory.
                continue

    def _consolidate_one(self, all_data: dict, i: int, mem_id: str, now: datetime) -> None:
        """Decay/purge/promote a single memory. May raise on corrupt data."""
        meta = (all_data["metadatas"] or [{}])[i] or {}

        # Parse created_at (malformed values raise → caught per-item above)
        created_str = meta.get("created_at", "")
        created = datetime.fromisoformat(created_str) if created_str else now
        age_days = (now - created).total_seconds() / 86400

        importance = float(meta.get("importance", 0.5))
        access_count = int(meta.get("access_count", 0))

        # Decay runs on IDLE time — days since last access — not age.
        # Age-based decay punished memories that were old but in daily
        # use, and the access_count>=5 exemption made stale-but-once-
        # popular memories immortal.
        last_access_str = meta.get("last_accessed_at", "")
        if last_access_str:
            last_access = datetime.fromisoformat(last_access_str)
            idle_days = (now - last_access).total_seconds() / 86400
            decay_eligible = idle_days > _DECAY_DAYS
        else:
            # Legacy memory with no access stamp yet (pre-upgrade store,
            # or never recalled). Fall back to the old created_at +
            # access_count heuristic so an upgrade doesn't mass-decay
            # frequently-used memories before they earn a stamp.
            idle_days = age_days
            decay_eligible = age_days > _DECAY_DAYS and access_count < 5

        if decay_eligible:
            decay_factor = max(0.0, 1.0 - (idle_days - _DECAY_DAYS) / 90.0)
            new_importance = importance * decay_factor
            if new_importance < _MIN_IMPORTANCE:
                # Purge — MUST go through forget() so the keyword index
                # is deleted in lockstep. A raw collection.delete leaves
                # an orphan FTS5 row that keeps matching in hybrid
                # recall and wastes keyword-rescue slots on dead IDs.
                self._semantic.forget(mem_id)
                return  # deleted — don't fall through to promotion
            elif new_importance < importance - 0.02:
                try:
                    self._semantic.collection.update(
                        ids=[mem_id],
                        metadatas=[{**meta, "importance": new_importance}],
                    )
                except Exception:
                    pass
            # A memory idle past the decay window is stale by definition
            # — it must not ALSO promote this tick. (Previously promotion
            # ran with the pre-decay importance and clobbered the decay
            # write with a higher stale value.)
            return

        # Promotion check: frequently-recalled memories move up layers
        if age_days < 60:  # Only promote memories less than 60 days old
            self._promote_memory(mem_id, meta, importance, access_count)

    # ── Lifecycle ──────────────────────────────────────────────────

    def trigger_consolidation(self) -> dict:
        """Manually trigger a consolidation tick. Returns counts."""
        before = self._semantic.count()
        self._run_consolidation_tick()
        after = self._semantic.count()
        return {
            "status": "done",
            "before": before,
            "after": after,
            "purged": before - after,
            "note": "decay + prune run",
        }

    def forget(self, memory_id: str) -> bool:
        if memory_id == "hot_cache":
            with self._l1_lock:
                self._hot_cache.clear()
            return True
        result = self._semantic.forget(memory_id)
        if result:
            self._stats_cache = None  # invalidate cache after write
        return result

    def budget_report(self) -> dict:
        budget = TokenBudget(max_chars=self.budget_max_chars)
        return budget.report()

    # stats() does two full-store scans (layer counts + category list).
    # /health calls it on every probe, so cache the scan results briefly.
    _STATS_TTL_SECONDS = 30.0

    def stats(self) -> Dict[str, Any]:
        cached = getattr(self, "_stats_cache", None)
        now_ts = time.time()
        if cached and now_ts - cached[0] < self._STATS_TTL_SECONDS:
            s = dict(cached[1])
            layer_counts = dict(cached[2])
        else:
            s = self._semantic.stats()
            layer_counts = {"L2_semantic": 0, "L3_procedural": 0, "L4_episodic": 0, "L5_reflection": 0}
            try:
                all_data = self._semantic.collection.get(include=["metadatas"])
                if all_data and all_data["metadatas"]:
                    for m in all_data["metadatas"]:
                        cat = (m or {}).get("category", "")
                        if cat.startswith("L3_"): layer_counts["L3_procedural"] += 1
                        elif cat.startswith("L4_"): layer_counts["L4_episodic"] += 1
                        elif cat.startswith("L5_"): layer_counts["L5_reflection"] += 1
                        else: layer_counts["L2_semantic"] += 1
            except Exception:
                pass
            self._stats_cache = (now_ts, dict(s), dict(layer_counts))
        # Live (cheap) values are never cached
        layer_counts = {"L1_hot": len(self._hot_cache), **layer_counts}
        return {
            "semantic_index": s,
            "layers": layer_counts,
            "hot_cache_size": len(self._hot_cache),
            "budget_max_chars": self.budget_max_chars,
            "persist_dir": self.persist_dir,
            "consolidation": {
                "enabled": self._consolidation_enabled,
                "thread_alive": (
                    self._consolidation_thread is not None
                    and self._consolidation_thread.is_alive()
                ),
                "interval_seconds": _CONSOLIDATION_INTERVAL,
                "decay_days": _DECAY_DAYS,
            },
        }

    def close(self) -> None:
        """Graceful shutdown: stop consolidation, save L1, release resources."""
        # Stop consolidation thread
        if self._consolidation_enabled:
            self._consolidation_stop.set()
            if self._consolidation_thread and self._consolidation_thread.is_alive():
                self._consolidation_thread.join(timeout=3)

        # Persist L1 hot cache
        self._save_l1()

        # Release ChromaDB
        self._semantic.close()

    def clear(self) -> None:
        self._semantic.clear()
        self._stats_cache = None  # a reset must show immediately
        with self._l1_lock:
            self._hot_cache.clear()
