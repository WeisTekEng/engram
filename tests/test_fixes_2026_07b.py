"""Tests for the July 2026-B fix round.

Covers:
  F1  purge keeps the keyword index in sync
  F2  last_accessed_at stamping + idle-based decay (with legacy fallback)
  F3  stats() TTL cache (+ invalidation on clear)
  F4  semantic clustering in summarize_episodes
  F5  dedup merge preserves variants and keeps them keyword-searchable
  F6  constant-time auth compare (behavioral: still accepts/rejects)

Uses a deterministic stub embedder so the suite runs without
sentence-transformers or a model download. Only chromadb is required.
"""

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engram.utils.embedding import EmbeddingResult


class StubEmbedder:
    """Deterministic bag-of-words embedder. Similar word sets => high cosine."""

    model_name = "stub-embedder-v1"
    dimensions = 64

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dimensions)
        for tok in text.lower().split():
            v[hash(tok) % self.dimensions] += 1.0
        n = np.linalg.norm(v)
        return v / n if n > 0 else v

    def embed(self, texts):
        return [
            EmbeddingResult(text=t, vector=self._vec(t),
                            model_name=self.model_name,
                            dimensions=self.dimensions)
            for t in texts
        ]

    def embed_single(self, text):
        return self.embed([text])[0]


@pytest.fixture()
def eng(tmp_path):
    from engram.core import Engram
    e = Engram(persist_dir=str(tmp_path), embedding_model=StubEmbedder(),
               auto_bootstrap=False, enable_consolidation=False)
    yield e
    e.close()


def _set_meta(eng, mem_id, **kv):
    got = eng._semantic.collection.get(ids=[mem_id], include=["metadatas"])
    meta = dict(got["metadatas"][0])
    meta.update(kv)
    eng._semantic.collection.update(ids=[mem_id], metadatas=[meta])


# ── F1: purge syncs keyword index ─────────────────────────────────────

def test_purge_removes_keyword_row(eng):
    mid = eng.remember("temporary junk fact about zzqx flag", importance=0.5)
    assert eng._semantic.keyword_index.count() == 1
    # Age it far past decay with importance low enough to purge, no access
    old = (datetime.now() - timedelta(days=200)).isoformat()
    _set_meta(eng, mid, created_at=old, importance=0.06, access_count=0)
    eng._run_consolidation_tick()
    assert eng._semantic.count() == 0
    assert eng._semantic.keyword_index.count() == 0  # F1: no orphan FTS row


# ── F2: last_accessed_at + idle decay ─────────────────────────────────

def test_recall_stamps_last_accessed(eng):
    mid = eng.remember("jeremy dashboard theme preference dark", importance=0.7)
    eng.recall("dashboard theme preference")
    got = eng._semantic.collection.get(ids=[mid], include=["metadatas"])
    meta = got["metadatas"][0]
    assert meta.get("access_count", 0) >= 1
    assert meta.get("last_accessed_at", "")  # F2a: stamp exists


def test_idle_decay_ignores_creation_age_when_recently_accessed(eng):
    mid = eng.remember("old but actively used memory alpha", importance=0.8)
    old = (datetime.now() - timedelta(days=120)).isoformat()
    _set_meta(eng, mid, created_at=old, access_count=2,
              last_accessed_at=datetime.now().isoformat())
    eng._run_consolidation_tick()
    got = eng._semantic.collection.get(ids=[mid], include=["metadatas"])
    # Old creation date but accessed today → no decay
    assert float(got["metadatas"][0]["importance"]) == pytest.approx(0.8)


def test_stale_high_access_memory_now_decays(eng):
    mid = eng.remember("once popular now stale memory beta", importance=0.8)
    idle = (datetime.now() - timedelta(days=45)).isoformat()
    # Old behavior: access_count >= 5 made this immortal. Now idle wins.
    _set_meta(eng, mid, created_at=idle, access_count=50,
              last_accessed_at=idle, category="general")
    eng._run_consolidation_tick()
    got = eng._semantic.collection.get(ids=[mid], include=["metadatas"])
    assert got["metadatas"], "should decay, not purge, at 45 idle days"
    assert float(got["metadatas"][0]["importance"]) < 0.8


def test_legacy_memory_without_stamp_keeps_old_exemption(eng):
    mid = eng.remember("legacy pre-upgrade memory gamma", importance=0.8)
    old = (datetime.now() - timedelta(days=120)).isoformat()
    got = eng._semantic.collection.get(ids=[mid], include=["metadatas"])
    meta = {k: v for k, v in got["metadatas"][0].items()
            if k != "last_accessed_at"}
    meta.update({"created_at": old, "access_count": 50})
    eng._semantic.collection.update(ids=[mid], metadatas=[meta])
    eng._run_consolidation_tick()
    got = eng._semantic.collection.get(ids=[mid], include=["metadatas"])
    # No stamp + high access count → legacy exemption still protects it
    assert float(got["metadatas"][0]["importance"]) == pytest.approx(0.8)


# ── F3: stats cache ───────────────────────────────────────────────────

