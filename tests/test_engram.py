"""Tests for Engram core and Semantic Index."""



import pytest

import tempfile

import os

import sys



# Add parent to path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))





class TestSemanticIndex:

    """Test Layer 2: Semantic Index with ChromaDB."""



    def test_remember_and_count(self):

        from engram.layers.semantic_index import SemanticIndex

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            index = SemanticIndex(persist_dir=tmpdir)

            assert index.count() == 0



            id1 = index.remember("Jeremy prefers dark mode", category="user_preference")

            assert index.count() == 1

            assert len(id1) == 16  # SHA256 truncated



    def test_recall_finds_relevant(self):

        from engram.layers.semantic_index import SemanticIndex

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            index = SemanticIndex(persist_dir=tmpdir)



            index.remember("Jeremy prefers dark mode on all dashboards", category="user_preference", importance=0.9)

            index.remember("The Buckets app uses Tailscale on port 5174", category="environment")

            index.remember("PHP Composer is a package manager", category="general")



            results = index.recall("What theme does Jeremy like for dashboards?")

            assert len(results) > 0

            # The dark mode memory should be top hit

            assert "dark mode" in results[0].memory.content.lower()

            assert results[0].score > 0.3



    def test_recall_irrelevant_scores_low(self):

        from engram.layers.semantic_index import SemanticIndex

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            index = SemanticIndex(persist_dir=tmpdir)



            index.remember("Jeremy likes dark mode", category="user_preference")

            index.remember("Use port 5174 for Tailscale", category="environment")



            # Search for something completely different

            results = index.recall("How to bake a chocolate cake?")

            # Either returns nothing or has low scores

            for r in results:

                assert r.score < 0.7  # Shouldn't be super confident



    def test_forget(self):

        from engram.layers.semantic_index import SemanticIndex

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            index = SemanticIndex(persist_dir=tmpdir)

            memory_id = index.remember("Test memory")

            assert index.count() == 1

            assert index.forget(memory_id)

            assert index.count() == 0



    def test_persistence(self):

        from engram.layers.semantic_index import SemanticIndex

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            # Create and add

            index1 = SemanticIndex(persist_dir=tmpdir)

            index1.remember("Persistent memory test")

            del index1



            # Reopen and verify

            index2 = SemanticIndex(persist_dir=tmpdir)

            assert index2.count() == 1



    def test_batch_remember(self):

        from engram.layers.semantic_index import SemanticIndex

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            index = SemanticIndex(persist_dir=tmpdir)

            ids = index.batch_remember([

                {"content": "Memory A", "category": "test"},

                {"content": "Memory B", "category": "test"},

                {"content": "Memory C", "category": "test"},

            ])

            assert len(ids) == 3

            assert index.count() == 3



    def test_category_filter(self):

        from engram.layers.semantic_index import SemanticIndex

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            index = SemanticIndex(persist_dir=tmpdir)

            index.remember("Dark mode preference", category="user_preference")

            index.remember("Tailscale IP 100.104.70.8", category="environment")

            index.remember("PostgreSQL 16 for database", category="environment")



            results = index.recall("network config", category_filter="environment")

            assert len(results) > 0

            for r in results:

                assert r.memory.category == "environment"





class TestTokenBudget:

    """Test token budget allocation."""



    def test_allocation(self):

        from engram.utils.token_budget import TokenBudget

        budget = TokenBudget(max_chars=2000)

        allocs = budget.allocate()

        assert len(allocs) == 5

        assert sum(a.allocated_chars for a in allocs) == 2000



    def test_consume_and_report(self):

        from engram.utils.token_budget import TokenBudget

        budget = TokenBudget(max_chars=1000)

        budget.allocate()

        

        # Layer 2 gets 60% = 600 chars

        assert budget.consume(2, 200)  # Should fit

        assert not budget.consume(2, 500)  # Should exceed



        report = budget.report()

        assert report["max_chars"] == 1000

        assert report["total_used"] == 200





