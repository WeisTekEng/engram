#!/usr/bin/env python3
"""Launch the Engram memory server (HTTP API) + MCP server (Model Context Protocol).

The MCP server runs on port 8100 and exposes Engram's semantic memory as
native MCP tools for any Hermes profile that configures it as an MCP server.

Usage:
    python -m engram.server_daemon
    # or directly:
    python engram/server_daemon.py
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import time

# Add parent to path so 'import engram' works
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engram.server import EngramServer

logger = logging.getLogger("engram.daemon")


def main() -> None:
    persist_dir = os.environ.get(
        "ENGRAM_DATA_DIR",
        os.path.expanduser("~/.hermes/engram_data"),
    )
    host = os.environ.get("ENGRAM_HOST", "127.0.0.1")
    port = int(os.environ.get("ENGRAM_PORT", "8092"))

    # Start MCP server (port 8100) in a background daemon thread
    _start_mcp_server()

    print(f"[Engram] Starting server on {host}:{port}")
    print(f"[Engram] Data: {persist_dir}")

    server = EngramServer(
        persist_dir=persist_dir,
        host=host,
        port=port,
        auto_bootstrap=True,
    )

    # Handle graceful shutdown
    def shutdown(signum: int, frame: object) -> None:
        print("\n[Engram] Shutting down...")
        _stop_mcp_server()
        server.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    print(f"[Engram] Dashboard: http://{host}:{port}/dashboard")
    print(f"[Engram] API: http://{host}:{port}/health")
    print(f"[Engram] Ready.")

    server.start()


def _start_mcp_server() -> None:
    """Start the Engram MCP server on port 8100 in a background thread."""
    mcp_host = os.environ.get("ENGRAM_MCP_HOST", "0.0.0.0")
    mcp_port = int(os.environ.get("ENGRAM_MCP_PORT", "8100"))

    try:
        from engram.mcp_server import start as start_mcp

        start_mcp(host=mcp_host, port=mcp_port)
    except Exception as exc:
        print(f"[Engram] WARNING: Failed to start MCP server: {exc}")
        print("[Engram] The main HTTP API will still work on :8092.")


def _stop_mcp_server() -> None:
    """Best-effort stop of the MCP server thread."""
    try:
        from engram.mcp_server import stop as stop_mcp

        stop_mcp()
    except Exception:
        pass


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s %(message)s",
    )
    # Quiet down noisy loggers
    logging.getLogger("mcp").setLevel(logging.WARNING)
    logging.getLogger("uvicorn").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    main()
