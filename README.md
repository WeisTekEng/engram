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

All 5 layers are **fully live** with automatic promotion: frequently recalled memories graduate L2 → L3 → L4 → L5 based on access count × importance.

## API

All endpoints at `http://<host>:8092/`. JSON request/response.

### Core Memory

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Server health + layer counts, dedup/junk stats, uptime |
| GET | `/stats` | Full memory stats (count, categories, embedding model, dimensions) |
| GET | `/metrics` | Query analytics, hit rates, merge rates, request latency |
| GET | `/layers` | List all available layers |
| GET | `/distribution` | Category distribution across layers |
| GET | `/entities` | Named entities extracted from memories |
| GET | `/sessions/timeline` | Session timeline by day (L4) |
| GET | `/related/{id}` | Semantically related memories to a given ID |
| GET | `/memory/{id}` | Fetch single memory with full metadata |
| GET | `/export` | Export all memories as JSON (backup/round-trip) |
| POST | `/remember` | Store a memory with dedup + junk detection |
| POST | `/recall` | Unified cross-layer semantic search |
| POST | `/forget` | Delete memory by ID |
| POST | `/consolidate` | Manual consolidation trigger |

### Layer 3: Procedural

| Method | Path | Description |
|--------|------|-------------|
| POST | `/procedures/remember` | Store a procedure `{"content": "...", "name": "...", "steps": "..."}` |
| POST | `/procedures/search` | Search procedures `{"query": "..."}` |
| POST | `/procedures/list` | List all procedures |

### Layer 4: Episodic

| Method | Path | Description |
|--------|------|-------------|
| POST | `/episodes/remember` | Store an episode `{"content": "...", "title": "...", "tags": [...]}` |
| POST | `/episodes/search` | Search episodes `{"query": "..."}` |
| POST | `/episodes/list` | List all episodes with full metadata (title, tags, timestamp, outcome) |
| POST | `/sessions/complete` | Auto-feed session summary → Layer 4 episodic (idempotent via session_id) |

### Layer 5: Reflective

| Method | Path | Description |
|--------|------|-------------|
| POST | `/reflect` | Store a reflection `{"content": "...", "topic": "...", "insight": "...", "action": "..."}` |
| POST | `/reflections/search` | Search reflections `{"query": "..."}` |
| POST | `/reflections/list` | List all reflections |

### Skills

| Method | Path | Description |
|--------|------|-------------|
| POST | `/skills/search` | Semantic skill search `{"query": "..."}` |
| POST | `/skills/list` | List all indexed skills with names and categories |
| POST | `/skills/index` | Re-index all skills from Hermes skills directory. Uses SHA256 content-hash dedup and direct ChromaDB writes to bypass semantic dedup (avoids >85% similarity merging of similar SKILL.md files) |

### Dashboard

| Method | Path | Description |
|--------|------|-------------|
| GET | `/dashboard` or `/` | Vanilla JS SPA with 6 tabs: Overview, L1, L2, L3-5, Search, How |

## Key Features

### Dedup Pipeline
- **Write-time**: SHA256 content-hash dedup in `/skills/index` — identical content skipped within a batch
- **Semantic dedup**: `Engram.remember()` checks ≥85% cosine similarity and boosts importance instead of creating duplicates (disabled for skills via `_semantic.remember()` bypass)
- **Junk detection**: bare markdown headers, test debris, keymash strings, loading-bar artifacts — all rejected before entering ChromaDB
- **Consolidation**: Background daemon promotes frequently-accessed L2 memories to L3/L4/L5 based on recall count and importance thresholds, decays old memories (>30 days), purges cruft (<0.05 importance)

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

### Local (Python)

```bash
cd engram_memory
pip install -e .
python -m engram.server --port 8092
```

### Docker

```bash
# Build
docker build -t engram:latest .

# Run with persistent volume
docker run -d --name engram \
  --restart unless-stopped \
  -p 8092:8092 -p 8100:8100 \
  -v engram_data:/data/engram \
  engram:latest
```

### CI/CD (GitLab → GHCR → Deploy)

Push to `main` triggers GitLab CI:
1. Builds Docker image
2. Pushes to `ghcr.io/weistekeng/engram:latest`
3. Deploy script on host pulls and restarts the container

See `.gitlab-ci.yml` and `engram_deploy.sh` for details.

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `ENGRAM_DATA_DIR` | `~/.hermes/engram_data/` | ChromaDB persistence path |
| `ENGRAM_HOST` | `127.0.0.1` | Bind address |
| `ENGRAM_SKILLS_DIR` | `.hermes/skills/` | Skills directory for indexing |

## Tech Stack

- **Python 3.11+** — stdlib `http.server` (zero external server deps for core)
- **ChromaDB** — embedded vector DB (all-MiniLM-L6-v2, 384-dim)
- **Vanilla JS** — dashboard SPA (no framework overhead)
- **Sentence Transformers** — embedding generation
- **Docker** — containerized deployment via GitLab CI → GHCR
- **NSSM** — Windows service wrapper (legacy, being replaced by Docker)

## Status

🟢 Active — all 5 layers live with auto-promotion, junk detection, Docker CI/CD pipeline. Dashboard at `/dashboard` with 6 tabs.

## License

MIT