class TestEngramCore:

    """Test the main Engram orchestrator."""



    def test_remember_and_recall(self):

        from engram import Engram

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)



            engram.remember("Jeremy prefers dark mode", category="user_preference", importance=0.9)

            engram.remember("Buckets app runs on port 5174", category="environment")



            recall = engram.recall("dashboard theme preference")

            assert len(recall.semantic_hits) > 0



    def test_hot_cache(self):

        from engram import Engram

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)



            engram.remember("Current task: refactoring dashboard", layer=1)

            engram.remember("Active branch: feat/react-refactor", layer=1)



            recall = engram.recall("dashboard refactor", layers=[1])

            assert len(recall.hot_cache) > 0



    def test_format_for_prompt(self):

        from engram import Engram

        from engram.utils.token_budget import TokenBudget

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)



            engram.remember("Jeremy prefers dark mode", category="user_preference")

            engram.remember("Active task: refactor", layer=1)



            recall = engram.recall("dashboard theme")

            budget = TokenBudget(max_chars=2000)

            formatted = recall.format_for_prompt(budget)



            assert isinstance(formatted, str)

            assert len(formatted) > 0



    def test_stats(self):

        from engram import Engram

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            engram.remember("test memory")

            stats = engram.stats()

            assert "semantic_index" in stats

            assert stats["semantic_index"]["total_memories"] == 1





if __name__ == "__main__":

    pytest.main([__file__, "-v", "--tb=short"])



class TestPromotionThresholds:

    """Phase 1: Promotion threshold boundary-condition tests."""



    def test_no_promotion_below_l3_threshold(self):

        """Memory at exactly min_recalls-1/min_importance does NOT promote."""

        from engram import Engram

        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            mem_id = engram.remember("Test skill pattern", category="skill", importance=0.40)

            # Manually set access_count to 1 (below L3_MIN_RECALLS=2)

            engram._semantic.collection.update(

                ids=[mem_id],

                metadatas=[{"category": "skill", "importance": 0.40, "access_count": 1}]

            )

            meta = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])

            engram._promote_memory(mem_id, meta["metadatas"][0], 0.40, 1)

            # Check category unchanged

            updated = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])

            assert updated["metadatas"][0]["category"] == "skill", (
                f"Should not promote at 1 recall, got {updated['metadatas'][0]['category']}"
            )



    def test_promotion_at_l3_boundary(self):

        """Memory at exactly min_recalls/min_importance DOES promote to L3 prefix."""

        from engram import Engram

        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            mem_id = engram.remember("Test workflow", category="skill", importance=0.40)

            engram._semantic.collection.update(

                ids=[mem_id],

                metadatas=[{"category": "skill", "importance": 0.40, "access_count": 2}]

            )

            meta = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])

            engram._promote_memory(mem_id, meta["metadatas"][0], 0.40, 2)

            updated = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])

            assert updated["metadatas"][0]["category"].startswith("L3_"), (
                f"Should promote to L3, got {updated['metadatas'][0]['category']}"
            )



    def test_no_double_promotion_skip_tier(self):

        """Memory with L3_ prefix is NOT re-promoted (skip guard works)."""

        from engram import Engram

        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            mem_id = engram.remember("Already promoted", category="L3_procedural_skill", importance=0.70)

            engram._semantic.collection.update(

                ids=[mem_id],

                metadatas=[{"category": "L3_procedural_skill", "importance": 0.70, "access_count": 8}]

            )

            meta = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])

            engram._promote_memory(mem_id, meta["metadatas"][0], 0.70, 8)

            updated = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])

            assert updated["metadatas"][0]["category"] == "L3_procedural_skill", (
                "Should not double-promote or skip L4"
            )



    def test_high_importance_boost_to_l3(self):

        """Memory with importance >= 0.8 and access_count < 2 gets free L3 promotion."""

        from engram import Engram

        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            mem_id = engram.remember("Critical insight", category="lesson_learned", importance=0.85)

            engram._semantic.collection.update(

                ids=[mem_id],

                metadatas=[{"category": "lesson_learned", "importance": 0.85, "access_count": 0}]

            )

            meta = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])

            engram._promote_memory(mem_id, meta["metadatas"][0], 0.85, 0)

            updated = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])

            assert updated["metadatas"][0]["category"].startswith("L3_"), (
                f"High importance should boost to L3, got {updated['metadatas'][0]['category']}"
            )



    def test_promotion_tiers_direct_from_l2(self):

        """Promotion jumps directly from L2 to the tier matching access_count."""

        from engram import Engram

        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            

            # L3: 2 recalls at 0.70 importance -> L3

            id3 = engram.remember("Pattern L3", category="skill", importance=0.70)

            engram._semantic.collection.update(

                ids=[id3], metadatas=[{"category": "skill", "importance": 0.70, "access_count": 2}]

            )

            meta3 = engram._semantic.collection.get(ids=[id3], include=["metadatas"])

            engram._promote_memory(id3, meta3["metadatas"][0], 0.70, 2)

            cat3 = engram._semantic.collection.get(ids=[id3], include=["metadatas"])["metadatas"][0]["category"]

            assert cat3.startswith("L3_"), f"2 recalls -> L3, got {cat3}"

            

            # L4: 4 recalls -> skips L3, goes directly L4

            id4 = engram.remember("Pattern L4", category="skill", importance=0.70)

            engram._semantic.collection.update(

                ids=[id4], metadatas=[{"category": "skill", "importance": 0.70, "access_count": 4}]

            )

            meta4 = engram._semantic.collection.get(ids=[id4], include=["metadatas"])

            engram._promote_memory(id4, meta4["metadatas"][0], 0.70, 4)

            cat4 = engram._semantic.collection.get(ids=[id4], include=["metadatas"])["metadatas"][0]["category"]

            assert cat4.startswith("L4_"), f"4 recalls -> L4, got {cat4}"

            

            # L5: 8 recalls -> directly L5

            id5 = engram.remember("Pattern L5", category="skill", importance=0.70)

            engram._semantic.collection.update(

                ids=[id5], metadatas=[{"category": "skill", "importance": 0.70, "access_count": 8}]

            )

            meta5 = engram._semantic.collection.get(ids=[id5], include=["metadatas"])

            engram._promote_memory(id5, meta5["metadatas"][0], 0.70, 8)

            cat5 = engram._semantic.collection.get(ids=[id5], include=["metadatas"])["metadatas"][0]["category"]

            assert cat5.startswith("L5_"), f"8 recalls -> L5, got {cat5}"



