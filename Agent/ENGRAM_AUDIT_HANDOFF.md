# Engram — Audit Round 2 Handoff (July 2026)

**Audience:** AI coding agent working in the `engram` repo.
**State:** All fixes below are ALREADY APPLIED in the delivered codebase (`engram-audited.zip`). Your job is NOT to re-implement them — it is to (1) verify them on the target machine, (2) not regress them in future work, and (3) complete the follow-up actions in the final section.
**Verification status:** Core and HTTP behavior verified in a sandbox with a stub embedder. The full pytest suite with the real all-MiniLM-L6-v2 model has NOT yet been run — that is verification step 1 below.

---

## How to work through this document

1. Read the fix inventory so you understand what changed and why. Do not "clean up" or refactor these areas without re-running their regression tests.
2. Run the verification steps in order. Report actual `pytest` output, not a summary claiming success.
3. Execute the follow-up actions. Some require Jeremy's decision — flag those rather than deciding silently.

---

## Fix inventory (already applied)

### F1 — CRITICAL: Missing `_bootstrap_from_hermes` crashed every fresh install
- **File:** `engram/core.py`
- **Was:** `Engram.__init__` called `self._bootstrap_from_hermes()` when the semantic index was empty and `auto_bootstrap=True` (the production default via `server_daemon.py`). The method did not exist → `AttributeError` on first boot of any new machine, Docker container, or wiped data dir. Tests never caught it because they all use `auto_bootstrap=False`.
- **Now:** Method implemented. Reads `$HERMES_HOME/MEMORY.md` and `USER.md` (default `~/.hermes/`), stores each non-trivial paragraph (>20 chars, truncated to 2000) into L2 with categories `hermes_memory` / `user_profile`, metadata `{"source": "hermes-bootstrap"}`, importance 0.6. Fully wrapped in try/except — missing files are a normal condition, never an error.
- **Regression tests:** `tests/test_engram.py::TestAuditFixes::test_fresh_install_auto_bootstrap_does_not_crash`, `::test_bootstrap_seeds_from_hermes_memory_md`

### F2 — CRITICAL: Path traversal in static file serving (arbitrary file read)
- **File:** `engram/server.py`
- **Was:** Both the `/assets/` branch and the GET catch-all did `os.path.join(dist_dir, path.lstrip('/'))` with no containment check. `GET /assets/../../engram/core.py` or `GET /../../../../etc/passwd` served arbitrary files. Exploitable remotely when `ENGRAM_HOST` is non-loopback (and the MCP port already binds `0.0.0.0`).
- **Now:** Single `_Handler._serve_static()` helper. Resolves via `os.path.realpath` and 404s anything not inside `dashboard/dist` (checks `candidate == dist_dir or candidate.startswith(dist_dir + os.sep)`). Correct content types via `_STATIC_CONTENT_TYPES` map. Blocked attempts increment the `path_traversal_blocked` error metric.
- **Regression test:** `tests/test_server.py::TestSecurityAndValidation::test_path_traversal_blocked`
- **Do not:** reintroduce direct `os.path.join(dist_dir, ...)` file serving anywhere.

### F3 — CRITICAL: MCP `engram_search_skills` always returned empty
- **File:** `engram/mcp_server.py`
- **Was:** Read `result.get("results", [])` but the HTTP API returns hits under `"skills"` (see `server.py` `/skills/search` and `dashboard/src/api.ts`, which correctly reads `data.skills`). Every skill search through the MCP tool returned `{"count": 0}` regardless of index contents.
- **Now:** Reads `result.get("skills", [])`. Same file also fixed: `remember` tool read `dedup_merged` (API key is `merged`; now also surfaces `status` and `new_importance`), and `health` tool read nonexistent `skills_indexed` (now returns per-layer counts and `checks`).
- **Contract pin:** `tests/test_server.py::TestSecurityAndValidation::test_skills_search_response_uses_skills_key`
- **Rule going forward:** the HTTP response shape is a contract consumed by BOTH `mcp_server.py` and `dashboard/src/api.ts`. Any response-shape change must update all three in the same commit.

### F4 — Cross-category dedup silently discarded new memories
- **File:** `engram/core.py` (`_find_duplicate`, `remember_with_info`)
- **Was:** The ≥0.85 semantic dedup searched ALL categories. A new memory resembling an existing one in a different category (e.g. an episodic note similar to a skill) was never stored — only the unrelated existing memory's importance was boosted. Data loss + layer-semantics corruption.
- **Now:** `_find_duplicate(content, category)` fetches top-5 candidates ≥0.85 and only merges when `memory.category == effective_category` (where `effective_category` is `category` for layer 2 and `L{n}_{category}` for layers 3–5). Cross-category near-duplicates store as new.
- **Also in the same function:** `layer=1` now early-returns after the hot-cache push — it no longer runs the L2 dedup side-effect at all. Content is validated (`ValueError` on empty/whitespace). Importance clamped to [0.0, 1.0].
- **Regression tests:** `::test_dedup_scoped_to_category`, `::test_layer1_remember_does_not_touch_l2`, `::test_remember_empty_content_raises`, `::test_remember_clamps_importance`

