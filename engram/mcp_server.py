"""MCP server for Engram — exposes semantic memory tools via Model Context Protocol.

Runs on port 8100 with StreamableHTTP transport at /mcp.
Integrated into the Engram server_daemon; does NOT need a separate service.

Connect from any Hermes profile via:
    mcp_servers:
      engram:
        url: "http://127.0.0.1:8100/mcp"
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

import httpx

from mcp.server.fastmcp import FastMCP

logger = logging.getLogger("engram.mcp")

# Engram's own HTTP API — MCP server proxies through this.
# Respects the same env vars server_daemon uses, so changing ENGRAM_PORT
# doesn't silently orphan the MCP proxy.
ENGRAM_API = os.environ.get(
    "ENGRAM_API_URL",
    f"http://127.0.0.1:{os.environ.get('ENGRAM_PORT', '8092')}",
)

mcp = FastMCP(
    "Engram",
    instructions="Semantic memory server — search skills, recall memories, and store new knowledge.",
    host="0.0.0.0",  # accessible from any profile on this machine
    port=8100,
    streamable_http_path="/mcp",
    warn_on_duplicate_tools=False,
)

# ── helpers ──────────────────────────────────────────────────────────────

_client: httpx.Client | None = None


def _api() -> httpx.Client:
    global _client
    if _client is None:
        headers = {}
        token = os.environ.get("ENGRAM_AUTH_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        agent = os.environ.get("HERMES_AGENT_ID", "").strip()
        if agent:
            headers["X-Agent-ID"] = agent
        _client = httpx.Client(base_url=ENGRAM_API, timeout=15.0, headers=headers)
    return _client


def _post(path: str, body: dict | None = None) -> dict[str, Any]:
    """POST to Engram's HTTP API and return the JSON response."""
    r = _api().post(path, json=body or {}, headers={"Content-Type": "application/json"})
    r.raise_for_status()
    return r.json()


# ── tools ────────────────────────────────────────────────────────────────


@mcp.tool(
    name="engram_search_skills",
    description="Search Engram's skill index semantically. Returns relevant skills with scores.",
)
def search_skills(
    query: str,
    limit: int = 5,
    min_score: float = 0.4,
) -> str:
    """Search skills by semantic similarity to *query*."""
    result = _post(
        "/skills/search",
        {"query": query, "limit": limit, "min_score": min_score},
    )
    # The HTTP API returns hits under "skills" (see server.py /skills/search).
    # This previously read "results", which never exists — so this tool
    # returned an empty list for every query.
    hits = result.get("skills", [])
    if not hits:
        return json.dumps({"count": 0, "results": []})
    return json.dumps(
        {
            "count": len(hits),
            "results": [
                {
                    "name": h.get("name", "?"),
                    "description": h.get("description", ""),
                    "score": round(h.get("score", 0), 3),
                }
                for h in hits
            ],
        },
        indent=2,
    )


@mcp.tool(
    name="engram_recall",
    description="Recall memories from Engram by semantic similarity. Returns unified results across all memory layers.",
)
def recall(
    query: str,
    min_score: float = 0.3,
    limit: int = 5,
    scope: str = "",
    since: str = "",
    until: str = "",
) -> str:
    """Recall memories matching *query* (hybrid vector + keyword search).

    scope: restrict to a namespace (plus shared memories).
    since/until: ISO 8601 bounds on when the memory was created.
    Returned memory_id values can be passed to engram_feedback /
    engram_supersede."""
    body: dict[str, Any] = {"query": query, "min_score": min_score, "limit": limit}
    if scope:
        body["scope"] = scope
    if since:
        body["since"] = since
    if until:
        body["until"] = until
    result = _post("/recall", body)
    return json.dumps(
        {
            "count": result.get("count", 0),
            "unified": [
                {
                    "memory_id": u.get("memory_id", ""),
                    "content": u.get("content", "")[:200],
                    "layer": u.get("layer", "?"),
                    "score": round(u.get("combined_score", u.get("score", 0)), 3),
                    "category": u.get("category", ""),
                    "importance": u.get("importance", 0),
                    "keyword_match": u.get("keyword_match", False),
                }
                for u in result.get("unified", [])
            ],
        },
        indent=2,
    )


@mcp.tool(
    name="engram_remember",
    description="Store a new memory in Engram. The content is semantically deduplicated (0.85 threshold).",
)
def remember(
    content: str,
    category: str = "general",
    importance: float = 0.5,
    scope: str = "shared",
) -> str:
    """Store *content* into Engram's semantic memory.

    scope: "shared" (default, visible to all agents) or a private
    namespace like your agent name — private memories only surface for
    recalls that ask for that scope."""
    result = _post(
        "/remember",
        {
            "content": content,
            "layer": 2,
            "category": category,
            "importance": importance,
            "scope": scope or "shared",
            "metadata": {"source": "mcp-client"},
        },
    )
    return json.dumps(
        {
            # "merged" means the content was absorbed into an existing
            # near-duplicate memory instead of being stored as new.
            "status": result.get("status", "stored"),
            "memory_id": result.get("memory_id", ""),
            "merged": result.get("merged", False),
            "new_importance": result.get("new_importance"),
        },
        indent=2,
    )


