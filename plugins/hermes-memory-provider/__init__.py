"""Engram memory provider plugin — MemoryProvider interface.

Engram is a standalone 5-layer semantic memory server (ChromaDB + all-MiniLM-L6-v2)
running on port 8092 with a built-in MCP server on port 8100.

This plugin wraps Engram's HTTP API as a Hermes MemoryProvider, giving the agent:
- Auto-injected context before each turn (via prefetch → POST /recall)
- Persistent turn sync (via sync_turn → POST /episodes/remember)
- Memory write mirroring (via on_memory_write → POST /remember)
- 4 agent-accessible tools (engram_search, engram_remember, engram_forget, engram_health)

Configuration (profile-scoped, via .env):
  ENGRAM_BASE_URL — Engram HTTP API base (default: http://127.0.0.1:8092)

Upgrade safety: This is a USER-INSTALLED plugin living at $HERMES_HOME/plugins/engram/.
Hermes Agent updates ($HERMES_HOME/hermes-agent/) never touch this directory.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from agent.memory_provider import MemoryProvider
from tools.registry import tool_error

logger = logging.getLogger(__name__)

# -- Constants ----------------------------------------------------------------

_DEFAULT_BASE_URL = "http://127.0.0.1:8092"
_API_TIMEOUT = 10      # general API timeout
_SYNC_TIMEOUT = 30     # sync_turn can take longer (episodic write)
_QUERY_TIMEOUT = 10    # recall queries
_MIN_QUERY_LEN = 10    # skip prefetch for very short messages

# -- HTTP helpers -------------------------------------------------------------


def _api_url(base: str, path: str) -> str:
    """Join base URL and path, stripping trailing/leading slashes."""
    return f"{base.rstrip('/')}/{path.lstrip('/')}"


def _api_post(url: str, data: dict, timeout: int = _API_TIMEOUT) -> dict:
    """POST JSON to Engram API, return parsed response."""
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return {"error": f"HTTP {e.code}: {body}"}
    except urllib.error.URLError as e:
        return {"error": f"Connection failed: {e.reason}"}
    except TimeoutError:
        return {"error": f"Request timed out after {timeout}s"}
    except json.JSONDecodeError:
        return {"error": "Non-JSON response from Engram"}


def _api_get(url: str, timeout: int = _API_TIMEOUT) -> dict:
    """GET from Engram API, return parsed response."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return {"error": f"HTTP {e.code}: {body}"}
    except urllib.error.URLError as e:
        return {"error": f"Connection failed: {e.reason}"}
    except TimeoutError:
        return {"error": f"Request timed out after {timeout}s"}
    except json.JSONDecodeError:
        return {"error": "Non-JSON response from Engram"}


# -- Tool schemas -------------------------------------------------------------

ENGRAM_SEARCH_SCHEMA = {
    "name": "engram_search",
    "description": (
        "Semantically search Engram's persistent memory across all layers "
        "(hot cache, semantic index, procedures, episodes, reflections). "
        "Returns relevant context from past sessions, stored facts, and "
        "procedural knowledge. Use this for any question where past context "
        "would help inform the response."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "What to search for — natural language query.",
            },
            "limit": {
                "type": "integer",
                "description": "Max results (default: 10, max: 20).",
                "default": 10,
            },
            "min_score": {
                "type": "number",
                "description": "Minimum relevance score 0.0–1.0 (default: 0.3).",
                "default": 0.3,
            },
        },
        "required": ["query"],
    },
}

ENGRAM_REMEMBER_SCHEMA = {
    "name": "engram_remember",
    "description": (
        "Store an explicit fact, preference, or piece of knowledge in Engram's "
        "semantic memory. Engram auto-deduplicates (0.85 similarity threshold) "
        "and promotes frequently-recalled memories to higher layers. Use for "
        "user preferences, project conventions, architectural decisions, and "
        "other durable knowledge."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "The fact or knowledge to remember.",
            },
            "category": {
                "type": "string",
                "description": "Category: 'project', 'user_preference', 'environment', 'lesson_learned', 'general'.",
                "default": "general",
            },
            "importance": {
                "type": "number",
                "description": "Importance 0.0–1.0 (default: 0.7). Higher = more likely to surface on recall.",
                "default": 0.7,
            },
        },
        "required": ["content"],
    },
}

