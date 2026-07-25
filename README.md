# Eco-Loop Building Agents

An autonomous, closed-loop building energy management agent built for the
**Honeywell Eco-Loop Building Agents Hackathon**.

EnergyPlus (physics simulation) + an open-source LLM (Llama 3.2 via Ollama) +
an MCP tool interface, wired into a continuous feedback loop: the agent reads
live building telemetry through MCP, reasons about energy/comfort/carbon
tradeoffs, and writes HVAC setpoints back into the *same active* EnergyPlus
run — a true in-process closed loop, not a batch run/stop/edit/rerun cycle.

## Quickstart (Docker Compose)

```bash
git clone https://github.com/yashwanth-kotha3/eco-loop-agents.git
cd eco-loop-agents
docker compose up -d --build
```

This starts four services: `api` (FastAPI + EnergyPlus), `mcp-server` (MCP
tool adapter), `dashboard` (Streamlit), `ollama` (LLM runtime).

- Dashboard: http://localhost:8501
- API docs: http://localhost:8000/docs
- MCP endpoint: http://localhost:8765/mcp

**First run only** — pull the model into the `ollama` container:

```bash
docker compose exec ollama ollama pull llama3.2:latest
```

> The `ollama/ollama` image itself is large (bundles CUDA libraries even for
> CPU-only use) and can take a while to pull depending on your connection.
> If you already have Ollama running elsewhere (locally, another host), skip
> the bundled service entirely and point at it instead:
> `ECO_LOOP_LLM__BASE_URL=http://host.docker.internal:11434 docker compose up -d --no-deps api mcp-server dashboard`
> (use your host's actual reachable address in place of `host.docker.internal`
> on non-Docker-Desktop platforms). If you have Ollama installed *natively*
> on the same machine, it may already be bound to port 11434 ahead of
> Docker's own port-forward, making `curl localhost:11434` misleadingly look
> like the container has the model when it doesn't — see
> [`docs/SETUP.md`](docs/SETUP.md#troubleshooting) if `docker compose exec
> ollama ollama list` shows it empty.

Then, from the dashboard sidebar, click **▶ Baseline** and **🤖 AI-controlled**
to start both kinds of run and watch them compared live.

## Architecture

```mermaid
flowchart TB
    subgraph EP["EnergyPlus (in the api container)"]
        RUN[EnergyPlusRunner<br/>pyenergyplus runtime callbacks]
    end

    RUN <-->|"live sensor/meter reads,<br/>actuator writes, every timestep"| REG[RunRegistry<br/>in-memory mailbox]
    RUN -->|"telemetry each timestep"| TS[(TelemetryStore<br/>SQLite)]

    REG --> API[FastAPI backend]
    TS --> API
    API -->|REST| MCP[MCP server<br/>thin HTTP adapter]
    API -->|REST| DASH[Streamlit dashboard]

    AGENT[BuildingAgent] -->|"observe: get_building_state,<br/>get_weather_forecast,<br/>get_historical_telemetry"| MCP
    AGENT -->|"reason"| LLM[Ollama<br/>llama3.2]
    AGENT -->|"decide: ControlDecision"| CTRL[llm_controller_policy]
    CTRL -->|"safety-clamped setpoint"| REG

    DASH -->|REST| API
```

The LLM does **not** reason every simulation timestep (too slow/costly for
~50k timesteps/year). `llm_controller_policy` buffers telemetry and invokes
the agent on a coarser, configurable cadence
(`ECO_LOOP_LLM__REASONING_INTERVAL_MINUTES`), holding the last commanded
setpoint on intermediate timesteps. See
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full design writeup —
tool-calling architecture, prompt engineering, latency handling, and how
long simulation logs are managed.

## What's built

| # | Module | What it does |
|---|--------|---------------|
| 0 | [Project scaffolding](src/eco_loop/config.py) | Central `pydantic-settings` config, structured logging |
| 1 | [EnergyPlus integration](src/eco_loop/energyplus/) | `EnergyPlusRunner`: live sensor/actuator I/O via `pyenergyplus`, in-process forward injection |
| 2 | [Telemetry bus](src/eco_loop/telemetry/) | In-memory + SQLite (WAL, batched-commit) timestep history, decision log, run metrics |
| 3 | [FastAPI backend](src/eco_loop/api/) | REST surface for runs, telemetry, live building state, weather, setpoints |
| 4 | [MCP server & tools](src/eco_loop/mcp_server/) | 8 tools (telemetry, state, weather, setpoints, simulation control) over MCP |
| 5 | [LLM agent](src/eco_loop/agent/) | `BuildingAgent`: MCP-based observation, Ollama structured-output reasoning, safety clamping |
| 6 | [Closed-loop controller](src/eco_loop/orchestration/controller.py) | Reasoning-cadence scheduler, oscillation suppression, graceful LLM-failure degradation |
| 7 | [Dashboard](src/eco_loop/dashboard/app.py) | Live telemetry/comfort/energy charts, decision timeline, baseline-vs-AI comparison |
| 8 | [Docker Compose](docker-compose.yml) | 4-service deployment (`api`, `mcp-server`, `dashboard`, `ollama`) |
| 9 | Docs | This file, [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/SETUP.md`](docs/SETUP.md), [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) |

