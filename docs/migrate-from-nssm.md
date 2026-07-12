# Engram NSSM-to-Docker Migration Procedure

Full walkthrough for migrating Engram from a Windows NSSM service to a Docker container with persistent ChromaDB data.

## Prerequisites

- Docker Desktop installed and running
- Existing Engram data at `F:\hermes\.hermes\engram_data\`
- Existing NSSM service registered as "Engram"
- GHCR image `ghcr.io/weistekeng/engram:latest`

## Step-by-Step

### 1. Create Docker Volume

```bash
docker volume create engram_data
```

### 2. Copy Existing ChromaDB Data into Volume

Use a temporary alpine container. MSYS path conversion on Windows requires `//` prefix:

```bash
docker run -d --name engram-temp -v engram_data:/data alpine:3.19 sleep 3600
docker cp /f/hermes/.hermes/engram_data/. engram-temp://data/
docker exec engram-temp find //data -type f  # verify
docker rm -f engram-temp
```

### 3. Stop NSSM Service and Kill Orphans

```bash
nssm stop Engram
sc query Engram | grep STATE
# Kill stale processes on port 8092
cmd //c "taskkill /F /PID <PID>"
netstat -ano | grep ":8092.*LISTENING" || echo "PORT CLEAR"
```

### 4. Pull Image and Start Container

**IMPORTANT:** Use `-p 0.0.0.0:8092:8092` (NOT `-p 100.104.70.8:8092:8092`). The memory provider plugin connects via `127.0.0.1` which only works with `0.0.0.0` binding.

```bash
docker pull ghcr.io/weistekeng/engram:latest
docker tag ghcr.io/weistekeng/engram:latest engram:latest
docker run -d --name engram \
  --restart unless-stopped \
  -p 0.0.0.0:8092:8092 \
  -p 0.0.0.0:8100:8100 \
  -v engram_data:/data/engram \
  engram:latest
```

### 5. Verify

```bash
sleep 20
curl -s http://127.0.0.1:8092/health     # memory provider plugin path
curl -s http://100.104.70.8:8092/health   # Tailscale path
curl -s http://100.104.70.8:8092/dashboard | head -c 200
```

Expected: React SPA with `<!doctype html>` (lowercase) and `data-font="large"`.

## Troubleshooting

### Container restarts in loop (exit code 0, empty logs)
**Fix:** The Dockerfile entrypoint now correctly uses `server_daemon.py`. If you have an old image, override: `--entrypoint python -m engram.server_daemon`

### Dashboard shows only 6 tabs (not 15)
**Fix:** React SPA not included in image. Rebuild with latest Dockerfile (has Node builder stage) or use image built by CI pipeline #68+.

### MCP not working (No module named 'mcp')
**Fix:** Rebuild with latest CI image which includes `"mcp>=1.0.0"` dependency.

### Data shows 0 memories
Check `ENGRAM_DATA_DIR` inside container — must be `/data/engram` (set via Dockerfile ENV).
