

"""Engram core — the main memory orchestrator.

Ties together all 5 layers with token-aware retrieval,
auto-consolidation, dedup, and L1 persistence.
"""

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
        self._junk_purged_count: int = 0

    # ── L1 Persistence ─────────────────────────────────────────────

    def _l1_path(self) -> str:
        return os.path.join(self.persist_dir, _L1_PERSIST_FILE)

    def _save_l1(self) -> None:
        """Dump hot cache to disk."""
        try:
            path = self._l1_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                json.dump(self._hot_cache, f)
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

    # ── Junk Detection ─────────────────────────────────────────────

    @staticmethod
    def _is_junk_content(content: str) -> bool:
        """Check if content is likely junk (auto-generated artifacts, test debris, etc.)."""
        if not content or not content.strip():
            return True
        c = content.strip()
        cl = c.lower()

        # Bare markdown headers (skill index artifacts)
        if cl.startswith("# ") and len(c) < 50 and "\n" not in c:
            return True

        # Pure junk strings
        junk_words = {"test", "dummy", "garbage", "aaaa", "aaa"}
        if cl in junk_words:
            return True
        if len(c) < 15 and cl.startswith("test"):
            return True
        if len(c) > 2 and all(ch.upper() == "A" or ch in " \n\r\t" for ch in c):
            return True

        # Terminal loading bar artifacts
        if "loading weights" in cl and "100%" in cl:
            return True
        if cl.startswith("batches") and "|" in c and "%" in c:
            return True

        return False

    # ── Dedup-on-Write ─────────────────────────────────────────────

    def _find_duplicate(self, content: str) -> Optional[SearchResult]:
        """Check if semantically similar content already exists."""
        results = self._semantic.recall(
            query=content,
            limit=1,
            min_score=_DEDUP_THRESHOLD,
        )
        return results[0] if results else None

    def _push_hot(self, content: str) -> None:
        """Push into L1, pruning at capacity. Skips duplicates."""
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
    ) -> dict:
        """Store a memory, returning full merge/dedup metadata.

        Returns dict with:
          - memory_id: str
          - merged: bool — True if merged into existing, False if new
          - new_importance: float — resulting importance after merge (if merged)
          - rejected: bool — True if content was detected as junk and NOT stored
        """
        # Reject junk at write time
        if self._is_junk_content(content):
            return {
                "memory_id": "",
                "merged": False,
                "rejected": True,
                "reason": "junk_detected",
            }

        self._push_hot(content)

        dup = self._find_duplicate(content)
        if dup:
            existing = dup.memory
            new_importance = max(existing.importance, importance)
            new_importance = min(1.0, new_importance + 0.05)
            self._semantic.update_importance(existing.id, new_importance)
            self._dedup_merged_count += 1
            return {
                "memory_id": existing.id,
                "merged": True,
                "new_importance": new_importance,
            }

        if layer == 1:
            return {"memory_id": "hot_cache", "merged": False}
        elif layer == 2:
            mid = self._semantic.remember(content, category, importance, metadata)
        else:
            mid = self._semantic.remember(
                content, category=f"L{layer}_{category}", importance=importance,
                metadata=metadata
            )
        return {"memory_id": mid, "merged": False}

    # ── Unified Recall ─────────────────────────────────────────────

    def recall(
        self,
        query: str,
        layers: Optional[List[int]] = None,
        limit: int = 10,
        min_score: float = 0.3,
        category_filter: Optional[str] = None,
    ) -> RecallResult:
        """Retrieve memories across all requested layers with unified ranking.

        When layers is None, ALL layers (1-5) are queried and results are
        merged into a single ranked list in ``unified``.  The per-layer
        buckets (hot_cache, semantic_hits, etc.) are still populated for
        backwards compat.

        Args:
            category_filter: If provided, only return memories whose category
                exactly matches this string. Used for per-profile isolation
                (e.g. "profile_vulcan").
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
            all_hot = list(self._hot_cache[-_HOT_CACHE_RETURN:])
            result.hot_cache = [
                h for h in all_hot
                if any(w in h.lower() for w in query_words if len(w) > 2)
            ] if query_words else all_hot

        # Layers 2-5: Query ChromaDB, then bucket + unify
        if any(l in layers for l in (2, 3, 4, 5)):
            # Get a generous pool to cover all layers
            pool_limit = max(limit * 3, 30)
            all_hits = self._semantic.recall(query, limit=pool_limit, min_score=min_score, category_filter=category_filter)

            for hit in all_hits:
                cat = hit.memory.category

                if cat.startswith("L3_"):
                    getattr(result, _CAT_BUCKETS["L3_"]).append(hit.memory.content)
                    result.unified.append({
                        "content": hit.memory.content,
                        "score": hit.score,
                        "layer": "procedural",
                        "category": cat[3:],
                        "importance": hit.memory.importance,
                        "memory_id": hit.memory.id,
                        "metadata": hit.memory.metadata or {},
                    })
                elif cat.startswith("L4_"):
                    getattr(result, _CAT_BUCKETS["L4_"]).append(hit.memory.content)
                    result.unified.append({
                        "content": hit.memory.content,
                        "score": hit.score,
                        "layer": "episodic",
                        "category": cat[3:],
                        "importance": hit.memory.importance,
                        "memory_id": hit.memory.id,
                        "metadata": hit.memory.metadata or {},
                    })
                elif cat.startswith("L5_"):
                    getattr(result, _CAT_BUCKETS["L5_"]).append(hit.memory.content)
                    result.unified.append({
                        "content": hit.memory.content,
                        "score": hit.score,
                        "layer": "reflection",
                        "category": cat[3:],
                        "importance": hit.memory.importance,
                        "memory_id": hit.memory.id,
                        "metadata": hit.memory.metadata or {},
                    })
                else:
                    # Layer 2 (no prefix)
                    result.semantic_hits.append(hit)
                    result.unified.append({
                        "content": hit.memory.content,
                        "score": hit.score,
                        "layer": "memory (" + cat + ")",
                        "category": cat,
                        "importance": hit.memory.importance,
                        "memory_id": hit.memory.id,
                        "metadata": hit.memory.metadata or {},
                    })

            # Sort unified by combined score: semantic_score * 0.6 + importance * 0.4
            for item in result.unified:
                item["combined_score"] = (
                    item["score"] * 0.6 + item["importance"] * 0.4
                )
            result.unified.sort(key=lambda x: x["combined_score"], reverse=True)
            result.unified = result.unified[:limit]

            # Track access count for all hits in one batch (O(2) I/O instead of O(2N))
            if all_hits:
                self._semantic.batch_increment_access_count([h.memory.id for h in all_hits])

            # Warm L1 with the top hit
            if all_hits:
                self._push_hot(all_hits[0].memory.content)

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

    def _promote_memory(self, mem_id: str, meta: dict, importance: float, access_count: int) -> None:
        """Promote a memory to higher layers based on frequency and importance."""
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
        from .layers.semantic_index import Memory

        # Get ALL memories from ChromaDB
        all_data = self._semantic.collection.get(include=["metadatas", "documents"])
        if not all_data or not all_data["ids"]:
            return

        now = datetime.now()
        decayed = 0
        purged = 0
        junk_purged = 0

        for i, mem_id in enumerate(all_data["ids"]):
            meta = (all_data["metadatas"] or [{}])[i] or {}
            doc = (all_data["documents"] or [""])[i] or ""

            # Junk detection: purge obviously bad content regardless of age/importance
            if self._is_junk_content(doc):
                try:
                    self._semantic.collection.delete(ids=[mem_id])
                    junk_purged += 1
                    self._junk_purged_count += 1
                    continue
                except Exception:
                    pass

            # Parse created_at
            created_str = meta.get("created_at", "")
            created = datetime.fromisoformat(created_str) if created_str else now
            age_days = (now - created).total_seconds() / 86400

            importance = float(meta.get("importance", 0.5))
            access_count = int(meta.get("access_count", 0))

            # Decay: after DECAY_DAYS, reduce importance
            if age_days > _DECAY_DAYS and access_count < 5:
                decay_factor = max(0.0, 1.0 - (age_days - _DECAY_DAYS) / 90.0)
                new_importance = importance * decay_factor
                if new_importance < _MIN_IMPORTANCE:
                    # Purge
                    try:
                        self._semantic.collection.delete(ids=[mem_id])
                        purged += 1
                    except Exception:
                        pass
                elif new_importance < importance - 0.02:
                    try:
                        self._semantic.collection.update(
                            ids=[mem_id],
                            metadatas=[{**meta, "importance": new_importance}],
                        )
                        decayed += 1
                    except Exception:
                        pass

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
            "note": "decay + prune + junk cleanup run",
        }

    def forget(self, memory_id: str) -> bool:
        if memory_id == "hot_cache":
            self._hot_cache.clear()
            return True
        return self._semantic.forget(memory_id)

    def get_memory(self, memory_id: str) -> Optional[dict]:
        """Fetch a single memory with full metadata by ID."""
        if memory_id == "hot_cache":
            return {"content": "\n".join(self._hot_cache[-20:]), "layer": "hot_cache", "category": "hot_cache"}
        return self._semantic.get_memory(memory_id)

    def budget_report(self) -> dict:
        budget = TokenBudget(max_chars=self.budget_max_chars)
        return budget.report()

    def stats(self) -> Dict[str, Any]:
        s = self._semantic.stats()
        # Count memories per layer
        layer_counts = {"L1_hot": len(self._hot_cache), "L2_semantic": 0, "L3_procedural": 0, "L4_episodic": 0, "L5_reflection": 0}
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

    def get_distribution(self) -> dict:
        """Return importance score distribution across all memories."""
        buckets = {f"{i*10}-{(i+1)*10}%": 0 for i in range(10)}
        total = 0
        try:
            all_data = self._semantic.collection.get(include=["metadatas"])
            if all_data and all_data["metadatas"]:
                for m in all_data["metadatas"]:
                    imp = float((m or {}).get("importance", 0.5))
                    idx = min(int(imp * 10), 9)
                    key = f"{idx*10}-{(idx+1)*10}%"
                    buckets[key] = buckets.get(key, 0) + 1
                    total += 1
        except Exception:
            pass
        return {"buckets": buckets, "total": total}

    def get_entities(self) -> dict:
        """Extract entity-relationship data from memory metadata tags and categories."""
        nodes = {}  # id -> {id, label, type, count}
        edges = []  # {source, target, weight}
        category_nodes = {}
        tag_nodes = {}
        try:
            all_data = self._semantic.collection.get(include=["metadatas", "documents"])
            if all_data and all_data["metadatas"]:
                for i, meta in enumerate(all_data["metadatas"]):
                    meta = meta or {}
                    cat = meta.get("category", "general")
                    cat_clean = cat.split("_")[-1] if "_" in cat else cat
                    cat_id = f"cat:{cat_clean}"
                    if cat_id not in category_nodes:
                        category_nodes[cat_id] = {"id": cat_id, "label": cat_clean, "type": "category", "count": 0}
                    category_nodes[cat_id]["count"] += 1

                    # Extract tags from metadata
                    tags_str = meta.get("tags", "")
                    if tags_str:
                        for tag in tags_str.split(","):
                            tag = tag.strip()
                            if tag:
                                tag_id = f"tag:{tag}"
                                if tag_id not in tag_nodes:
                                    tag_nodes[tag_id] = {"id": tag_id, "label": tag, "type": "tag", "count": 0}
                                tag_nodes[tag_id]["count"] += 1
                                # Edge: tag <-> category
                                edges.append({"source": tag_id, "target": cat_id, "weight": 1})
        except Exception:
            pass
        # Merge nodes
        all_nodes = {}
        for n in {**category_nodes, **tag_nodes}.values():
            all_nodes[n["id"]] = n
        # Dedup edges
        edge_key = {}
        for e in edges:
            key = f"{e['source']}||{e['target']}"
            edge_key[key] = edge_key.get(key, 0) + 1
        deduped_edges = [{"source": k.split("||")[0], "target": k.split("||")[1], "weight": v} for k, v in edge_key.items()]
        return {"nodes": list(all_nodes.values()), "edges": deduped_edges}

    def get_profiles(self) -> list:
        """List unique profile names found in memory categories.

        Scans metadata for 'profile' field or category prefixes matching profile_<name>.
        Returns sorted list of {name, memory_count} dicts.
        """
        profiles: dict[str, int] = {}
        try:
            all_data = self._semantic.collection.get(include=["metadatas"])
            if all_data and all_data["metadatas"]:
                for meta in all_data["metadatas"]:
                    meta = meta or {}
                    # Check explicit 'profile' metadata field
                    p = meta.get("profile", "")
                    if p and p not in ("", "hermes"):
                        profiles[p] = profiles.get(p, 0) + 1
                    # Also check category for profile_ prefix
                    cat = meta.get("category", "")
                    if cat.startswith("profile_"):
                        pname = cat.split("profile_", 1)[1].split("/")[0]
                        if pname:
                            profiles[pname] = profiles.get(pname, 0) + 1
        except Exception:
            pass
        result = [{"name": k, "memory_count": v} for k, v in profiles.items()]
        result.sort(key=lambda x: -x["memory_count"])
        return result

    def get_entities(self, category_filter: Optional[str] = None) -> dict:
        """Extract entity-relationship data from memory metadata tags and categories.

        Args:
            category_filter: Optional category prefix to filter memories by (e.g. "profile_vulcan").
        """
        nodes = {}  # id -> {id, label, type, count}
        edges = []  # {source, target, weight}
        category_nodes = {}
        tag_nodes = {}
        try:
            all_data = self._semantic.collection.get(include=["metadatas", "documents"])
            if all_data and all_data["metadatas"]:
                for i, meta in enumerate(all_data["metadatas"]):
                    meta = meta or {}
                    cat = meta.get("category", "general")
                    # Apply category filter if set
                    if category_filter and not cat.startswith(category_filter):
                        continue
                    cat_clean = cat.split("_")[-1] if "_" in cat else cat
                    cat_id = f"cat:{cat_clean}"
                    if cat_id not in category_nodes:
                        category_nodes[cat_id] = {"id": cat_id, "label": cat_clean, "type": "category", "count": 0}
                    category_nodes[cat_id]["count"] += 1

                    # Extract tags from metadata
                    tags_str = meta.get("tags", "")
                    if tags_str:
                        for tag in tags_str.split(","):
                            tag = tag.strip()
                            if tag:
                                tag_id = f"tag:{tag}"
                                if tag_id not in tag_nodes:
                                    tag_nodes[tag_id] = {"id": tag_id, "label": tag, "type": "tag", "count": 0}
                                tag_nodes[tag_id]["count"] += 1
                                # Edge: tag <-> category
                                edges.append({"source": tag_id, "target": cat_id, "weight": 1})
        except Exception:
            pass
        # Merge nodes
        all_nodes = {}
        for n in {**category_nodes, **tag_nodes}.values():
            all_nodes[n["id"]] = n
        # Dedup edges
        edge_key = {}
        for e in edges:
            key = f"{e['source']}||{e['target']}"
            edge_key[key] = edge_key.get(key, 0) + 1
        deduped_edges = [{"source": k.split("||")[0], "target": k.split("||")[1], "weight": v} for k, v in edge_key.items()]
        return {"nodes": list(all_nodes.values()), "edges": deduped_edges}

    def get_related(self, memory_id: str, limit: int = 10) -> list:
        """Find related memories by using the memory's content as a query."""
        mem = self.get_memory(memory_id)
        if not mem or not mem.get("content"):
            return []
        result = self.recall(
            query=mem["content"],
            limit=limit + 1,  # +1 to account for self-match
            min_score=0.1,
        )
        # Filter out the memory itself
        related = []
        for item in result.unified:
            if item.get("memory_id") != memory_id and item.get("content") != mem.get("content"):
                related.append(item)
                if len(related) >= limit:
                    break
        return related

    def get_session_timeline(self, limit: int = 50) -> list:
        items = self._semantic.list_by_category("L4_", limit=200)
        sessions = {}
        seen_content = set()
        for item in items:
            if item["content"] in seen_content:
                continue
            seen_content.add(item["content"])
            meta = item.get("metadata", {})
            ts = meta.get("timestamp", "")
            outcome = meta.get("outcome", "")
            decisions = meta.get("decisions", "")
            title = meta.get("title", "")
            sid = meta.get("session_id", "")
            date_key = ts[:10] if ts else "unknown"

            if date_key not in sessions:
                sessions[date_key] = {"date": date_key, "sessions": [], "count": 0}
            sessions[date_key]["sessions"].append({
                "title": title or item["content"][:80],
                "content": item["content"][:300],
                "outcome": outcome,
                "decisions": decisions.split(",") if decisions else [],
                "session_id": sid,
                "timestamp": ts,
            })
            sessions[date_key]["count"] += 1

        sorted_dates = sorted(sessions.keys(), reverse=True)
        return [sessions[d] for d in sorted_dates[:limit]]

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
        self._hot_cache.clear()
