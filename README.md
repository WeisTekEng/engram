# Engram

> *"The physical trace a memory leaves in the brain."*

**Engram** is a multi-layered memory architecture for [Hermes Agent](https://github.com/NousResearch/hermes-agent). It gives AI agents durable, retrievable memory traces with intelligent token budgeting — like a frontal cortex for your agent.

## Architecture (5 Layers)

| Layer | Name | Description | Token Impact |
|-------|------|-------------|--------------|
| 1 | **Hot Cache** | Always-injected, high-priority context (200 char cap) | Fixed overhead |
| 2 | **Semantic Index** | Vector-backed retrieval via ChromaDB (all-MiniLM-L6-v2) | Largest savings |
| 3 | **Procedural** | Reusable workflows, how-to guides, skill schemas | Avoids re-teaching |
| 4 | **Episodic** | Timestamped session summaries, key events, decisions | Session recall |
| 5 | **Reflective** | Self-improvement insights, pattern recognition, corrections | Self-improving |

Layer 2 (Semantic Index) is the biggest lever — instead of dumping ALL memories into every turn, only relevant ones are injected based on cosine similarity to the current query.

## API

All endpoints at `http://<host>:8092/`. JSON request/response.

### Core Memory
| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Server health + layer counts |
| GET | `/stats` | Memory stats (count, categories, persistence) |
| GET | `/layers` | List all available layers |
| POST | `/remember` | Store a memory `{"content": "...", "category": "skill", "importance": 0.7, "metadata": {...}}` |
| POST | `/recall` | Search all layers `{"query": "...", "limit": 10, "min_score": 0.3}` |
| POST | `/forget` | Delete a memory `{"memory_id": "..."}` |

### Layer 3: Procedural
| Method | Path | Description |
|--------|------|-------------|
| POST | `/procedures/remember` | Store a procedure `{"text": "...", "steps": [...], "tags": [...]}` |
| POST | `/procedures/search` | Search procedures `{"query": "..."}` |
| POST | `/procedures/list` | List all procedures |

### Layer 4: Episodic
| Method | Path | Description |
|--------|------|-------------|
| POST | `/episodes/remember` | Store an episode `{"text": "...", "summary": "...", "tags": [...]}` |
| POST | `/episodes/search` | Search episodes `{"query": "..."}` |
| POST | `/episodes/list` | List all episodes with full metadata (title, tags, timestamp, outcome) |
| POST | `/sessions/complete` | Auto-store session summary → Layer 4 episodic |

### Layer 5: Reflective
| Method | Path | Description |
|--------|------|-------------|
| POST | `/reflect` | Store a reflection `{"text": "...", "insight": "...", "action": "..."}` |
| POST | `/reflections/search` | Search reflections `{"query": "..."}` |
| POST | `/reflections/list` | List all reflections |

### Skills
| Method | Path | Description |
|--------|------|-------------|
| POST | `/skills/search` | Semantic skill search `{"query": "..."}` |
| POST | `/skills/list` | List all indexed skills (115+) with names and categories |
| POST | `/skills/index` | Re-index all skills from Hermes skills directory. Uses SHA256 content-hash dedup and direct ChromaDB writes to bypass semantic dedup (avoids >85% similarity merging of similar SKILL.md files) |

### Dashboard
| Method | Path | Description |
|--------|------|-------------|
| GET | `/dashboard` | React SPA with 9 tabs: Overview, L1-L5, Skills, Search, How |

## Key Features

### Dedup Pipeline
- **Write-time**: SHA256 content-hash dedup in `/skills/index` — identical content skipped within a batch
- **Semantic dedup**: `Engram.remember()` checks ≥85% cosine similarity **within the same category** and boosts importance instead of creating duplicates (disabled for skills via `_semantic.remember()` bypass). Cross-category near-duplicates are stored as new memories — merging across categories silently discarded new content.
- **Consolidation**: Background daemon promotes frequently-accessed L2 memories to L3/L4/L5 based on recall count and importance thresholds

### Consolidation Thresholds
| Promotion | Min Recalls | Min Importance |
|-----------|-------------|----------------|
| L2 → L3 (Procedural) | 2 | 0.40 |
| L3 → L4 (Episodic) | 4 | 0.55 |
| L4 → L5 (Reflective) | 8 | 0.70 |

### Category Prefix Convention
Consolidation prepends layer prefixes to categories:
- `skill` → `procedural_skill` (L3) or `episodic_skill` (L4)
- `general` → `L3_general`, `L4_general`, etc.
- Search endpoints use substring matching (`"skill" in category`) to handle all variants

## Running

```bash
cd engram_memory
pip install -e .
python -m engram.server --port 8092
```

## July 2026 capability round

- **Hybrid search** — every recall fuses vector similarity with BM25 keyword hits (SQLite FTS5 sidecar, `keyword_index.db`) via reciprocal rank fusion. Exact identifiers (`CS8618`, `assembleDebug`) are found even when embeddings miss them. Disable per-call with `"hybrid": false`. The sidecar auto-rebuilds from ChromaDB if lost.
- **Recency-aware ranking** — newer memories outrank stale twins (30-day half-life boost). `/recall` accepts `since`/`until` ISO bounds for time-scoped queries.
- **Supersede** — `POST /memory/supersede {old_memory_id, new_content}` stores the updated belief and archives the old one (excluded from recall unless `"include_archived": true`). Use for "we switched from X to Y".
- **Feedback** — `POST /memory/feedback {memory_id, helpful}` adjusts importance (±0.05), feeds ranking, gates promotion (net-negative memories never promote), and archives memories voted unhelpful 3+ times with no helpful votes.
- **True consolidation** — with `ENGRAM_LLM_URL` set (any OpenAI-compatible endpoint, e.g. LM Studio), the daemon periodically distills clusters of ≥6 settled L4 episodes per category into one L5 reflection and archives the sources (linked via `consolidated_into`). Manual trigger: `POST /consolidate/summarize` (`{"dry_run": true}` to preview). Without the env var it's a clean no-op.
- **Scopes** — `remember` accepts `"scope"` (default `"shared"`). Scoped recall (`"scope": "atlas"`) returns that namespace plus shared; other scopes stay invisible. Dedup never merges across scopes.
- **Provenance** — writes stamp `source_agent`/`source_session` from body fields or `X-Agent-ID`/`X-Session-ID` headers (the MCP proxy sends `HERMES_AGENT_ID` automatically).
- **Retrieval evals** — `python evals/retrieval_eval.py` seeds a throwaway store from `evals/fixtures.json` and scores recall@5 / MRR against thresholds (non-zero exit on failure — CI-gateable). Add a fixture whenever recall misbehaves in production.
- **Embedding model versioning** — the index records its model (`embedding_model.json` + per-memory metadata); `/health` reports `embedding_model: mismatch` if the configured model changes. Migrate with `python scripts/reembed.py` (snapshots first, refuses to run without a backup).
- **Auth + snapshots** — set `ENGRAM_AUTH_TOKEN` to require `Authorization: Bearer <token>` on everything except `/health` (unset = open, backwards compatible). Daily JSON snapshots land in `<data_dir>/snapshots/` (last 7 kept); manual trigger `POST /snapshot`.

Env vars:
- `ENGRAM_DATA_DIR` — ChromaDB persistence path (default: `~/.hermes/engram_data/`)
- `ENGRAM_HOST` — Bind address (default: `127.0.0.1`)
- `ENGRAM_PORT` — HTTP API port (default: `8092`)
- `ENGRAM_SKILLS_DIR` — Skills directory for `/skills/index` (default: `<repo>/../.hermes/skills`)
- `ENGRAM_MCP_HOST` / `ENGRAM_MCP_PORT` — MCP server bind (default: `0.0.0.0:8100`)
- `ENGRAM_API_URL` — Override the API base URL the MCP servers proxy to (default derived from `ENGRAM_PORT`)
- `HERMES_HOME` — Where first-run bootstrap looks for `MEMORY.md`/`USER.md` to seed L2 (default: `~/.hermes`)
- `ENGRAM_AUTH_TOKEN` — Bearer token required on all endpoints except `/health` (unset = no auth)
- `ENGRAM_LLM_URL` / `ENGRAM_LLM_MODEL` / `ENGRAM_LLM_TIMEOUT` — OpenAI-compatible endpoint for consolidation summaries (unset = disabled)
- `ENGRAM_SUMMARIZE_INTERVAL_HOURS` — LLM consolidation cadence (default 6; 0 disables)
- `ENGRAM_SNAPSHOT_INTERVAL_HOURS` — snapshot cadence (default 24; 0 disables)
- `HERMES_AGENT_ID` — provenance stamp the MCP proxy attaches to writes

Server notes:
- Requests are handled by a **threaded** HTTP server — a long `/skills/index` run no longer blocks recalls.
- Write endpoints (`/remember`, `/procedures/remember`, `/episodes/remember`, `/reflect`) return **400** on empty content.
- `recall`'s `layers` parameter is honored: `{"layers": [3]}` returns only procedural hits.
- `access_count` (which drives L3/L4/L5 promotion) increments only for memories actually returned by a recall, not the internal candidate pool.
- Static dashboard files are served with path-traversal containment (anything resolving outside `dashboard/dist` is a 404).

## Tech Stack

- **Python 3.11+** — stdlib `http.server` (zero external server deps for core)
- **ChromaDB** — embedded vector DB (all-MiniLM-L6-v2, 384-dim)
- **React + Vite + TypeScript** — dashboard SPA
- **Sentence Transformers** — embedding generation

## Status

🟢 Active — all 5 layers live with 290+ memories, 115 indexed skills. Dashboard at `/dashboard`.

## License

MIT