ENGRAM_FORGET_SCHEMA = {
    "name": "engram_forget",
    "description": (
        "Delete a memory from Engram by its memory_id. Use when a stored memory "
        "is incorrect, outdated, or no longer relevant. Get the memory_id from "
        "engram_search results."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "memory_id": {
                "type": "string",
                "description": "The memory_id to delete (from engram_search results).",
            },
        },
        "required": ["memory_id"],
    },
}

ENGRAM_HEALTH_SCHEMA = {
    "name": "engram_health",
    "description": (
        "Check Engram memory server status — connection health, uptime, "
        "memory counts per layer, and dedup statistics. Use this before "
        "other Engram operations to verify the server is running."
    ),
    "parameters": {"type": "object", "properties": {}, "required": []},
}


# -- MemoryProvider implementation --------------------------------------------


class EngramMemoryProvider(MemoryProvider):
    """Engram 5-layer semantic memory via HTTP API."""

    def __init__(self) -> None:
        self._base_url: str = ""
        self._session_id: str = ""
        self._turn_count: int = 0
        self._sync_thread: Optional[threading.Thread] = None
        self._hermes_home: str = ""

    # -- Identity -------------------------------------------------------------

    @property
    def name(self) -> str:
        return "engram"

    # -- Availability check ---------------------------------------------------

    def is_available(self) -> bool:
        """Check if Engram HTTP server is reachable. No SDK required."""
        base_url = os.environ.get("ENGRAM_BASE_URL", _DEFAULT_BASE_URL)
        health_url = _api_url(base_url, "health")
        result = _api_get(health_url, timeout=5)
        return result.get("status") == "ok"

    # -- Config schema --------------------------------------------------------

    def get_config_schema(self) -> List[Dict[str, Any]]:
        return [
            {
                "key": "base_url",
                "description": "Engram HTTP API base URL",
                "default": _DEFAULT_BASE_URL,
                "env_var": "ENGRAM_BASE_URL",
            },
        ]

    def save_config(self, values: Dict[str, Any], hermes_home: str) -> None:
        """No-op: config is env-var-only, saved to .env by hermes memory setup."""
        pass

    # -- Initialization -------------------------------------------------------

    def initialize(self, session_id: str, **kwargs) -> None:
        self._base_url = os.environ.get("ENGRAM_BASE_URL", _DEFAULT_BASE_URL)
        self._session_id = session_id
        self._turn_count = 0
        self._hermes_home = kwargs.get("hermes_home", "")
        logger.info(
            "Engram memory provider initialized (base_url=%s, session=%s)",
            self._base_url, session_id,
        )

    # -- System prompt block --------------------------------------------------

    def system_prompt_block(self) -> str:
        return (
            "# Engram Memory\n"
            "Active. 5-layer semantic memory server running locally.\n"
            "Engram provides persistent cross-session recall with auto-dedup "
            "and hierarchical layer promotion (frequent facts rise to higher "
            "layers automatically).\n"
            "Use engram_search to query past knowledge, engram_remember to "
            "store durable facts, engram_forget to delete stale entries, and "
            "engram_health to check server status.\n"
            "Context is automatically fetched before each turn — you do not "
            "need to explicitly query Engram for the current topic."
        )

    # -- Prefetch (auto-context injection) ------------------------------------

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """Recall relevant context from Engram before each turn.

        The result is wrapped in a <memory-context> fence by the MemoryManager
        and injected into the API message — never persisted to session history.
        """
        if not query or len(query.strip()) < _MIN_QUERY_LEN:
            return ""

        recall_url = _api_url(self._base_url, "recall")
        result = _api_post(
            recall_url,
            {"query": query.strip()[:5000], "min_score": 0.3, "limit": 10},
            timeout=_QUERY_TIMEOUT,
        )

        if "error" in result:
            return ""

        # Build compact context from unified results
        parts: list[str] = []
        unified = result.get("unified", [])
        hot_cache = result.get("hot_cache", [])

        if hot_cache:
            # Include up to 3 hot cache items
            for item in hot_cache[:3]:
                if isinstance(item, str) and item.strip():
                    parts.append(item.strip())

        for hit in unified[:7]:
            content = hit.get("content", "")
            if isinstance(content, str) and content.strip():
                score = hit.get("combined_score", 0)
                layer = hit.get("layer", "")
                parts.append(f"[{layer}] {content.strip()[:600]} (score: {score:.2f})")

        if not parts:
            return ""

        return "## Engram Context\n" + "\n\n".join(parts)

    def queue_prefetch(self, query: str, *, session_id: str = "") -> None:
        """No-op: prefetch() runs synchronously at turn start via MemoryManager."""
        pass

    # -- Turn sync ------------------------------------------------------------

    def sync_turn(
        self,
        user_content: str,
        assistant_content: str,
        *,
        session_id: str = "",
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Store completed turn as an episodic memory in background."""
        self._turn_count += 1

        if len(user_content.strip()) < _MIN_QUERY_LEN:
            return

        def _sync() -> None:
            try:
                episode_url = _api_url(self._base_url, "episodes/remember")
                _api_post(
                    episode_url,
                    {
                        "title": f"Turn {self._turn_count}",
                        "content": f"User: {user_content[:2000]}\nAssistant: {assistant_content[:2000]}",
                        "tags": "hermes-memory-provider,auto-sync",
                        "outcome": "synced",
                    },
                    timeout=_SYNC_TIMEOUT,
                )
            except Exception as e:
                logger.debug("Engram sync_turn failed: %s", e)

        if self._sync_thread and self._sync_thread.is_alive():
            self._sync_thread.join(timeout=5.0)

        self._sync_thread = threading.Thread(
            target=_sync, daemon=True, name="engram-sync"
        )
        self._sync_thread.start()

    # -- Tool schemas ---------------------------------------------------------

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        return [
            ENGRAM_SEARCH_SCHEMA,
            ENGRAM_REMEMBER_SCHEMA,
            ENGRAM_FORGET_SCHEMA,
            ENGRAM_HEALTH_SCHEMA,
        ]

    def handle_tool_call(self, tool_name: str, args: Dict[str, Any], **kwargs) -> str:
        handlers = {
            "engram_search": self._tool_search,
            "engram_remember": self._tool_remember,
            "engram_forget": self._tool_forget,
            "engram_health": self._tool_health,
        }
        handler = handlers.get(tool_name)
        if handler:
            return handler(args)
        return tool_error(f"Unknown Engram tool: {tool_name}")

    # -- Optional hooks -------------------------------------------------------

    def on_memory_write(
        self,
        action: str,
        target: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Mirror built-in Hermes memory writes to Engram."""
        if action not in {"add", "replace"} or not content:
            return

        category_map = {
            "user": "user_preference",
            "memory": "lesson_learned",
        }
        cat = category_map.get(target, "general")

        def _write() -> None:
            try:
                remember_url = _api_url(self._base_url, "remember")
                _api_post(
                    remember_url,
                    {
                        "content": content,
                        "layer": 2,
                        "category": cat,
                        "importance": 0.85,
                        "metadata": {"source": "hermes-memory-mirror", "target": target},
                    },
                    timeout=_API_TIMEOUT,
                )
            except Exception as e:
                logger.debug("Engram memory mirror failed: %s", e)

        t = threading.Thread(target=_write, daemon=True, name="engram-memwrite")
        t.start()

    def on_session_end(self, messages: List[Dict[str, Any]]) -> None:
        """Store session-ending summary if there's content to extract."""
        if not messages:
            return

        try:
            # Summarize last few exchanges
            recent = []
            for msg in messages[-6:]:
                role = msg.get("role", "")
                content = msg.get("content", "")
                if isinstance(content, str) and content.strip() and role in {"user", "assistant"}:
                    recent.append(f"{role}: {content[:300]}")

            if recent:
                session_url = _api_url(self._base_url, "sessions/complete")
                _api_post(
                    session_url,
                    {
                        "summary": " | ".join(recent[-3:]),
                        "outcome": "completed",
                        "session_id": self._session_id,
                        "title": f"Session {self._session_id[:8]}",
                        "tags": "hermes-memory-provider,session-end",
                        "importance": 0.5,
                    },
                    timeout=_SYNC_TIMEOUT,
                )
        except Exception as e:
            logger.debug("Engram on_session_end failed: %s", e)

    # -- Clean shutdown -------------------------------------------------------

    def shutdown(self) -> None:
        if self._sync_thread and self._sync_thread.is_alive():
            self._sync_thread.join(timeout=10.0)

    # -- Tool implementations -------------------------------------------------

    def _tool_search(self, args: dict) -> str:
        query = args.get("query", "")
        if not query:
            return tool_error("query is required")

        limit = min(int(args.get("limit", 10)), 20)
        min_score = float(args.get("min_score", 0.3))

        recall_url = _api_url(self._base_url, "recall")
        result = _api_post(
            recall_url,
            {"query": query.strip()[:5000], "min_score": min_score, "limit": limit},
            timeout=_QUERY_TIMEOUT,
        )

        if "error" in result:
            return tool_error(result["error"])

        # Format results for the agent
        unified = result.get("unified", [])
        if not unified:
            return json.dumps({"result": "No relevant memories found."})

        items = []
        for hit in unified[:limit]:
            content = hit.get("content", "")
            if not isinstance(content, str) or not content.strip():
                continue
            items.append({
                "content": content[:800],
                "score": round(hit.get("combined_score", 0), 3),
                "layer": hit.get("layer", "unknown"),
                "category": hit.get("category", ""),
            })

        return json.dumps({"results": items, "count": len(items)})

    def _tool_remember(self, args: dict) -> str:
        content = args.get("content", "")
        if not content:
            return tool_error("content is required")

        category = args.get("category", "general")
        importance = min(float(args.get("importance", 0.7)), 1.0)

        remember_url = _api_url(self._base_url, "remember")
        result = _api_post(
            remember_url,
            {
                "content": content,
                "layer": 2,
                "category": category,
                "importance": importance,
                "metadata": {"source": "hermes-memory-provider"},
            },
            timeout=_API_TIMEOUT,
        )

        if "error" in result:
            return tool_error(result["error"])

        mem_id = result.get("memory_id", "unknown")
        merged = result.get("merged", False)
        status = "merged with existing" if merged else "stored"
        return json.dumps({"result": f"Memory {status}", "memory_id": mem_id, "merged": merged})

    def _tool_forget(self, args: dict) -> str:
        memory_id = args.get("memory_id", "")
        if not memory_id:
            return tool_error("memory_id is required")

        forget_url = _api_url(self._base_url, "forget")
        result = _api_post(
            forget_url,
            {"memory_id": memory_id},
            timeout=_API_TIMEOUT,
        )

        if "error" in result:
            return tool_error(result["error"])

        return json.dumps({"result": f"Memory {memory_id} deleted."})

    def _tool_health(self, args: dict) -> str:
        health_url = _api_url(self._base_url, "health")
        result = _api_get(health_url, timeout=5)

        if "error" in result:
            return tool_error(f"Engram server unreachable: {result['error']}")

        status = result.get("status", "unknown")
        uptime = result.get("uptime_seconds", 0)
        layers = result.get("layers", {})
        total = result.get("total_memories", 0)

        return json.dumps({
            "status": status,
            "uptime_seconds": uptime,
            "total_memories": total,
            "layers": layers,
        })


# -- Plugin entry point -------------------------------------------------------


def register(ctx) -> None:
    """Register Engram as a memory provider plugin."""
    ctx.register_memory_provider(EngramMemoryProvider())
