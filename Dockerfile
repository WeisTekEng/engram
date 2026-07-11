# ── Engram Docker Image ─────────────────────────────────────────────────
# Multi-layered memory server for Hermes AI agents.
# Exposes REST API (8092) and MCP (8100).
#
# Build:    docker build -t engram:latest .
# Run:      docker run -d --name engram -p 8092:8092 -p 8100:8100 -v engram_data:/data/engram engram:latest

FROM python:3.11-slim-bookworm AS builder

WORKDIR /build

# Install build deps for sentence-transformers / torch
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first (layer caching)
COPY pyproject.toml .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir "setuptools>=68.0" && \
    pip install --no-cache-dir \
        chromadb>=0.4.0 \
        sentence-transformers>=2.2.0 \
        numpy>=1.24.0

# ── Runtime image ──────────────────────────────────────────────────────

FROM python:3.11-slim-bookworm AS runtime

WORKDIR /app

# Copy only the installed packages from builder
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy Engram source
COPY engram/ engram/

# Default data directory (override via -v mount)
ENV ENGRAM_DATA_DIR=/data/engram
ENV ENGRAM_HOST=0.0.0.0

EXPOSE 8092 8100

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8092/health').read()" || exit 1

ENTRYPOINT ["python", "-m", "engram.server", "--port", "8092", "--host", "0.0.0.0"]
