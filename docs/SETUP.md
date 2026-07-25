# Setup Guide

## Prerequisites

- Docker Desktop (or Docker Engine + Compose plugin) — for the recommended
  path.
- ~6GB free disk for images (EnergyPlus base image, Ollama, build layers).
- No local EnergyPlus or Ollama install needed if using Docker Compose - both
  are containerized.

## Recommended: Docker Compose

```bash
docker compose up -d --build
```

Builds and starts:

| Service | Port | Needs EnergyPlus? |
|---|---|---|
| `api` | 8000 | yes |
| `mcp-server` | 8765 | no |
| `dashboard` | 8501 | no |
| `ollama` | 11434 | no (separate LLM runtime) |

Pull the model once the `ollama` service is up:

```bash
docker compose exec ollama ollama pull llama3.2:latest
```

Then open http://localhost:8501 and use the sidebar's **▶ Baseline** /
**🤖 AI-controlled** buttons to start runs.

### If the `ollama` image pull is slow

`ollama/ollama` bundles CUDA libraries even for CPU-only use and can be
several GB. If you already have Ollama running elsewhere with a model
pulled, skip the bundled service:

```bash
ECO_LOOP_LLM__BASE_URL=http://host.docker.internal:11434 \
  docker compose up -d --no-deps api mcp-server dashboard
```

(`host.docker.internal` resolves to the host on Docker Desktop for
Windows/Mac; on Linux, use the host's actual IP or run Ollama in the same
Docker network.)

### Verifying it's working

```bash
curl http://localhost:8000/health
curl -X POST http://localhost:8000/runs/start-ai-controlled
# {"run_id": "run-xxxxxxxx", "status": "started", "mode": "ai_controlled"}
curl http://localhost:8000/runs/run-xxxxxxxx/decisions
```

You should see decision log entries appear within a couple of minutes
(depends on `ECO_LOOP_LLM__REASONING_INTERVAL_MINUTES`, default 60
simulated minutes — the *first* reasoning cycle fires almost immediately,
since it triggers at `sim_time_hours >= 0`).

## Local development (no Docker)

Needed if you want to run `pytest`/`mypy`/`ruff` against Module 0, or use an
IDE directly against the source.

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows; `source .venv/bin/activate` elsewhere
pip install -e ".[dev]"
cp .env.example .env
```

Running the **API service** locally additionally requires a real EnergyPlus
9.x/24.x install (`pyenergyplus` isn't pip-installable — it ships alongside
the `energyplus` binary). Point `ECO_LOOP_ENERGYPLUS__INSTALL_DIR` at it in
`.env`. The dashboard and MCP server have no such requirement and run with
just `pip install -e ".[dev]"`.

```bash
# Terminal 1 - API (needs EnergyPlus)
python -m uvicorn eco_loop.api.app:app --reload

# Terminal 2 - MCP server
python -m eco_loop.mcp_server

# Terminal 3 - Dashboard
streamlit run src/eco_loop/dashboard/app.py
```

## Environment variables

Every setting is namespaced `ECO_LOOP_<GROUP>__<FIELD>`; see
[`.env.example`](../.env.example) for the complete list with defaults and
[`src/eco_loop/config.py`](../src/eco_loop/config.py) for validation rules
(e.g. comfort bounds must be internally consistent - `pmv_min < pmv_max`,
checked at startup).

The ones most worth knowing about:

| Variable | Default | Notes |
|---|---|---|
| `ECO_LOOP_LLM__MODEL` | `llama3.2:latest` | Any Ollama model with tool/structured-output support |
| `ECO_LOOP_LLM__REASONING_INTERVAL_MINUTES` | `60` | Simulated-time cadence between LLM calls |
| `ECO_LOOP_LLM__REQUEST_TIMEOUT_SECONDS` | `60` | Raised from 30s after observing CPU contention with the concurrent simulation |
| `ECO_LOOP_COMFORT__PMV_MIN` / `_MAX` | `-0.5` / `0.5` | Hard comfort bounds the LLM can never exceed |
| `ECO_LOOP_ENERGYPLUS__IDF_PATH` | `models/baseline.idf` | Building model to simulate |

## Troubleshooting

**Docker Desktop won't start / backend crashes on launch (Windows).**
A known failure mode: a stale AF_UNIX socket file under
`%LOCALAPPDATA%\Docker\run\` can block backend startup with an error like
`listening on unix://...: The file cannot be accessed by the system`.
Windows' own delete APIs can fail on these orphaned socket files; deleting
them from a WSL shell (`wsl -d <distro> -e rm -f /mnt/c/Users/<you>/AppData/Local/Docker/run/<file>`)
works when `Remove-Item`/`del` doesn't, because it goes through the Linux
VFS delete path instead of Win32's.

**`docker compose up` seems to hang.** Check `docker compose ps` and,
separately, whether an *earlier* `docker compose up` invocation is still
running in the background (e.g. still pulling a large image) — a second
concurrent invocation on the same project will block waiting for the first
one's lock, and can look identical to a hang. Kill stale `docker-compose`
processes and retry with a single invocation. If you only want a subset of
services and don't want Compose to also chase a slow dependency pull (e.g.
`ollama`), add `--no-deps`.

**A request seems to hit stale/wrong code after a rebuild.** Check for a
leftover local process (outside Docker) still bound to the same port you're
curling — `Get-NetTCPConnection -LocalPort <port>` on Windows,
`lsof -i :<port>` elsewhere — before assuming the container itself is
broken.

**`RunRegistry` state (live setpoints/status) disappears after restarting
`api`.** Expected: `RunRegistry` is in-memory by design (Module 4). Historical
telemetry (`TelemetryStore`, SQLite, on the `telemetry_data` named volume)
survives restarts; live run status/state does not. Start a fresh run after
restarting `api`.

**`sqlite3.OperationalError: disk I/O error` during a run.** This should not
happen with the current `docker-compose.yml` (the telemetry DB lives on a
named Docker volume, `telemetry_data:/data`, specifically to avoid it) - if
you see it, check that `ECO_LOOP_TELEMETRY__DB_PATH` hasn't been pointed at
a host-bind-mounted path (e.g. `./runs`). WAL-mode SQLite doesn't reliably
work over Docker Desktop's 9p bridge for Windows host bind mounts; it needs
a real volume. See `docs/ARCHITECTURE.md` §6 for the full story.

**`ollama._types.ResponseError: model '...' not found (status code: 404)`
even though `curl http://localhost:11434/api/tags` shows the model.** You
likely have a *native* Ollama install also running on the host, bound to
`127.0.0.1:11434` ahead of Docker's port-forward for the `ollama` service -
your `curl` from the host hits the native one (which has the model) while
containers reaching `ollama:11434` over the Docker network hit the actual
(model-less) container. Check with `Get-NetTCPConnection -LocalPort 11434`
(Windows) to see which process actually owns the port, and either stop the
native Ollama or run `docker compose exec ollama ollama pull <model>` to
pull it into the container's own volume.
