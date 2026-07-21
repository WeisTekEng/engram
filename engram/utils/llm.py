"""Minimal OpenAI-compatible chat client for local LLMs (LM Studio, etc.).

Used by the consolidation daemon to distill clusters of episodic
memories into single reflections. Deliberately zero-dependency (urllib)
and disabled unless ENGRAM_LLM_URL is set — Engram must work fine
without any LLM available.

Env:
  ENGRAM_LLM_URL    e.g. http://127.0.0.1:1234/v1  (unset = disabled)
  ENGRAM_LLM_MODEL  model name to request (default: "local-model")
  ENGRAM_LLM_TIMEOUT seconds (default: 60)
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Optional

logger = logging.getLogger(__name__)


def llm_configured() -> bool:
    return bool(os.environ.get("ENGRAM_LLM_URL", "").strip())


def chat(prompt: str, system: str = "", max_tokens: int = 500,
         temperature: float = 0.2) -> Optional[str]:
    """Single-turn completion. Returns None on any failure — callers
    must treat LLM output as optional."""
    base = os.environ.get("ENGRAM_LLM_URL", "").strip().rstrip("/")
    if not base:
        return None
    model = os.environ.get("ENGRAM_LLM_MODEL", "local-model")
    timeout = float(os.environ.get("ENGRAM_LLM_TIMEOUT", "60"))

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    body = json.dumps({
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }).encode()

    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
        content = data["choices"][0]["message"]["content"]
        return content.strip() if isinstance(content, str) else None
    except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError,
            TimeoutError, OSError) as e:
        logger.warning("LLM call failed: %s", e)
        return None