@mcp.tool(
    name="engram_store_procedure",
    description="Store a reusable procedure (workflow) in Engram Layer 3 procedural memory.",
)
def store_procedure(
    name: str,
    content: str,
    steps: str = "",
    domain: str = "general",
) -> str:
    """Store a workflow/procedure in Engram's Layer 3 procedural memory."""
    result = _post(
        "/procedures/remember",
        {"name": name, "content": content, "steps": steps, "domain": domain},
    )
    return json.dumps(
        {
            "status": "stored",
            "memory_id": result.get("memory_id", ""),
            "layer": 3,
        },
        indent=2,
    )


@mcp.tool(
    name="engram_store_episode",
    description="Store a session episode or key event in Engram Layer 4 episodic memory.",
)
def store_episode(
    title: str,
    content: str,
    tags: str = "",
    outcome: str = "",
) -> str:
    """Store an episode/session summary in Engram's Layer 4 episodic memory."""
    result = _post(
        "/episodes/remember",
        {
            "title": title,
            "content": content,
            "tags": [t.strip() for t in tags.split(",") if t.strip()] if tags else [],
            "outcome": outcome,
        },
    )
    return json.dumps(
        {
            "status": "stored",
            "memory_id": result.get("memory_id", ""),
            "layer": 4,
        },
        indent=2,
    )


@mcp.tool(
    name="engram_index_skills",
    description="Re-index all skills from disk into Engram. Call after adding/updating skills.",
)
def index_skills() -> str:
    """Scan all SKILL.md files and re-index into Engram."""
    result = _post("/skills/index")
    return json.dumps(
        {
            "status": result.get("status", "done"),
            "count": result.get("count", 0),
            "skipped_duplicates": result.get("skipped_duplicates", 0),
        },
        indent=2,
    )


@mcp.tool(
    name="engram_supersede",
    description="Replace a stale memory with an updated belief. The old memory is archived (no longer recalled) and linked to its replacement. Use when something has CHANGED (\'we switched from X to Y\'), not for brand-new facts.",
)
def supersede(
    old_memory_id: str,
    new_content: str,
    importance: float = -1.0,
) -> str:
    """Archive *old_memory_id* and store *new_content* in its place."""
    body: dict[str, Any] = {"old_memory_id": old_memory_id, "new_content": new_content}
    if importance >= 0:
        body["importance"] = importance
    result = _post("/memory/supersede", body)
    return json.dumps(result, indent=2)


@mcp.tool(
    name="engram_feedback",
    description="Report whether a recalled memory was actually useful. Helpful votes boost its importance and promotion; repeated unhelpful votes decay and eventually archive it. Call this after acting on a recalled memory.",
)
def feedback(
    memory_id: str,
    helpful: bool,
    note: str = "",
) -> str:
    """Record a helpful/unhelpful vote for *memory_id*."""
    result = _post(
        "/memory/feedback",
        {"memory_id": memory_id, "helpful": helpful, "note": note},
    )
    return json.dumps(result, indent=2)


@mcp.tool(
    name="engram_health",
    description="Check if Engram server is running and get basic stats.",
)
def health() -> str:
    """Get Engram server health status."""
    try:
        r = _api().get("/health")
        r.raise_for_status()
        result = r.json()
    except Exception as e:
        return json.dumps({"status": "unreachable", "error": str(e)}, indent=2)
    return json.dumps(
        {
            "status": result.get("status", "?"),
            "uptime_seconds": result.get("uptime_seconds", 0),
            "total_memories": result.get("total_memories", 0),
            "layers": {
                k: v.get("count", 0)
                for k, v in (result.get("layers") or {}).items()
            },
            "checks": result.get("checks", {}),
        },
        indent=2,
    )


# ── server lifecycle ─────────────────────────────────────────────────────

_thread: threading.Thread | None = None


def start(host: str = "0.0.0.0", port: int = 8100) -> None:
    """Start the Engram MCP server in a background daemon thread."""
    global _thread

    if _thread is not None and _thread.is_alive():
        logger.info("MCP server already running (thread alive)")
        return

    def _run() -> None:
        logger.info("Starting Engram MCP server on %s:%d/mcp", host, port)
        try:
            mcp.host = host
            mcp.port = port
            mcp.run(transport="streamable-http")
        except Exception:
            logger.exception("MCP server crashed")
            raise

    _thread = threading.Thread(target=_run, daemon=True, name="engram-mcp")
    _thread.start()
    logger.info("Engram MCP server thread started")


def stop() -> None:
    """Signal the MCP server to stop (best-effort)."""
    global _thread
    if _thread is not None and _thread.is_alive():
        logger.info("Stopping Engram MCP server...")
        # FastMCP's run() blocks; no clean stop mechanism exposed.
        # The daemon thread will be killed when the main process exits.
        _thread = None
        logger.info("Engram MCP server will stop on process exit")


# ── standalone entry point ───────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    print("[Engram MCP] Starting standalone on port 8100...")
    mcp.run(transport="streamable-http")
