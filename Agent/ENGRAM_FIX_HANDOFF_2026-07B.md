# Engram — Fix Round Handoff (July 2026-B)

**Audience:** Atlas, working in the `engram` repo.
**State:** All seven fixes below are ALREADY IMPLEMENTED and verified with a stub embedder (`tests/test_fixes_2026_07b.py`, 11 tests, all passing — chromadb-only, no model download needed). Your job: verify with the real model, run the retrieval eval, confirm the upgrade path on a copy of the live store, and don't regress the contracts at the bottom.
**Builds on:** `ENGRAM_IMPROVEMENTS_2026-07.md` and `ENGRAM_AUDIT_HANDOFF.md`. All their invariants still apply.

## What was fixed

| # | Fix | Key code | Kind |
|---|-----|----------|------|
| F1 | Decay purge now routes through `forget()` — keyword index deleted in lockstep | `core._consolidate_one` purge branch | BUG (violated invariant #1; orphan FTS rows ate keyword-rescue slots) |
| F2 | `last_accessed_at` is now stamped on every recall; decay runs on IDLE days, not creation age | `semantic_index.batch_increment_access_count`, `core._consolidate_one` | BUG (stamp was read in 4 places, written in 0; decay semantics didn't match intent) |
| F2b | Stale memories no longer promote in the same tick that decays them | `core._consolidate_one` early return after decay | BUG (promotion used pre-decay importance and clobbered the decay write with a higher value) |
| F3 | `stats()` caches its two full-store scans for 30s; `clear()` invalidates | `core.stats`, `core.clear` | perf (`/health` was doing 2 full scans per probe) |
| F4 | `summarize_episodes` clusters episodes by embedding cosine sim before distilling | `core._greedy_cluster`, `core.summarize_episodes` | quality (one reflection now covers RELATED episodes, not a category grab bag) |
| F5 | Dedup merge preserves the incoming phrasing as `content_variants` metadata + refreshes the FTS row | `core._merge_variant` | quality (merged detail was silently discarded; variants are now keyword-searchable) |
| F6 | Bearer token compared with `hmac.compare_digest` | `server._check_auth` | security (timing side channel) |

## Behavior details you must know

**Decay (F2/F2b):**
- `batch_increment_access_count` now writes `last_accessed_at` (ISO) alongside the count on every recall that returns the memory.
- Decay eligibility: `idle_days > 30`, where idle = now − last_accessed_at. `decay_factor = max(0, 1 − (idle_days − 30)/90)` — unchanged curve, new clock. Purge below importance 0.05 unchanged, but now via `forget()`.
- **Legacy fallback:** a memory with NO `last_accessed_at` stamp uses the OLD rule (`age > 30 days AND access_count < 5`). This prevents mass decay of frequently-used memories on first boot after upgrade — they earn a stamp on their next recall and switch to idle-based decay from then on.
- A memory that is decay-eligible in a tick returns before the promotion check. Stale memories never promote.

**Consolidation clustering (F4):**
- Per L4 category (gate unchanged: ≥6 settled episodes ≥3 days old), episodes are greedy-clustered on their STORED Chroma embeddings (fetched with `include=["embeddings"]` — nothing is re-embedded). Seed = oldest unclustered; membership = cosine ≥ `_SUMMARIZE_CLUSTER_SIM` (0.5) to the seed.
- Largest cluster ≥ `_SUMMARIZE_MIN_CLUSTER` (3) → distill it (cap 12). Otherwise, if the category backlog ≥ 12 (2× the gate), fall back to the old oldest-chunk behavior (`mode: "backlog-fallback"` in the report). Otherwise skip and wait for coherence.
- Report entries now carry `"mode": "semantic" | "backlog-fallback"`. Episodes with missing embeddings become singleton clusters (they only ever consolidate via the backlog valve).

**Dedup variants (F5):**
- On merge, if the incoming text differs from the stored content and isn't already a variant, it's appended to `content_variants` (newline-delimited metadata string, capped at 2000 chars, oldest variants dropped first).
- The keyword-index row for that memory is replaced with `content + "\n" + variants`, so variant phrasings match in hybrid search. This is a keyword-index write path — it satisfies invariant #1 by design; keep it that way.
- Importance bump and variant append happen in ONE `collection.update`. On update failure it falls back to the old importance-only bump.

**Stats cache (F3):** `_STATS_TTL_SECONDS = 30`. Cached: semantic stats (count + categories) and L2–L5 layer counts. Never cached: L1 hot-cache size, consolidation thread status. `clear()` invalidates. Writes do NOT invalidate — /health may lag counts by up to 30s; that's accepted.

## Verification steps

1. `pytest tests/ -v` with the real model. New file: `tests/test_fixes_2026_07b.py` (11 tests, stub embedder — runs in any env with chromadb). All pre-existing suites must still pass; report real output.
2. `python evals/retrieval_eval.py` — thresholds unchanged (recall@5 ≥ 0.85, MRR ≥ 0.6). F1/F5 touch hybrid search; if scores MOVE at all, report the before/after.
3. Upgrade path on a COPY of the live store:
   a. Boot once; confirm `/health` still ok and keyword count ≈ total (F1 changes nothing retroactively — see step 4).
   b. Run a few recalls, confirm `last_accessed_at` appears in the returned memories' metadata.
   c. `POST /consolidate/summarize {"dry_run": true}` — review cluster report with Jeremy; modes should be mostly `semantic`. First non-dry run stays gated on his approval (carry-over of B1).
4. **One-time hygiene:** existing stores may already hold orphan FTS rows from past purges (the F1 bug was live). Run `keyword_index.rebuild(collection)` once against the live store (or just delete `keyword_index.db` and let the auto-rebuild at boot regenerate it). Verify count matches after.

## Spec'd but NOT implemented (next round, in priority order)

- **S1 — Kill the remaining full scans.** `summarize_episodes`, `list_by_category`, `_count_sessions`, and the consolidation tick still `collection.get()` the whole store. Plan: stamp a `layer` int in metadata on every write/promotion/consolidation, ship `scripts/backfill_layer.py` for existing stores (snapshot first, same guard style as reembed.py), then switch the scan sites to `where={"layer": N}` with paging. Do NOT switch any scan site until the backfill has run — a where-filter against an unbackfilled store silently returns nothing.
- **S2 — Demotion policy.** L5 is currently immortal short of feedback-archive. With idle-based decay (F2), promoted layers CAN now decay — decide with Jeremy whether decayed L5/L4 memories should also step DOWN a layer instead of only losing importance.
- **S3 — A-carryovers.** A1 (plaintext creds in bootstrap file) and A2 (MCP on 0.0.0.0 — mitigated but not closed by auth) from `ENGRAM_AUDIT_HANDOFF.md` remain open.

## Do not regress

1. Every ChromaDB write/delete path keeps the keyword index in sync — **including the decay purge (F1) and the variant refresh (F5).**
2. Legacy memories without `last_accessed_at` use the old decay rule until first recall stamps them. Never remove the fallback while pre-upgrade stores exist.
3. A decay-eligible memory never promotes in the same tick.
4. `content_variants` stays ≤ 2000 chars; the FTS row for a merged memory always contains content + variants.
5. Consolidation without a coherent cluster waits, unless backlog ≥ 2× gate. LLM absence remains a silent no-op.
6. `/health` stays token-free; auth compare stays constant-time.
7. All invariants from the two prior handoffs still hold.