class TestDecayAndPurge:

    """Phase 6: Consolidation decay and purge paths."""



    def test_decay_reduces_old_memory_importance(self):

        """Memory past DECAY_DAYS with low access_count has importance reduced."""

        from engram import Engram

        from datetime import datetime, timedelta

        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            old_date = (datetime.now() - timedelta(days=40)).isoformat()

            mem_id = engram.remember("Old rarely-used fact", category="general", importance=0.5)

            engram._semantic.collection.update(

                ids=[mem_id],

                metadatas=[{

                    "category": "general", "importance": 0.5,

                    "access_count": 0, "created_at": old_date,

                }],

            )

            # Run consolidation tick directly

            engram._run_consolidation_tick()

            meta = engram._semantic.collection.get(ids=[mem_id], include=["metadatas"])["metadatas"]

            new_imp = meta[0]["importance"] if meta else 0.5

            assert new_imp < 0.5, f"Importance should decay: was 0.5, now {new_imp}"



    def test_purge_removes_below_min_importance(self):

        """Memory below _MIN_IMPORTANCE after decay is purged."""

        from engram import Engram

        from datetime import datetime, timedelta

        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:

            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            # Very old, very low importance — should be purged

            old_date = (datetime.now() - timedelta(days=365)).isoformat()

            mem_id = engram.remember("Very old trivia", category="general", importance=0.06)

            engram._semantic.collection.update(

                ids=[mem_id],

                metadatas=[{

                    "category": "general", "importance": 0.06,

                    "access_count": 0, "created_at": old_date,

                }],

            )

            count_before = engram._semantic.count()

            engram._run_consolidation_tick()

            count_after = engram._semantic.count()

            assert count_after < count_before, (
                f"Should purge: before={count_before}, after={count_after}"
            )


