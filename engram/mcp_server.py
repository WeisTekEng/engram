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
import threading
import time
from typing import Any

import httpx

from mcp.server.fastmcp import FastMCP

logger = logging.getLogger("engram.mcp")

# Engram's own HTTP API — MCP server proxies through this
ENGRAM_API = "http://127.0.0.1:8092"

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
        _client = httpx.Client(base_url=ENGRAM_API, timeout=15.0)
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
    # result is already a dict from _post
    hits = result.get("results", [])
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
) -> str:
    """Recall memories semantically matching *query*."""
    result = _post("/recall", {"query": query, "min_score": min_score, "limit": limit})
    return json.dumps(
        {
            "count": result.get("count", 0),
            "unified": [
                {
                    "content": u.get("content", "")[:200],
                    "layer": u.get("layer", "?"),
                    "score": round(u.get("combined_score", u.get("score", 0)), 3),
                    "category": u.get("category", ""),
                    "importance": u.get("importance", 0),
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
) -> str:
    """Store *content* into Engram's semantic memory."""
    result = _post(
        "/remember",
        {
            "content": content,
            "layer": 2,
            "category": category,
            "importance": importance,
            "metadata": {"source": "mcp-client"},
        },
    )
    return json.dumps(
        {
            "status": "stored",
            "memory_id": result.get("memory_id", ""),
            "dedup_merged": result.get("dedup_merged", False),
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
            "skills_indexed": result.get("skills_indexed", 0),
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