### F5 — `recall(layers=[...])` ignored the filter for layers 2–5
- **File:** `engram/core.py` (`recall`)
- **Was:** Requesting `layers=[3]` still returned L2/L4/L5 hits in `unified` and all per-layer buckets. `/procedures/search`, `/episodes/search`, `/reflections/search` only worked by accident (they read one bucket and ignored the leaked rest).
- **Now:** Bucketing refactored to a single `_PREFIX_LAYERS` map (`L3_`→procedural, `L4_`→episodic, `L5_`→reflection, else layer 2). Hits whose layer is not in `layers` are skipped entirely — excluded from `unified`, buckets, access counting, and L1 warming.
- **Regression test:** `::test_recall_honors_layers_filter`

### F6 — access_count inflation corrupted promotion thresholds
- **File:** `engram/core.py` (`recall`)
- **Was:** `batch_increment_access_count` ran over the whole candidate pool (`max(limit*3, 30)` hits), so memories nobody was ever shown accumulated recalls ~3x faster than real usage and fast-tracked through the L3/L4/L5 promotion gates (2/4/8 recalls).
- **Now:** Only the IDs in the final truncated `result.unified` are incremented. L1 warm uses the top *returned* hit, not the top raw pool hit.
- **Regression test:** `::test_access_count_only_for_returned_hits`
- **Data note:** existing on-disk access_counts were accumulated under the inflated regime — see follow-up A3.

### F7 — One corrupt timestamp aborted the entire consolidation tick
- **File:** `engram/core.py` (`_run_consolidation_tick` / new `_consolidate_one`)
- **Was:** A single malformed `created_at` raised inside the loop; the loop-level catch in `_consolidation_loop` swallowed it, silently skipping decay/purge/promotion for EVERY memory, every tick, forever.
- **Now:** Per-item try/except around `_consolidate_one(...)`. Bonus fix: a purged memory now `return`s instead of falling through to `_promote_memory` on its own deleted ID. Tick fetches `include=["metadatas"]` only (documents were unused).
- **Regression test:** `::test_consolidation_survives_corrupt_timestamp`

### F8 — Single-threaded server: one slow request blocked everything
- **File:** `engram/server.py`
- **Was:** stdlib `HTTPServer` (serial). A `/skills/index` run (disk walk + hundreds of embeddings) blocked all recalls; the MCP proxy's 15s httpx timeout then failed agent tool calls.
- **Now:** `ThreadingHTTPServer` with `daemon_threads = True`. Concurrency support added for it: `Engram._l1_lock` (RLock) guards all hot-cache mutations (`_push_hot`, `forget("hot_cache")`, `clear`, `_save_l1` snapshot, recall's L1 read); `/health` snapshots metric dicts under `_metrics_lock`. ChromaDB `PersistentClient` handles its own concurrent access; other metrics were already lock-protected.
- **Regression test:** `::test_concurrent_requests_all_served`
- **Rule going forward:** any new mutable shared state on `Engram` or `_Handler` needs a lock or must be confined to `__init__`.

### F9 — Unhandled handler exceptions dropped the connection
- **File:** `engram/server.py`
- **Was:** Any exception inside a route killed the request with no HTTP response. Also: latency was tracked TWICE at the end of `do_POST` (copy-pasted block), and the `/assets/` 404 path double-counted `404_not_found`.
- **Now:** `do_GET`/`do_POST` are thin wrappers: dispatch to `_route_get(path)` / `_route_post(path, _start)` inside try/except → JSON 500 with `unhandled_<ExcName>` error metric; `BrokenPipeError`/`ConnectionResetError` ignored; latency tracked exactly once in `finally`. Duplicated blocks removed.
- **Regression test:** `::test_unhandled_endpoint_errors_return_500_json`

### F10 — Empty-content writes stored garbage memories
- **File:** `engram/server.py`
- **Was:** `/remember`, `/procedures/remember`, `/episodes/remember`, `/reflect` accepted `""` (including the malformed-JSON → `{}` fallback path) and embedded/stored empty strings.
- **Now:** All four return HTTP 400 `{"error": "content is required and must be non-empty"}` and increment the `empty_content` error metric. Note: a malformed JSON body to `/remember` now surfaces as this 400 — correct, but be aware when debugging.
- **Regression tests:** `::test_remember_rejects_empty_content`, `::test_write_endpoints_reject_empty_content`

### F11 — Memory ID collisions on same-tick writes
- **File:** `engram/layers/semantic_index.py` (`remember`, `batch_remember`)
- **Was:** ID = sha256(`category:content:isoformat`)[:16]. Identical content+category in the same clock tick → identical ID → ChromaDB duplicate-ID failure. Guaranteed inside `batch_remember` with repeated items; realistic on Windows' coarse clock (Jeremy's deployment target).
- **Now:** `uuid.uuid4().hex` mixed into the hash input. IDs remain 16 hex chars (existing tests assert length). Also: recalled `Memory` objects now populate `access_count` and `last_accessed_at` from metadata instead of defaulting to 0.
- **Regression test:** `::test_batch_remember_identical_items_get_unique_ids`