class TestRememberCollapsed:
    """Phase 8.1: remember() is a thin wrapper around remember_with_info()."""

    def test_remember_dedup_increments_counter(self):
        """Calling remember() on near-duplicate content increments _dedup_merged_count."""
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            # First store
            id1 = engram.remember("Jeremy prefers dark mode on all dashboards")
            assert engram._dedup_merged_count == 0

            # Same content again — should merge via remember(), which delegates to remember_with_info()
            id2 = engram.remember("Jeremy prefers dark mode on all dashboards")
            assert engram._dedup_merged_count == 1, (
                f"remember() should increment dedup counter via remember_with_info(). "
                f"Got {engram._dedup_merged_count}"
            )
            # Both return the same memory_id
            assert id1 == id2

    def test_remember_matches_remember_with_info(self):
        """remember()'s return must match remember_with_info()['memory_id'] for
        both new-stored and merged-duplicate cases."""
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False)

            # Case 1: new memory — call remember_with_info first, then remember
            rwi = engram.remember_with_info("Unique fact A", category="test")
            assert rwi["merged"] is False

            rid = engram.remember("Unique fact A", category="test")
            # remember() delegates to remember_with_info which finds the duplicate
            assert rid == rwi["memory_id"], (
                f"remember() should return same ID after merge: {rid} vs {rwi['memory_id']}"
            )

            # Case 2: truly new content — both methods produce same ID
            rid2 = engram.remember("Unique fact B", category="test")
            rwi2 = engram.remember_with_info("Unique fact B", category="test")
            assert rid2 == rwi2["memory_id"], (
                f"Both should return same ID for duplicate: {rid2} vs {rwi2['memory_id']}"
            )
            assert rwi2["merged"] is True, (
                "Second store of same content should be a merge"
            )



