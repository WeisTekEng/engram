# Engram — Improvement Round Handoff (July 2026)

**Audience:** AI coding agent working in the `engram` repo.
**State:** All ten improvements below are ALREADY IMPLEMENTED and verified with a stub embedder (42 checks) plus full HTTP-level tests. Your job: verify with the real model, wire the deployment env vars, and don't regress the contracts at the bottom.
**Builds on:** `ENGRAM_AUDIT_HANDOFF.md` (same repo, previous round). Its invariants still apply.

## What was added

| # | Feature | Key code | Endpoint / API |
|---|---------|----------|----------------|
| 1 | Hybrid search (FTS5 + RRF) | `engram/layers/keyword_index.py`, `SemanticIndex` sync hooks, `Engram.recall` fusion | `/recall {"hybrid": true}` (default) |
| 2 | Recency ranking + time scope | `Engram.recall` scoring block | `/recall {"since", "until"}` |
| 3 | Supersede semantics | `Engram.supersede()` | `POST /memory/supersede` |
| 4 | LLM consolidation (episodes→reflections) | `engram/utils/llm.py`, `Engram.summarize_episodes()`, loop cadence | `POST /consolidate/summarize` |
| 5 | Feedback signal | `Engram.feedback()`, promotion gate in `_promote_memory` | `POST /memory/feedback` |
| 6 | Scopes/namespaces | `remember_with_info(scope=)`, recall scope filter, scope-aware dedup | `"scope"` on remember/recall |
| 7 | Provenance | `remember_with_info(agent_id=, session_id=)` | body fields or `X-Agent-ID`/`X-Session-ID` headers |
| 8 | Retrieval eval harness | `evals/retrieval_eval.py`, `evals/fixtures.json` | `python evals/retrieval_eval.py` |
| 9 | Embedding versioning + migration | marker file + per-memory stamp in `SemanticIndex`, `scripts/reembed.py` | `/health checks.embedding_model` |
| 10 | Auth + snapshots | `_check_auth` in server, `Engram.snapshot()`, loop cadence | `ENGRAM_AUTH_TOKEN`, `POST /snapshot` |

## Behavior details you must know

**Ranking formula** (`Engram.recall`): `combined_score = RRF*60 + vector_score*0.4 + importance*0.25 + recency(≤0.1, 30-day half-life) + feedback(±0.1)`. RRF k=60 over the vector rank list and BM25 keyword rank list. Keyword-only hits enter the pool with `score=0.0` and `keyword_match: true`, capped at half the pool. Tune weights ONLY with the eval harness open (`python evals/retrieval_eval.py --json`, and `--no-hybrid` for ablation).

**Archived is the universal exclusion flag.** Supersede, 3×-unhelpful feedback, and consolidation all set `archived: true` in metadata; recall skips archived unless `include_archived`, keyword index entries are deleted on archive, dedup ignores archived, promotion skips archived. Nothing is hard-deleted by these paths — purge (importance decay) remains the only deletion.

**Keyword index** lives at `<semantic_index_dir>/keyword_index.db`. Synced inside `SemanticIndex.remember/batch_remember/forget/clear` — if you add a NEW write path to ChromaDB, you must sync the keyword index or archived/deleted content will keep matching. Auto-rebuilds from Chroma at init when empty-but-collection-isn't; manual rebuild via `keyword_index.rebuild(collection)`.

**Consolidation** (`summarize_episodes`): per L4 category, ≥6 unarchived episodes ≥3 days old → oldest 12 distilled into one `L5_reflection_<cat>` (importance 0.75, `consolidated_from_count`, sources archived with `consolidated_into`). One chunk per category per run. Rejects LLM output <20 chars — a failed LLM call leaves episodes untouched. No-op without `ENGRAM_LLM_URL`. The daemon runs it every `ENGRAM_SUMMARIZE_INTERVAL_HOURS` (default 6) and snapshots every `ENGRAM_SNAPSHOT_INTERVAL_HOURS` (default 24, last 7 kept in `<data_dir>/snapshots/`).

**Scopes:** `scope="shared"` writes NO metadata key (legacy memories are implicitly shared). Scoped recall returns `{scope} ∪ shared`. Unscoped recall returns everything — backwards compatible. Dedup requires scope match, so an atlas-private note never merges into a shared one.

**Auth:** `ENGRAM_AUTH_TOKEN` unset = fully open (dev default). Set = `Authorization: Bearer <token>` on everything except `/health`. `engram/mcp_server.py` reads the same env var and attaches the header automatically, plus `X-Agent-ID` from `HERMES_AGENT_ID`. NOTE: the DASHBOARD does not send the token yet — see follow-up B2.

