# System Architecture

This is the architecture document for the Eco-Loop Building Agent, covering
the required topics: tool-calling architecture, prompt engineering strategy,
prompt latency management, and handling of long simulation logs.

## 1. Overview

Five services, three of which are custom:

```mermaid
flowchart LR
    EP["EnergyPlus<br/>(pyenergyplus, in-process)"] <--> API["FastAPI backend<br/>(api container)"]
    API <--> MCP["MCP server<br/>(thin HTTP adapter)"]
    API --> DASH["Streamlit dashboard"]
    AGENT["BuildingAgent"] --> MCP
    AGENT --> OLLAMA["Ollama (llama3.2)"]
    AGENT -.->|"lives inside"| API
```

- **`api`** (needs EnergyPlus): runs `EnergyPlusRunner`, the `RunRegistry`
  mailbox, `TelemetryStore`, and — since it needs to *drive* runs — the
  `BuildingAgent` itself.
- **`mcp-server`** (no EnergyPlus dependency): exposes MCP tools that are
  thin HTTP wrappers around the `api` service's REST endpoints. One
  implementation of "how to talk to a running simulation" — a human hitting
  the REST API and an LLM calling MCP tools go through identical code.
- **`dashboard`**: a pure REST client of `api`. No direct DB/EnergyPlus
  access, so it renders exactly what the API (and therefore the LLM) sees.

Why the LLM agent lives inside the `api` container rather than as its own
service: `/runs/start-ai-controlled` needs to *call* `BuildingAgent.decide()`
synchronously from the EnergyPlus timestep callback thread (see §3). Splitting
it into a separate network service would add a round trip for no benefit —
the agent already talks to everything else (MCP, Ollama) over the network.

## 2. Tool-calling architecture

The MCP server (Module 4) exposes 8 tools, each a direct wrapper over a
`api` REST endpoint:

| Tool | Backing endpoint | Purpose |
|---|---|---|
| `get_current_telemetry` | `GET /telemetry/{run}/latest` | Most recent sensor/meter reading |
| `get_historical_telemetry` | `GET /telemetry/{run}/history` | Recent trend for context |
| `get_building_state` | `GET /runs/{run}/state` | Live zone temp/PMV/setpoints + comfort bounds |
| `get_weather_forecast` | `GET /runs/{run}/weather` | 12-hour outdoor temp lookahead |
| `set_hvac_setpoints` | `POST /runs/{run}/setpoints` | Command new setpoints |
| `start_simulation` / `stop_simulation` / `get_simulation_status` | `POST/GET /runs/...` | Simulation lifecycle |

**Design choice: adapter over direct integration.** An alternative would be
giving the MCP server (or the LLM) direct access to the `RunRegistry`/
`TelemetryStore` objects. We rejected that: it would mean two independent
code paths that both need to stay correct (direct object access *and* the
REST API), and — more importantly — it would break the property that
*anything the LLM can see or do, a human/dashboard operator can also see or
do through the same API*. That property is what makes the system auditable.

**Weather lookahead is a genuine capability, not decoration.** It's backed
by `pyenergyplus.exchange.today_weather_outdoor_dry_bulb_at_time` /
`tomorrow_weather_outdoor_dry_bulb_at_time`, called from inside the
EnergyPlus runtime callback (the only place these calls are valid — the
simulation state object isn't safely readable from another thread outside a
callback) and cached into `RunRegistry` each timestep. This is what lets the
LLM's prompt include phrases like "anticipating a cold front" backed by real
forecast data pulled from the actual weather file driving the simulation,
not a hallucination.

