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
| GET | `/dashboard` or `/` | React SPA with 15 tabs: Overview, L1-L5, Skills, Profile, Synth, Metrics, Search, Knowledge Graph, Trust Scoring, Timeline, How |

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

### Docker (recommended)

```bash
# Build with Node + Python stages
docker build -t engram:latest .

# Run with persistent volume
docker run -d --name engram \
  --restart unless-stopped \
  -p 0.0.0.0:8092:8092 -p 0.0.0.0:8100:8100 \
  -v engram_data:/data/engram \
  engram:latest

# Or pull from GHCR
docker pull ghcr.io/weistekeng/engram:latest
docker tag ghcr.io/weistekeng/engram:latest engram:latest
# Then run as above
```

The Dockerfile uses **3-stage build**:
1. `python-builder` — installs Python deps (chromadb, sentence-transformers, mcp)
2. `dashboard-builder` — installs npm deps and builds React SPA (15 tabs)
3. `runtime` — copies only built artifacts (~250MB final image)

### CI/CD (GitLab → GHCR → Deploy)

Push to `main` triggers GitLab CI (`.gitlab-ci.yml`):
1. **Build** — multi-stage Docker build with Python + Node
2. **Push** — tags and pushes to `ghcr.io/weistekeng/engram:latest`
3. **Tag** (manual) — version tag for release tracking

Auto-deploy via cron (`engram_deploy.sh`):
- Polls GitLab every 3 minutes
- Detects new commits → pulls from GHCR → stops old container → starts new one
- Preserves ChromaDB data via `engram_data` Docker volume

### Local Development (legacy, no Docker)

```bash
cd engram_memory
export ENGRAM_DATA_DIR="F:/hermes/.hermes/engram_data"
export ENGRAM_HOST="0.0.0.0"
python -m engram.server_daemon
```

> **Note**: The server must use `server_daemon.py` (not `server.py`) — the latter has no `__main__` block. On Windows, `os.path.expanduser("~")` resolves to `C:\WINDOWS\system32\config\systemprofile`, so always set `ENGRAM_DATA_DIR` explicitly.

### Environment Variables

| Variable | Default (Docker) | Default (Local) | Description |
|----------|-----------------|-----------------|-------------|
| `ENGRAM_DATA_DIR` | `/data/engram` | `~/.hermes/engram_data/` | ChromaDB persistence path |
| `ENGRAM_HOST` | `0.0.0.0` | `127.0.0.1` | Bind address |
| `ENGRAM_SKILLS_DIR` | — | `.hermes/skills/` | Skills directory for indexing |

## MCP Server

Engram includes a built-in MCP server at `:8100/mcp` that auto-starts with the daemon. It exposes 8 tools:

| MCP Tool | Engram Endpoint | Description |
|----------|----------------|-------------|
| `mcp_engram_search_skills` | `POST /skills/search` | Semantic skill discovery |
| `mcp_engram_recall` | `POST /recall` | Cross-layer memory recall |
| `mcp_engram_remember` | `POST /remember` | Store memory with auto-dedup |
| `mcp_engram_store_procedure` | `POST /procedures/remember` | Store L3 procedure |
| `mcp_engram_store_episode` | `POST /episodes/remember` | Store L4 episode |
| `mcp_engram_index_skills` | `POST /skills/index` | Re-index all skills |
| `mcp_engram_reflect` | `POST /reflect` | Store L5 reflection |
| `mcp_engram_health` | `GET /health` | Health check |

Configure in any Hermes profile's `config.yaml`:
```yaml
mcp_servers:
  engram:
    url: "http://127.0.0.1:8100/mcp"
    timeout: 30
    connect_timeout: 10
```

## Hermes Memory Provider Plugin

Engram provides a Hermes memory provider plugin at `plugins/hermes-memory-provider/`. Install:

```bash
cp -r plugins/hermes-memory-provider $HERMES_HOME/plugins/engram
hermes config set memory.provider engram
```

Features: auto-prefetch, turn sync (L4 episodic), memory write mirror, session-end summarization, 4 agent tools.

## Tech Stack

- **Python 3.11+** — stdlib `http.server` + Uvicorn (MCP server)
- **ChromaDB** — embedded vector DB (all-MiniLM-L6-v2, 384-dim)
- **React + Vite + TypeScript** — dashboard SPA (15 tabs)
- **Sentence Transformers** — embedding generation
- **Docker** — 3-stage build (Python + Node), containerized deployment via GitLab CI → GHCR
- **MCP (Model Context Protocol)** — native Hermes tool integration on port 8100

## Status

🟢 Active — all 5 layers live with auto-promotion, junk detection, Docker CI/CD pipeline. Dashboard at `/dashboard` with 15 tabs (React SPA). MCP server on port 8100. Memory provider plugin available.

## License

MIT