**Embedding versioning:** model recorded in `<semantic_index_dir>/embedding_model.json` and per-memory `embedding_model` metadata. Mismatch → loud log + `/health` `embedding_model: mismatch` + `SemanticIndex.embedding_model_mismatch` set. Migration: `python scripts/reembed.py --data-dir <dir>` (snapshots first; refuses without a backup; updates marker + rebuilds keyword index).

## New MCP tools
`engram_supersede(old_memory_id, new_content, importance=-1)` and `engram_feedback(memory_id, helpful, note="")`. `engram_recall` now returns `memory_id` and `keyword_match` per hit and accepts `scope/since/until`; `engram_remember` accepts `scope`. **Agent behavior to adopt:** call `engram_feedback` after acting on a recalled memory; use `engram_supersede` (not `engram_remember`) when a fact CHANGED.

## Verification steps

1. `pytest tests/ -v` with the real model. New classes: `TestImprovements` (12 tests) and `TestAuthAndNewEndpoints` (6). Report real output.
2. `python evals/retrieval_eval.py` with the real model. Thresholds: recall@5 ≥ 0.85, MRR ≥ 0.6. (Stub embedder scored 0.875/0.875 with the one semantic-nuance query missing — the real model should catch it. If it doesn't, report; don't lower thresholds.)
3. Upgrade path: point at a COPY of the live store, boot once, confirm keyword index auto-builds (`/health checks.keyword_index.count` ≈ total_memories) and `embedding_model: ok`.
4. Set `ENGRAM_LLM_URL` to the LM Studio endpoint, run `POST /consolidate/summarize {"dry_run": true}` against the copy, review the cluster report with Jeremy before running it for real the first time.
5. Deployment env to set: `ENGRAM_AUTH_TOKEN` (generate one), `ENGRAM_LLM_URL`, `HERMES_AGENT_ID` per agent profile.

## Follow-ups
- **B1 (Jeremy):** first real consolidation run — review dry-run output before enabling the daemon cadence in production.
- **B2 (code):** dashboard `api.ts` doesn't send the bearer token; add token support (env-injected at build or a settings field) before enabling auth on a box the dashboard talks to.
- **B3 (fixtures):** grow `evals/fixtures.json` with real cases whenever recall misbehaves — that's the whole point of the harness.
- **B4 (carry-over):** A1–A4 from `ENGRAM_AUDIT_HANDOFF.md` (plaintext creds in bootstrap file, MCP 0.0.0.0 exposure — partially mitigated by auth now, access-count rescale, persist-dir default mismatch) are still open.

## Do not regress
1. Every ChromaDB write/delete path keeps the keyword index in sync.
2. `archived: true` excludes from recall/dedup/promotion/keyword-search; never hard-delete on supersede/feedback/consolidation.
3. Scope filter semantics: scoped = own ∪ shared; unscoped = everything; dedup never crosses scopes.
4. `/health` stays token-free.
5. LLM absence is a silent no-op, never an error path.
6. Eval thresholds only change with Jeremy's sign-off, with before/after numbers.
7. All previous invariants from `ENGRAM_AUDIT_HANDOFF.md`.

## Addendum: dashboard rebuild (same round)

The React dashboard was rewritten. `npm run build` (tsc + vite) and `npx eslint src` both pass clean; the built `dist/` is INCLUDED in this delivery, so `/dashboard` works immediately — rebuild only after changing `dashboard/src`.

Structure: `src/api.ts` (token-aware client — attaches `Authorization: Bearer` from localStorage `engram-token`, any 401 opens the token dialog; **this closes follow-up B2**), `src/App.tsx` (shell: sidebar layer rail, nav, token dialog), `src/components/{Explorer,System,Views,common}.tsx` + `format.ts`, `src/index.css` (tokens) + `src/App.css`. Fonts (Space Grotesk / Inter / JetBrains Mono) are bundled via @fontsource — no network needed at runtime.

Pages: **Memories** (hybrid search with keyword-match badges, layer/scope/time/archived filters, per-card 👍/👎 feedback, supersede dialog, + Remember, detail modal with provenance and superseded_by/consolidated_into links), **Graph**, **Timeline** (day-grouped, L1 strip), **Maintenance** (LLM summarize dry-run→apply, decay tick, snapshot, skill reindex, profiles), **Metrics**, **Health** (keyword_index + embedding_model checks, mismatch banner). The old 16 tabs collapse into these six; the sidebar layer rail (L1–L5, temperature ramp, live counts) doubles as a browse filter.

Do not regress: the UI reads `skills`/`merged`/`memory_id`/`keyword_match` response keys (shared contract with mcp_server.py); the token dialog must remain reachable from any 401; `prefers-reduced-motion` is respected in CSS — keep it that way.