def test_stats_cached_and_invalidated_on_clear(eng):
    eng.remember("stats cache probe memory one two three")
    s1 = eng.stats()
    assert s1["semantic_index"]["total_memories"] == 1
    # Write invalidates the cache — immediately visible
    eng.remember("another completely different unrelated memory xkcd")
    s2 = eng.stats()
    assert s2["semantic_index"]["total_memories"] == 2
    eng.clear()
    s3 = eng.stats()  # clear() invalidates
    assert s3["semantic_index"]["total_memories"] == 0


# ── F4: semantic clustering in consolidation ──────────────────────────

def test_summarize_clusters_semantically(eng, monkeypatch):
    from engram.utils import llm as llm_mod
    monkeypatch.setenv("ENGRAM_LLM_URL", "http://stub")
    captured = {}

    def fake_chat(prompt, system="", max_tokens=500, temperature=0.2):
        captured["prompt"] = prompt
        return "Distilled reflection about deploy failures on the VPS pipeline."

    monkeypatch.setattr(llm_mod, "chat", fake_chat)

    old = (datetime.now() - timedelta(days=10)).isoformat()
    # 4 related deploy episodes + 3 unrelated one-offs, same category
    related = [
        "deploy failed nginx config reload error pipeline",
        "deploy failed nginx certificate renewal pipeline",
        "deploy pipeline nginx timeout error reload",
        "nginx deploy pipeline failed reload error again",
    ]
    unrelated = [
        "bought new soldering iron for the workbench",
        "kiosk dashboard font looked wrong on monday",
        "atlas suggested renaming the buckets repo",
    ]
    for c in related + unrelated:
        info = eng.remember_with_info(c, category="episodic_general")
        _set_meta(eng, info["memory_id"], created_at=old,
                  category="L4_episodic_general")

    report = eng.summarize_episodes()
    assert report["reflections_created"] == 1
    cluster = report["clusters"][0]
    assert cluster["mode"] == "semantic"
    assert cluster["episodes"] == 4  # only the related ones
    # Unrelated episodes must not be in the LLM prompt
    assert "soldering" not in captured["prompt"]
    # And must remain unarchived
    data = eng._semantic.collection.get(include=["documents", "metadatas"])
    for doc, meta in zip(data["documents"], data["metadatas"]):
        if "soldering" in doc:
            assert not meta.get("archived")


def test_summarize_waits_without_coherent_cluster(eng, monkeypatch):
    from engram.utils import llm as llm_mod
    monkeypatch.setenv("ENGRAM_LLM_URL", "http://stub")
    monkeypatch.setattr(llm_mod, "chat", lambda *a, **k: "should not be called")
    old = (datetime.now() - timedelta(days=10)).isoformat()
    # 6 mutually unrelated episodes: gate met, no cluster, backlog < 12
    for c in [
        "purple giraffe umbrella", "sqlite vacuum thursday",
        "coffee grinder burr replacement", "radar antenna alignment notes",
        "birthday cake recipe frosting", "gitlab runner cache eviction",
    ]:
        info = eng.remember_with_info(c, category="episodic_general")
        _set_meta(eng, info["memory_id"], created_at=old,
                  category="L4_episodic_general")
    report = eng.summarize_episodes()
    assert report["reflections_created"] == 0
    assert report["clusters"] == []  # waiting for coherence


# ── F5: dedup variant preservation ────────────────────────────────────

def test_dedup_merge_keeps_variant_and_keyword_match(eng):
    a = "jeremy prefers dark mode dashboards theme"
    b = "jeremy prefers dark mode dashboards theme especially teal accents"
    i1 = eng.remember_with_info(a, category="user_preference")
    i2 = eng.remember_with_info(b, category="user_preference")
    assert i2["merged"] is True and i2["memory_id"] == i1["memory_id"]
    got = eng._semantic.collection.get(ids=[i1["memory_id"]],
                                       include=["metadatas"])
    variants = got["metadatas"][0].get("content_variants", "")
    assert "teal accents" in variants  # F5: new phrasing preserved
    # Variant tokens are keyword-searchable via the refreshed FTS row
    kw = eng._semantic.keyword_index.search("teal accents")
    assert kw and kw[0][0] == i1["memory_id"]


def test_dedup_variant_capped(eng):
    base = "recurring fact about the radar monitor serial port baud"
    i1 = eng.remember_with_info(base, category="general")
    for n in range(40):
        eng.remember_with_info(
            f"{base} rate attempt {n} " + ("x" * 100), category="general")
    got = eng._semantic.collection.get(ids=[i1["memory_id"]],
                                       include=["metadatas"])
    variants = got["metadatas"][0].get("content_variants", "")
    assert len(variants) <= 2000


# ── F6: auth still works with constant-time compare ───────────────────

def test_auth_accept_reject(monkeypatch):
    from engram import server as server_mod

    class FakeHandler:
        _track_error = staticmethod(lambda *a, **k: None)
        _json = staticmethod(lambda *a, **k: None)
        headers = {}
    h = FakeHandler()
    monkeypatch.setenv("ENGRAM_AUTH_TOKEN", "sekrit")
    h.headers = {"Authorization": "Bearer sekrit"}
    assert server_mod._Handler._check_auth(h, "/recall") is True
    h.headers = {"Authorization": "Bearer wrong"}
    assert server_mod._Handler._check_auth(h, "/recall") is False
    assert server_mod._Handler._check_auth(h, "/health") is True
