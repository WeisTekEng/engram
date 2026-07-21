#!/usr/bin/env python3
"""MCP server that wraps Engram's HTTP API as native Hermes tools.

Place this in the Engram codebase directory (F:/hermes/engram_memory/).
Configure in any Hermes profile's config.yaml under mcp_servers:

  mcp_servers:
    engram:
      command: "python"
      args: ["F:/hermes/engram_memory/mcp_engram_server.py"]

Tools appear as mcp_engram_* in the agent's tool list.
"""

from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from typing import Any

from mcp.server import FastMCP

ENGRAM_BASE = os.environ.get(
    "ENGRAM_API_URL",
    f"http://127.0.0.1:{os.environ.get('ENGRAM_PORT', '8092')}",
)
TIMEOUT = 15

mcp = FastMCP("engram", instructions="Query Engram's semantic memory: skill search, memory recall, knowledge storage.")


# ── helpers ──────────────────────────────────────────────────────────────

def _post(path: str, payload: dict[str, Any]) -> str:
    """POST JSON to Engram, return formatted response."""
    url = f"{ENGRAM_BASE}{path}"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read().decode("utf-8")
            # Pretty-print for readability
            parsed = json.loads(body)
            return json.dumps(parsed, indent=2, ensure_ascii=False)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return json.dumps({"error": f"HTTP {e.code}", "detail": body}, indent=2)
    except urllib.error.URLError as e:
        return json.dumps({"error": f"Connection failed: {e.reason}"}, indent=2)


# ── tools ─────────────────────────────────────────────────────────────────


@mcp.tool()
def engram_search_skills(query: str, limit: int = 5) -> str:
    """Search Engram's skill index semantically. Returns relevant skills with scores.

    Args:
        query: The search query describing the task or topic.
        limit: Max results to return (default 5, max 20).
    """
    return _post("/skills/search", {"query": query, "limit": min(limit, 20)})


@mcp.tool()
def engram_recall(query: str, min_score: float = 0.3, limit: int = 5) -> str:
    """Recall memories from Engram across all layers (semantic, procedural, episodic, reflections).

    Args:
        query: The search query — what you want to remember.
        min_score: Minimum relevance score (0.0-1.0, default 0.3).
        limit: Max results to return (default 5, max 20).
    """
    return _post("/recall", {"query": query, "min_score": max(0.0, min(1.0, min_score)), "limit": min(limit, 20)})


@mcp.tool()
def engram_remember(content: str, category: str = "general", importance: float = 0.7) -> str:
    """Store a new memory in Engram's semantic index (auto-dedup at 0.85 threshold).

    Args:
        content: The memory text to store.
        category: Category label (e.g. 'project', 'user_preference', 'environment', 'scheduler_knowledge', 'lesson_learned').
        importance: How important this memory is (0.0-1.0, default 0.7). Higher = more likely to surface.
    """
    return _post("/remember", {"content": content, "layer": 2, "category": category, "importance": max(0.0, min(1.0, importance))})


@mcp.tool()
def engram_index_skills() -> str:
    """Re-index all skills from disk into Engram. Call after adding or updating skill files."""
    return _post("/skills/index", {})


@mcp.tool()
def engram_store_procedure(name: str, content: str, steps: str = "", domain: str = "general") -> str:
    """Store a reusable procedure (workflow) in Engram's Layer 3 procedural memory.

    Args:
        name: Short name for this procedure.
        content: Full description of the procedure.
        steps: Step-by-step instructions (one per line).
        domain: Domain/category (e.g. 'devops', 'build', 'deploy').
    """
    return _post("/procedures/remember", {"name": name, "content": content, "steps": steps, "domain": domain})


@mcp.tool()
def engram_store_episode(title: str, content: str, tags: str = "", outcome: str = "") -> str:
    """Store a session episode or key event in Engram's Layer 4 episodic memory.

    Args:
        title: Short title for this episode.
        content: Full description of what happened.
        tags: Comma-separated tags for categorisation.
        outcome: What resulted (e.g. 'success', 'blocked', 'partial').
    """
    return _post("/episodes/remember", {"title": title, "content": content, "tags": tags, "outcome": outcome})


@mcp.tool()
def engram_reflect(content: str) -> str:
    """Store a self-reflection or insight about what worked/didn't in Engram's Layer 5.

    Args:
        content: The reflection or insight text.
    """
    return _post("/reflect", {"content": content})


@mcp.tool()
def engram_health() -> str:
    """Check if Engram server is running and get basic stats (memory count, layers, uptime)."""
    url = f"{ENGRAM_BASE}/health"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
            body = resp.read().decode("utf-8")
            return json.dumps(json.loads(body), indent=2, ensure_ascii=False)
    except urllib.error.URLError as e:
        return json.dumps({"status": "unreachable", "error": str(e.reason)}, indent=2)


# ── entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run(transport="stdio")