## Building model

[`models/baseline.idf`](models/baseline.idf) + [`models/weather.epw`](models/weather.epw)
are the only IDF/weather files in the repo — there are no separately-saved
"modified IDF" versions. That's deliberate: this system controls the
building via live actuator writes into the *running* simulation (§2/§3 of
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)), not by editing the IDF and
re-running it, so there's no intermediate modified-IDF artifact to produce -
every run (baseline or AI-controlled) uses the same source IDF, and what
differs is only the live control policy applied during that run. The
per-run outputs EnergyPlus does generate (`.err`, `.eso`, etc.) land in
`runs/<run>/`, gitignored.

## Local development (without Docker)

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows; source .venv/bin/activate on Linux/Mac
pip install -e ".[dev]"

cp .env.example .env            # adjust paths for your machine

pytest -q --cov=eco_loop --cov-report=term-missing   # Module 0 coverage
mypy src
ruff check src tests
```

Running the full stack locally (outside Docker) additionally requires a real
EnergyPlus install (`ECO_LOOP_ENERGYPLUS__INSTALL_DIR` pointing at it) since
`pyenergyplus` isn't pip-installable — see [`docs/SETUP.md`](docs/SETUP.md).

## Configuration

All configuration lives in [`src/eco_loop/config.py`](src/eco_loop/config.py)
via `pydantic-settings`. Every value is overridable through an `ECO_LOOP_*`
environment variable (nested groups use a `__` delimiter, e.g.
`ECO_LOOP_LLM__MODEL`) or a `.env` file — see [`.env.example`](.env.example)
for the full list. Code should always go through
`eco_loop.config.get_settings()` rather than reading `os.environ` directly.

## Safety design

The LLM's output is **advisory, never authoritative**. Every proposed
setpoint passes through [`agent/safety.py`](src/eco_loop/agent/safety.py)
before it can reach an actuator:

1. **Hard clamp** to the configured comfort band (`ECO_LOOP_COMFORT__*`) plus
   a minimum heating/cooling deadband.
2. **Oscillation suppression** — a proposal that barely differs from the
   currently-commanded setpoint is held rather than applied, to avoid
   short-cycling the HVAC equipment.
3. **Graceful degradation** — if the LLM call or the MCP round-trip fails,
   the controller holds the last known-good setpoint and the simulation
   keeps running; failures are logged to the decision timeline
   (`is_fallback: true`), never silently swallowed.

All three have been exercised against a real, hallucinated/failing LLM
response during testing (documented in `docs/ARCHITECTURE.md`), not just
unit-tested in isolation.

## Repository layout

```
src/eco_loop/
  config.py, logging_config.py     # Module 0
  energyplus/                      # Module 1: runner, points, weather lookahead
  telemetry/                       # Module 2: store, metrics, decision log
  api/                             # Module 3: FastAPI app + routes
  mcp_server/                      # Module 4: MCP tool definitions
  agent/                           # Module 5: LLM agent, prompts, safety
  orchestration/                   # Module 6: registry (mailbox) + controller
  dashboard/                       # Module 7: Streamlit app
docker/                            # Per-service Dockerfiles (Module 8)
docker-compose.yml
models/                            # baseline.idf, weather.epw
docs/                              # ARCHITECTURE.md, SETUP.md, DEMO_SCRIPT.md
```