**MCP result parsing.** FastMCP represents a tool's return value two ways:
`content` (one text block *per list item* — so `content[0]` alone is wrong
for any multi-item list, and is *empty* for an empty list) and
`structuredContent` (the real, complete value, wrapped as `{"result": ...}`
when the underlying value isn't itself a JSON object). Our client
(`agent/mcp_client.py`) prefers `structuredContent` and only falls back to
`content[0]` for single-object tool results. This was found and fixed via
real testing, not by reading the spec first — see §6.

## 3. The closed loop and where blocking is acceptable

`llm_controller_policy` (`orchestration/controller.py`) runs **synchronously
inside the EnergyPlus timestep callback thread**:

```
every timestep:
    registry.record_reading(run_id, reading)       # fresh state before reasoning
    if sim_time_hours >= next_reasoning_hour:
        decision = asyncio.run(agent.decide(run_id))  # blocks this thread
        registry.set_pending_action(run_id, decision.to_control_action())
        telemetry.record_decision(...)
    return registry.get_pending_action(run_id)      # applied every timestep
```

This blocks the simulation for the ~10-25s an LLM call takes, once per
reasoning interval. That is a deliberate tradeoff, not an oversight: an
out-of-band async scheduler would need to solve "what setpoint applies while
a reasoning call is in flight" and "what if two reasoning calls race" -
real problems for marginal benefit at hackathon scale, where a demo run
covers days, not a full year, at a coarse cadence. It also keeps observation
and action strictly ordered: there is never a question of what the building
looked like when a given decision was made, because the decision is made
*inside* that exact timestep, before the timestep advances.

The reasoning cadence is the primary lever for the latency/fidelity tradeoff
- see §4.

## 4. Prompt engineering strategy

`agent/prompts.py` builds two messages:

- **System prompt**: fixed role + a strict priority order — (1) comfort
  (PMV within bounds) is a hard requirement, not a preference; (2) minimize
  energy as a direct proxy for carbon, since no live grid-carbon-intensity
  feed exists; (3) anticipate the weather forecast rather than only react.
  Stating the priority order explicitly matters for a 3B model: without it,
  early testing showed the model would sometimes trade comfort for energy
  savings when asked to "balance" both without a stated tiebreak.
- **User message**: a single JSON object — `building_state`,
  `weather_forecast_next_hours_c`, `recent_telemetry` (last 6 readings),
  `comfort_bounds`. Kept flat and small deliberately (see §5).

**Structured output, not prompt-parsed JSON.** The LLM call passes Ollama's
`format=` parameter with a JSON Schema derived from `ControlDecision`
(minus our own `is_fallback` bookkeeping field, stripped from the schema
before use so the model isn't asked to produce it). This constrains
generation at the token level rather than hoping the model emits valid JSON
inside a code fence - materially more reliable with a 3B model than
regex/markdown extraction.

**The LLM's output is advisory, not authoritative.** Every decision passes
through `agent/safety.py` before it can reach an actuator: hard-clamped into
the configured comfort band with a minimum deadband, then checked for
oscillation against the previously-commanded setpoint. This was validated
against a real hallucinated output during testing (§6), not just designed
defensively on paper.

## 5. Prompt latency management

Three distinct mechanisms, addressing three distinct causes of latency:

1. **Reasoning cadence, not per-timestep reasoning.** An LLM call is far
   too slow to run at every simulation timestep (a full year is ~50k
   timesteps). `ECO_LOOP_LLM__REASONING_INTERVAL_MINUTES` decouples
   reasoning cadence from simulation timestep entirely - the controller
   holds the last decision between reasoning cycles at zero marginal cost.
2. **Small, bounded prompt context.** The user message is capped (6 recent
   readings, 12-hour forecast, one state snapshot) rather than dumping full
   simulation history - keeps per-call latency low and roughly constant
   regardless of how long the simulation has been running, rather than
   growing with run length.
3. **Generous, explicit timeouts + two-layer failure isolation.**
   `ECO_LOOP_LLM__REQUEST_TIMEOUT_SECONDS` (60s) was raised from an initial
   30s after real testing showed CPU contention between the concurrently-
   running EnergyPlus simulation and Ollama inference on the same host could
   push a call past 30s. Two independent `try/except` layers exist:
   `agent.py` catches LLM-call failures specifically (falls back to holding
   the last known building setpoints); `controller.py` catches failures in
   the *entire* reasoning pipeline including the MCP round-trip (falls back
   to holding the last commanded registry setpoint). Neither failure mode
   ever blocks or crashes the simulation - confirmed via real induced
   failures, not just code review (§6).

## 6. Handling long simulation logs / long-running data

Two different "long log" problems, two different solutions:

**Per-timestep telemetry (tens of thousands of rows/year).** Writing to
SQLite with `commit()` after every insert made a full annual run take
several minutes instead of seconds - confirmed by timing a real run before
and after. Fixed with WAL journal mode plus batched commits (every 50
records, flushed on run completion/shutdown): a full annual run (54,832
timesteps) through the complete API+telemetry stack now finishes in 59
seconds. In-memory access (`TelemetryStore.get_recent`) is a bounded
`deque` per run, independent of total run length, for O(1) "latest N"
reads regardless of how long the simulation has been running.

One further wrinkle found via testing, not designed for up front: WAL-mode
SQLite on a Docker Desktop-for-Windows host bind mount intermittently threw
`sqlite3.OperationalError: disk I/O error` once enough writes had
accumulated to trigger a WAL checkpoint - the bind mount is bridged through
a 9p filesystem (`mount` inside the container shows `type=9p`) that doesn't
fully support the `mmap`/file-locking semantics WAL relies on. The fix:
`docker-compose.yml` puts the telemetry database on its own named Docker
volume (`telemetry_data:/data`) instead of the host-bound `./runs`
directory - EnergyPlus's own plain sequential output files are unaffected
by this and stay on the host bind mount for easy inspection. General
lesson: don't put a database file on a Windows/Mac Docker Desktop bind
mount, named volumes exist for exactly this.

**EnergyPlus's own stdout/err output.** Not parsed or stored at all by
design - `run_energyplus()`'s own extensive per-timestep console output
(shading calculations, environment transitions, warnings) is left to
Docker's log driver, which already has standard rotation/retention policy,
rather than duplicating that into our own log pipeline. Our application logs
(`eco_loop.*` loggers) are a separate, deliberately terse stream: state
transitions, reasoning-cycle outcomes, and failures - not per-timestep noise.

## 7. Things found by testing, not designed on paper

Documented here because they materially shaped the design and are the
concrete evidence behind the safety/robustness claims in the README:

- **The very first reasoning cycle of a fresh run legitimately has zero
  telemetry history.** `get_historical_telemetry` returning `[]` isn't an
  error case to special-case - it's the normal first-timestep condition.
  The MCP result-parsing bug in §2 was *specifically* exposed by this case
  and is now handled correctly and cheaply (an empty list is a completely
  valid, common observation).
- **A real hallucinated LLM output was caught and clamped.** During a live
  Docker test, the model proposed a heating setpoint of `4.0°C` while
  reasoning from an already out-of-bounds PMV reading; `enforce_safety_bounds`
  clamped it to `19.5°C` before it ever reached an actuator, and the
  clamped decision (not the raw one) is what's in the persisted decision
  log.
- **Oscillation suppression fired on real, not synthetic, data** - two
  consecutive reasoning cycles proposing near-identical setpoints were
  correctly held rather than re-applied.
- **A stray local process silently intercepted requests on a port a Docker
  container also published**, producing confusing results that looked like
  the containerized code was broken when it was a leftover host process.
  Resolved by checking `Get-NetTCPConnection`/process ownership rather than
  assuming the container was misbehaving.
