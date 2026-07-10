# Engram Memory Provider Plugin

Engram as a Hermes Agent memory provider plugin. Wraps Engram's HTTP API
(port 8092) as a `MemoryProvider` for automatic context injection, turn sync,
memory mirroring, and 4 agent-accessible tools.

## How It Works

When activated, the Engram memory provider:

1. **System prompt** — Tells the agent Engram is active and how to use its tools
2. **Pre-fetch** — Before each LLM call, queries Engram's `/recall` endpoint with
   the user's message as the query. Results are wrapped in a `<memory-context>`
   fence and injected into the API copy (never persisted to session history)
3. **Turn sync** — After each completed turn, stores it as an episodic memory
   in Engram via `/episodes/remember` (background thread, non-blocking)
4. **Memory mirror** — When the agent writes to built-in Hermes memory via the
   `memory` tool, the content is mirrored to Engram's semantic index via
   `/remember` (background thread)
5. **Session end** — On session exit, stores a brief summary via
   `/sessions/complete`

## Requirements

- Engram HTTP server running (default: `http://127.0.0.1:8092`)
- No Python SDK or CLI required — uses stdlib `urllib` only

## Installation

```bash
# 1. Create the plugin directory
mkdir -p $HERMES_HOME/plugins/engram

# 2. Copy plugin files
cp -r plugins/hermes-memory-provider/* $HERMES_HOME/plugins/engram/

# 3. Or symlink
ln -sf /path/to/engram/repo/plugins/hermes-memory-provider $HERMES_HOME/plugins/engram
```

## Configuration

### via wizard (recommended)

```bash
hermes memory setup
# Select "engram" from the provider list
```

### via config.yaml + .env

```yaml
# config.yaml
memory:
  provider: engram
```

```bash
# .env (profile-scoped)
ENGRAM_BASE_URL=http://127.0.0.1:8092
```

The default base URL is `http://127.0.0.1:8092` — only set `ENGRAM_BASE_URL`
if Engram runs on a different host or port.

## Verification

```bash
# Check provider status
hermes memory status
# Expected: Active provider: engram

# Check tools are registered
hermes tools list | grep engram
# Expected: engram_search, engram_remember, engram_forget, engram_health
```

## Tools

| Tool | Description |
|------|-------------|
| `engram_search(query, limit, min_score)` | Semantic search across all memory layers |
| `engram_remember(content, category, importance)` | Store a durable fact with auto-dedup |
| `engram_forget(memory_id)` | Delete a memory by ID |
| `engram_health()` | Check server status, layer counts, uptime |

## Upgrade Safety

This is a **user-installed plugin** at `$HERMES_HOME/plugins/engram/`.
Hermes Agent updates overwrite `$HERMES_HOME/hermes-agent/` — this
directory is never touched.

Engram server is managed separately (NSSM service or Docker) and is
unaffected by Hermes updates.

## Files

| File | Purpose |
|------|---------|
| `__init__.py` | MemoryProvider implementation + register() entry point |
| `plugin.yaml` | Plugin metadata |
| `README.md` | This file |
