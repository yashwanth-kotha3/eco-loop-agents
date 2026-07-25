# PoC Demonstration Video Script (≤ 3 minutes)

Goal: show data transferring live from EnergyPlus to the LLM, and the
LLM's control actions updating the model automatically — the hackathon's
explicit ask — not a slide deck narration.

## Before recording

1. `docker compose up -d --build` and confirm all 4 services healthy
   (`docker compose ps`); pull the Ollama model if not already done.
2. Have a terminal and http://localhost:8501 both visible/ready to switch to.
3. Optional but effective: pre-warm Ollama with one throwaway chat call so
   the first on-camera LLM call isn't slowed by model load time.

## Shot list

**0:00–0:15 — One-line framing (talking head or voiceover over the
dashboard's empty state)**
"This is Eco-Loop: EnergyPlus running a real building simulation, with an
open-source LLM reading its live telemetry through MCP and writing HVAC
setpoints back into the same running simulation — a closed loop, not a
batch pipeline."

**0:15–0:35 — Start both runs**
Click **▶ Baseline** and **🤖 AI-controlled** in the dashboard sidebar.
Narrate: "Baseline holds the building's default schedule. The AI-controlled
run is driven entirely by the agent — same simulation, same building, only
the control policy differs."

**0:35–1:15 — Live Monitor tab, AI-controlled run selected**
Let it auto-refresh for ~30s of real time (several simulated hours pass).
Point at, in order:
- The KPI row updating (sim time climbing, zone temp, PMV, setpoints).
- The zone-temp/setpoint chart drawing live, with the outdoor forecast
  trace extending ahead of the current sim time.
- The PMV chart's green comfort band — call out the line staying inside it.

**1:15–1:45 — LLM decision timeline (the "brain" moment)**
Scroll to the decision table. Point at a real rationale string
("anticipating a moderate temperature drop..."). This is the actual MCP
observation → LLM reasoning → structured decision path, not scripted logic.
If a fallback row is visible (yellow-highlighted, `is_fallback: true`),
call it out deliberately: "and here the LLM call failed — the controller
held the last safe setpoint and kept the simulation running without
interruption."

**1:45–2:25 — MCP tool call, shown directly (technical credibility)**
Cut to a terminal, run the smoke-test script (or a short live call):
```bash
python scripts/mcp_smoke_test.py
```
Let `get_building_state` / `set_hvac_setpoints` calls scroll by. Narrate:
"These are real MCP tool calls — the same ones the LLM uses — reading live
simulation state and writing a setpoint straight into the running EnergyPlus
instance."

**2:25–2:50 — Baseline vs AI comparison**
Switch to the comparison tab. Point at the energy-savings percentage and the
grouped bar chart (electricity/heating/cooling/carbon estimate). Narrate:
"Comparing per-simulated-hour energy intensity, since the two runs may cover
different durations — this stays a fair comparison regardless of how long
each has been running."

**2:50–3:00 — Close**
"EnergyPlus, an open-source LLM, and MCP, in a real closed loop — end to
end, running in Docker." Cut to the architecture diagram (`docs/ARCHITECTURE.md`)
or the dashboard for the final frame.

## If something goes wrong live

- **LLM call is slow/times out on camera**: this is expected occasionally
  (CPU contention with the simulation) and is *itself* good material — it's
  exactly what the fallback/graceful-degradation mechanism (Module 6) exists
  for. Narrate it rather than cutting around it.
- **Comparison numbers look lopsided**: likely the two runs cover very
  different simulated durations (a fresh AI run vs. a longer-running
  baseline). Let both runs reach a comparable `sim_time_hours` before
  recording that segment, or explain the duration-mismatch caveat the
  dashboard itself displays.