class TestAuditFixes:
    """Regression tests for the July 2026 audit fixes (core.py / semantic_index.py)."""

    def test_fresh_install_auto_bootstrap_does_not_crash(self, monkeypatch):
        """auto_bootstrap=True on an empty data dir must not raise.

        Previously _bootstrap_from_hermes() was called but never defined,
        so every fresh install crashed with AttributeError on startup.
        """
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            monkeypatch.setenv("HERMES_HOME", os.path.join(tmpdir, "no-such-dir"))
            engram = Engram(
                persist_dir=os.path.join(tmpdir, "data"),
                auto_bootstrap=True,
                enable_consolidation=False,
            )
            assert engram._semantic.count() == 0
            engram.close()

    def test_bootstrap_seeds_from_hermes_memory_md(self, monkeypatch):
        """When $HERMES_HOME/MEMORY.md exists, paragraphs are seeded into L2."""
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            hermes_home = os.path.join(tmpdir, "hermes")
            os.makedirs(hermes_home)
            with open(os.path.join(hermes_home, "MEMORY.md"), "w") as f:
                f.write(
                    "# Memory\n\n"
                    "Jeremy prefers dark mode on all dashboard projects.\n\n"
                    "The Buckets app deploys through Capacitor Gradle builds.\n"
                )
            monkeypatch.setenv("HERMES_HOME", hermes_home)
            engram = Engram(
                persist_dir=os.path.join(tmpdir, "data"),
                auto_bootstrap=True,
                enable_consolidation=False,
            )
            assert engram._semantic.count() >= 2
            engram.close()

    def test_remember_empty_content_raises(self):
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False,
                            enable_consolidation=False)
            with pytest.raises(ValueError):
                engram.remember("   ")
            engram.close()

    def test_remember_clamps_importance(self):
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False,
                            enable_consolidation=False)
            info = engram.remember_with_info("clamp me", importance=5.0)
            meta = engram._semantic.collection.get(
                ids=[info["memory_id"]], include=["metadatas"])["metadatas"][0]
            assert meta["importance"] == 1.0
            engram.close()

    def test_layer1_remember_does_not_touch_l2(self):
        """layer=1 is hot-cache only. Previously the dedup check still ran
        against L2 and could silently boost an unrelated L2 memory."""
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False,
                            enable_consolidation=False)
            before = engram._semantic.count()
            info = engram.remember_with_info("current task context", layer=1)
            assert info["memory_id"] == "hot_cache"
            assert engram._semantic.count() == before
            engram.close()

    def test_dedup_scoped_to_category(self):
        """Identical content in a DIFFERENT category must store as new.

        Previously the dedup check searched every category, so a new
        memory that resembled an existing one in another category was
        silently dropped (only the old memory's importance was boosted).
        """
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False,
                            enable_consolidation=False)
            engram.remember_with_info(
                "deploy the buckets app with gradle assembleDebug",
                category="skill", importance=0.7)
            cross = engram.remember_with_info(
                "deploy the buckets app with gradle assembleDebug",
                category="lesson_learned", importance=0.5)
            assert cross["merged"] is False, \
                "Cross-category near-duplicate must not merge"
            same = engram.remember_with_info(
                "deploy the buckets app with gradle assembleDebug",
                category="skill", importance=0.5)
            assert same["merged"] is True, \
                "Same-category duplicate should still merge"
            engram.close()

    def test_recall_honors_layers_filter(self):
        """recall(layers=[3]) must not leak L2/L4/L5 hits into the result.

        Previously the layers argument was ignored for layers 2-5 and
        everything flowed into unified regardless.
        """
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False,
                            enable_consolidation=False)
            engram._semantic.remember("gradle build plain memory",
                                      category="general")
            engram._semantic.remember("gradle build workflow procedure",
                                      category="L3_procedural_skill")
            engram._semantic.remember("gradle build session episode",
                                      category="L4_episodic_session")

            result = engram.recall("gradle build", layers=[3], min_score=0.0)
            assert result.unified, "Expected at least one procedural hit"
            assert all(u["layer"] == "procedural" for u in result.unified), \
                f"Non-L3 layers leaked in: {[u['layer'] for u in result.unified]}"
            assert not result.semantic_hits
            assert not result.episodic_matches
            engram.close()

    def test_access_count_only_for_returned_hits(self):
        """access_count drives layer promotion — it must only count
        memories actually returned, not the whole 3x candidate pool."""
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False,
                            enable_consolidation=False)
            ids = []
            for i in range(12):
                ids.append(engram._semantic.remember(
                    f"unique fact number {i} about topic alpha beta",
                    category="general"))

            result = engram.recall("topic alpha beta", limit=3, min_score=0.0)
            returned = {u["memory_id"] for u in result.unified}
            assert len(returned) <= 3

            got = engram._semantic.collection.get(ids=ids, include=["metadatas"])
            for mem_id, meta in zip(got["ids"], got["metadatas"]):
                count = int((meta or {}).get("access_count", 0))
                if mem_id in returned:
                    assert count == 1, f"Returned hit {mem_id} not counted"
                else:
                    assert count == 0, \
                        f"Pool member {mem_id} counted without being returned"
            engram.close()

    def test_consolidation_survives_corrupt_timestamp(self):
        """One malformed created_at must not abort the whole tick."""
        from engram import Engram
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = Engram(persist_dir=tmpdir, auto_bootstrap=False,
                            enable_consolidation=False)
            bad_id = engram._semantic.remember("memory with corrupt timestamp")
            meta = engram._semantic.collection.get(
                ids=[bad_id], include=["metadatas"])["metadatas"][0]
            meta["created_at"] = "not-a-date"
            engram._semantic.collection.update(ids=[bad_id], metadatas=[meta])

            old_id = engram._semantic.remember(
                "old low importance purgeable", importance=0.06)
            m2 = engram._semantic.collection.get(
                ids=[old_id], include=["metadatas"])["metadatas"][0]
            m2["created_at"] = "2025-01-01T00:00:00"
            m2["access_count"] = 0
            engram._semantic.collection.update(ids=[old_id], metadatas=[m2])

            engram.trigger_consolidation()
            remaining = engram._semantic.collection.get(
                ids=[old_id], include=["metadatas"])
            assert not remaining["ids"], \
                "Purge should still run despite the corrupt record"
            engram.close()

    def test_batch_remember_identical_items_get_unique_ids(self):
        """Same content+category in one batch previously produced colliding
        IDs whenever timestamps matched (guaranteed on coarse Windows clocks)."""
        from engram.layers.semantic_index import SemanticIndex
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            index = SemanticIndex(persist_dir=tmpdir)
            ids = index.batch_remember([
                {"content": "identical content", "category": "general"},
                {"content": "identical content", "category": "general"},
                {"content": "identical content", "category": "general"},
            ])
            assert len(set(ids)) == 3
            assert index.count() == 3
            assert all(len(i) == 16 for i in ids)
            index.close()