### F12 — Smaller fixes (grouped)
- **`/skills/search` pool:** recalls `max(limit*4, 20)` then filters to skill categories then slices to `limit` — skills were being crowded out of a 5-item unified list by non-skill memories. (`engram/server.py`)
- **MCP base URLs env-aware:** `engram/mcp_server.py` and `mcp_engram_server.py` now derive the API base from `ENGRAM_API_URL` or `ENGRAM_PORT` instead of hardcoded `:8092` — changing the port no longer silently orphans the MCP proxies.
- **Fallback dashboard JS:** fixed `{{'overview':1,...}` double-brace syntax error in `showTab` and unquoted `event.key===Enter` (→ `'Enter'`). (`engram/server.py` `_build_dashboard` fallback HTML)
- **`EngramServer(embedding_model=...)`:** new optional passthrough param for injecting a stub embedder in tests.

### Docs updated
- `README.md`: dedup now documented as category-scoped; full env var list (`ENGRAM_PORT`, `ENGRAM_SKILLS_DIR`, `ENGRAM_MCP_HOST/PORT`, `ENGRAM_API_URL`, `HERMES_HOME`); "Server notes" section covering threading, 400 validation, layers filter, access-count semantics, traversal containment.
- `ARCHITECTURE.md`: semantic dedup section updated to match.

---

## Verification steps (run in order on the target machine)

1. **Full suite with the real embedding model:**
   ```bash
   pytest tests/ -v
   ```
   Expected: all pre-existing tests pass PLUS the new `TestAuditFixes` (10 tests, `tests/test_engram.py`) and `TestSecurityAndValidation` (6 tests, `tests/test_server.py`). Report the actual output. If any new test fails with the real model where the stub passed (plausible only for `test_dedup_scoped_to_category` if real-embedding similarity of the crafted strings differs), report it — do not weaken the assertion to make it pass.

2. **Fresh-boot smoke test:** point `ENGRAM_DATA_DIR` at a NEW empty directory and run `python -m engram.server_daemon`. It must boot without error (this exact path crashed before F1). Confirm `/health` returns `"status": "ok"` and, if `$HERMES_HOME/MEMORY.md` exists, that `total_memories > 0`.

3. **Traversal spot-check against the live server:**
   ```bash
   curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:8092/assets/../../engram/core.py" --path-as-is
   ```
   Must be 404.

4. **MCP round-trip:** from a Hermes profile with the engram MCP configured, call `engram_search_skills` with a query known to match an indexed skill. Must return non-zero results (this was the F3 always-empty bug).

5. **Dashboard rebuild:** `dashboard/dist/` is not in the delivered zip (it never was in the repo). Run `cd dashboard && npm install && npm run build` before expecting `/dashboard` to serve the React SPA (the inline fallback works without it).

## Follow-up actions

- **A1 (needs Jeremy — security):** `engram/bootstrap_environment.py` contains the machine's Tailscale IP, full service/port map, GitHub token file path, and the Hermes dashboard credential in plaintext. If the repo is or becomes public: rotate that credential and move these facts to an untracked local file (e.g. `bootstrap_facts.local.json`, gitignored) that the script loads. Do not delete the script silently — Jeremy uses it.
- **A2 (needs Jeremy — exposure decision):** the MCP server binds `0.0.0.0:8100` with no auth and full memory read/write. Fine on a trusted Tailnet; flag if this box has any other network exposure. Consider defaulting `ENGRAM_MCP_HOST` to `127.0.0.1` unless overridden.
- **A3 (data hygiene, optional):** existing access_counts were inflated ~3x by F6's bug. If promotion behavior looks too aggressive on the live store, a one-off script scaling down `access_count` on un-promoted (non-`L3_`/`L4_`/`L5_`) memories is reasonable. Get Jeremy's sign-off before mutating the live store, and take a `GET /export` backup first.
- **A4 (consistency, low priority):** `Engram`/`EngramServer` default `persist_dir="~/.hermes/engram"` but `server_daemon.py` and README use `~/.hermes/engram_data`. Harmless today (daemon always passes it explicitly) but a direct-constructor user gets a different store. Align the defaults in a future pass.
- **A5 (known quirk, documented not changed):** `forget("hot_cache")` clears the ENTIRE L1 hot cache. Pre-existing API behavior, left as-is; don't "fix" without a decision.
- **A6 (known design note):** `_promote_memory` promotes directly from base category to the highest eligible tier (a memory meeting L5 thresholds jumps straight to `L5_`), not stepwise L2→L3→L4→L5. Intentional current behavior per the Phase 1 decision that `core.py` is canonical.

## Invariants — do not regress

1. Every static file response goes through `_serve_static` (realpath containment).
2. `/skills/search` response key is `"skills"`; `/remember` response keys include `"merged"`. Consumed by `mcp_server.py` AND `dashboard/src/api.ts`.
3. Dedup merges only within the same effective category.
4. `access_count` increments only for returned unified hits.
5. All `_hot_cache` access outside `__init__` holds `_l1_lock`.
6. Write endpoints 400 on empty content; `remember_with_info` raises `ValueError` on it.
7. Memory IDs are 16 hex chars and include UUID entropy.
