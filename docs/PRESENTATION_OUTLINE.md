# Presentation Content Outline

> **Note:** the hackathon brief links a required slide template ("Use this
> template") that wasn't shared in this session — I don't have the file or
> a way to open the link myself. This is slide-by-slide *content* to drop
> into that template once you have it, not a substitute for it. If you paste
> the template file or its contents in, I can fill it directly instead.

## Slide 1 — Title
Eco-Loop Building Agents: Autonomous HVAC Control with EnergyPlus + Open-Source LLM + MCP
Honeywell Eco-Loop Building Agents Hackathon

## Slide 2 — Problem
- Buildings ≈ 40% of global energy use; traditional BMS are rigid, rule-based.
- Goal: a building that reasons about its own energy/comfort/carbon
  tradeoffs in real time, not on a fixed schedule.

## Slide 3 — Architecture (use the Mermaid diagram from `docs/ARCHITECTURE.md` §1)
- 4 services: `api` (EnergyPlus + FastAPI), `mcp-server`, `dashboard`, `ollama`.
- Closed loop: EnergyPlus → RunRegistry → BuildingAgent (via MCP) → Ollama →
  safety-clamped decision → RunRegistry → EnergyPlus actuator, same active run.

## Slide 4 — Forward injection (the "real closed loop" claim)
- `pyenergyplus` runtime callbacks (`callback_after_predictor_before_hvac_managers`),
  not a batch run/stop/edit-IDF/rerun cycle.
- Setpoints written via `set_actuator_value` mid-run; readback via
  `get_actuator_value` confirms they took effect within the same run.

## Slide 5 — Agentic reasoning via MCP
- 8 MCP tools: telemetry (current/historical), building state, weather
  forecast, setpoint control, simulation lifecycle.
- LLM's only view of the building *is* these tool calls — same tools a
  human/dashboard operator uses via the identical REST API underneath.
- Structured output (JSON-schema-constrained via Ollama's `format=`), not
  prompt-parsed text.

## Slide 6 — Safety design
- LLM output is advisory, never authoritative: hard comfort-band clamp →
  oscillation suppression → graceful fallback on failure, all three fired
  on real (not synthetic) data during testing, including a genuinely
  hallucinated 4.0°C setpoint proposal caught and clamped to 19.5°C.

## Slide 7 — Live results (baseline vs AI)
- Screenshot: dashboard comparison tab (energy intensity kWh/h, comfort
  violation %, estimated carbon).
- State the actual measured numbers from your demo run here — pull them
  from `GET /runs/{id}/summary` right before presenting, since they'll
  differ from any numbers baked into this outline.

## Slide 8 — Engineering rigor
- Real Docker Desktop / dependency bugs found and fixed via live testing,
  not just code review (see `docs/ARCHITECTURE.md` §6-7): SQLite commit-per-row
  perf bug (minutes → 59s for a full annual run), WAL-mode SQLite failing
  with `disk I/O error` on a Windows Docker Desktop bind mount (fixed by
  moving the DB to a named volume), an MCP result-parsing bug that silently
  truncated multi-record telemetry to the LLM, a broken `pip install .`
  metadata issue in the Docker images.

## Slide 9 — What's next
- Real grid carbon-intensity feed (currently a static ~0.4 kgCO2/kWh
  assumption, documented as such).
- Multi-zone buildings; richer ECM vocabulary beyond heating/cooling
  setpoints (e.g. scheduling, economizer control).

## Slide 10 — Thank you / links
- GitHub repo, demo video, dashboard screenshot.