class TestImprovements:
    """Regression tests for the July 2026 improvement round:
    hybrid search, recency, supersede, feedback, scopes, provenance,
    LLM consolidation, versioning, snapshots."""

    def _engram(self, tmpdir):
        from engram import Engram
        return Engram(persist_dir=tmpdir, auto_bootstrap=False,
                      enable_consolidation=False)

    def test_hybrid_recall_finds_exact_identifier(self):
        """A bare error-code query must be rescued by the keyword index
        even when vector similarity ranks it poorly."""
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            engram.remember_with_info(
                "fix for CS8618 warnings: add required modifiers to DTO properties",
                category="lesson_learned")
            for i in range(8):
                engram.remember_with_info(
                    f"unrelated note {i} about cooking recipes and gardening")
            result = engram.recall("CS8618", limit=3, min_score=0.2)
            assert any("CS8618" in u["content"] for u in result.unified), \
                f"identifier not recalled: {[u['content'][:40] for u in result.unified]}"
            engram.close()

    def test_supersede_archives_old_belief(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            info = engram.remember_with_info(
                "we deploy barrels with docker compose", category="skill")
            out = engram.supersede(
                info["memory_id"],
                "we deploy barrels with systemd barrels.service now")
            result = engram.recall("how do we deploy barrels",
                                   limit=5, min_score=0.0)
            joined = " | ".join(u["content"] for u in result.unified)
            assert "docker compose" not in joined
            assert "systemd" in joined
            meta = engram._semantic.collection.get(
                ids=[info["memory_id"]], include=["metadatas"])["metadatas"][0]
            assert meta["archived"] is True
            assert meta["superseded_by"] == out["memory_id"]
            with pytest.raises(KeyError):
                engram.supersede("no-such-id", "x")
            engram.close()

    def test_feedback_adjusts_and_archives(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            mid = engram.remember_with_info(
                "advice under evaluation", importance=0.5)["memory_id"]
            r = engram.feedback(mid, helpful=True)
            assert r["importance"] > 0.5
            bad = engram.remember_with_info("consistently bad advice")["memory_id"]
            for _ in range(3):
                r = engram.feedback(bad, helpful=False)
            assert r["archived"] is True
            result = engram.recall("consistently bad advice",
                                   limit=5, min_score=0.0)
            assert all(u["memory_id"] != bad for u in result.unified)
            engram.close()

    def test_feedback_gate_blocks_promotion(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            mid = engram.remember_with_info("net negative memory")["memory_id"]
            engram.feedback(mid, helpful=False)
            meta = engram._semantic.collection.get(
                ids=[mid], include=["metadatas"])["metadatas"][0]
            engram._promote_memory(mid, meta, importance=0.95, access_count=99)
            after = engram._semantic.collection.get(
                ids=[mid], include=["metadatas"])["metadatas"][0]
            assert not after["category"].startswith(("L3_", "L4_", "L5_"))
            engram.close()

    def test_scope_isolation(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            engram.remember_with_info("atlas private implementation detail",
                                      scope="atlas")
            engram.remember_with_info("shared team convention")
            other = engram.recall("implementation detail convention",
                                  limit=10, min_score=0.0, scope="hermes")
            assert all("atlas private" not in u["content"]
                       for u in other.unified)
            own = engram.recall("implementation detail convention",
                                limit=10, min_score=0.0, scope="atlas")
            contents = " | ".join(u["content"] for u in own.unified)
            assert "atlas private" in contents and "shared team" in contents
            engram.close()

    def test_provenance_stamped(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            mid = engram.remember_with_info(
                "stamped memory", agent_id="atlas",
                session_id="sess-42")["memory_id"]
            meta = engram._semantic.collection.get(
                ids=[mid], include=["metadatas"])["metadatas"][0]
            assert meta["source_agent"] == "atlas"
            assert meta["source_session"] == "sess-42"
            engram.close()

    def test_recency_breaks_ties_toward_newer(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            old_id = engram._semantic.remember(
                "teal accent color preference alpha", category="pref")
            new_id = engram._semantic.remember(
                "teal accent color preference beta", category="pref")
            meta = engram._semantic.collection.get(
                ids=[old_id], include=["metadatas"])["metadatas"][0]
            meta["created_at"] = "2025-06-01T00:00:00"
            engram._semantic.collection.update(ids=[old_id], metadatas=[meta])
            result = engram.recall("teal accent color preference",
                                   limit=2, min_score=0.0)
            order = [u["memory_id"] for u in result.unified]
            assert old_id in order and new_id in order
            assert order.index(new_id) < order.index(old_id)
            engram.close()

    def test_keyword_index_auto_rebuild(self):
        import glob
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            e1 = self._engram(tmpdir)
            e1.remember_with_info("rebuildable keyword content XYZZY123")
            e1.close()
            kwdb = glob.glob(os.path.join(tmpdir, "**", "keyword_index.db"),
                             recursive=True)[0]
            os.remove(kwdb)
            e2 = self._engram(tmpdir)
            assert e2._semantic.keyword_index.count() == 1
            assert len(e2._semantic.keyword_index.search("XYZZY123")) == 1
            e2.close()

    def test_summarize_episodes_with_fake_llm(self, monkeypatch):
        """Cluster of settled L4 episodes → one L5 reflection; sources archived."""
        import json as _json
        import tempfile
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class FakeLLM(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                body = _json.dumps({"choices": [{"message": {"content":
                    "Release builds consistently require cap sync before bundleRelease."}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        srv = HTTPServer(("127.0.0.1", 0), FakeLLM)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        monkeypatch.setenv("ENGRAM_LLM_URL",
                           f"http://127.0.0.1:{srv.server_port}/v1")
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                engram = self._engram(tmpdir)
                ids = [engram._semantic.remember(
                    f"episode {i}: build attempt outcome",
                    category="L4_episodic_builds") for i in range(7)]
                for mid in ids:
                    meta = engram._semantic.collection.get(
                        ids=[mid], include=["metadatas"])["metadatas"][0]
                    meta["created_at"] = "2026-07-01T00:00:00"
                    engram._semantic.collection.update(
                        ids=[mid], metadatas=[meta])
                report = engram.summarize_episodes()
                assert report["reflections_created"] == 1
                assert report["episodes_archived"] == 7
                # idempotent — archived episodes never re-summarized
                assert engram.summarize_episodes()["reflections_created"] == 0
                engram.close()
        finally:
            srv.shutdown()

    def test_summarize_noop_without_llm(self, monkeypatch):
        import tempfile
        monkeypatch.delenv("ENGRAM_LLM_URL", raising=False)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            report = engram.summarize_episodes()
            assert report["llm_configured"] is False
            assert report["reflections_created"] == 0
            engram.close()

    def test_embedding_model_marker_written(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            marker = os.path.join(engram._semantic.persist_dir,
                                  "embedding_model.json")
            assert os.path.exists(marker)
            mid = engram.remember_with_info("versioned memory")["memory_id"]
            meta = engram._semantic.collection.get(
                ids=[mid], include=["metadatas"])["metadatas"][0]
            assert meta.get("embedding_model")
            engram.close()

    def test_snapshot_writes_and_prunes(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            engram = self._engram(tmpdir)
            engram.remember_with_info("snapshot me")
            paths = [engram.snapshot(keep=2) for _ in range(3)]
            assert all(paths)
            snap_dir = os.path.join(tmpdir, "snapshots")
            assert len(os.listdir(snap_dir)) == 2
            engram.close()
