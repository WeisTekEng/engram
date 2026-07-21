# Engram — Dockerized Semantic Memory Server
# Build: docker build -t ghcr.io/weistekeng/engram:latest .
# Run:   docker run -d --name engram -p 8092:8092 -p 8100:8100 \
#          -v engram_data:/data/engram ghcr.io/weistekeng/engram:latest

FROM python:3.11-slim

WORKDIR /app

# Install build deps and runtime deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    python3-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy package metadata
COPY pyproject.toml README.md ./

# Install ONLY the dependencies needed for the real embedder
RUN pip install --no-cache-dir chromadb sentence-transformers 2>&1 | tail -5

# Copy the engram package
COPY engram/ ./engram/

# Install the engram package in-place (no re-download of deps)
RUN pip install --no-cache-dir -e . 2>&1 | tail -5

# Copy dashboard build
COPY dashboard/dist/ ./dashboard/dist/
COPY mcp_engram_server.py ./

# Create data directory for persistent ChromaDB storage
RUN mkdir -p /data/engram

# Environment variables
ENV ENGRAM_DATA_DIR=/data/engram
ENV ENGRAM_HOST=0.0.0.0
ENV ENGRAM_PORT=8092
ENV MCP_PORT=8100
ENV PYTHONUNBUFFERED=1

EXPOSE 8092 8100

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD python3 -c "import urllib.request, json; r = urllib.request.urlopen('http://localhost:8092/health'); assert json.loads(r.read())['status'] == 'ok'" || exit 1

CMD ["python3", "-m", "engram.server_daemon"]
