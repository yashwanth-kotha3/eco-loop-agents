"""Eco-Loop Building Agent dashboard.

A pure consumer of the FastAPI backend (Module 3/4/6) - no direct EnergyPlus
or database access, so it can run as its own process/container and shows
exactly what the API (and therefore the LLM, via the same MCP tools) sees.

Run with: streamlit run src/eco_loop/dashboard/app.py
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from eco_loop.config import get_settings

st.set_page_config(page_title="Eco-Loop Building Agent", page_icon="🏢", layout="wide")

_settings = get_settings()
if "api_base_url" not in st.session_state:
    st.session_state["api_base_url"] = _settings.dashboard.api_base_url
API_BASE = st.session_state["api_base_url"]


def api_get(path: str, params: dict[str, Any] | None = None) -> Any:
    resp = httpx.get(f"{API_BASE}{path}", params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


def api_post(path: str, params: dict[str, Any] | None = None) -> Any:
    resp = httpx.post(f"{API_BASE}{path}", params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


def safe_get(path: str, params: dict[str, Any] | None = None, default: Any = None) -> Any:
    try:
        return api_get(path, params)
    except Exception as exc:  # noqa: BLE001 - one failed panel must not crash the whole dashboard
        st.warning(f"Could not reach API at `{path}`: {exc}")
        return default


def run_options() -> list[dict[str, str]]:
    run_ids = safe_get("/telemetry/runs", default=[]) or []
    options = []
    for run_id in run_ids:
        status = safe_get(f"/runs/{run_id}/status", default={}) or {}
        options.append(
            {
                "run_id": run_id,
                "mode": status.get("mode", "?"),
                "status": status.get("status", "?"),
            }
        )
    return options


# --------------------------------------------------------------------------
# Sidebar
# --------------------------------------------------------------------------
with st.sidebar:
    st.title("🏢 Eco-Loop")
    st.caption("Honeywell Eco-Loop Building Agents Hackathon")

    new_api_base = st.text_input("API base URL", value=API_BASE)
    if new_api_base != API_BASE:
        st.session_state["api_base_url"] = new_api_base
        st.rerun()

    st.divider()
    st.subheader("Start a run")
    c1, c2 = st.columns(2)
    if c1.button("▶ Baseline", use_container_width=True, help="Manual/no-op control - IDF defaults hold"):
        try:
            result = api_post("/runs/start")
            st.session_state["selected_run"] = result["run_id"]
            st.success(f"Started {result['run_id']}")
        except Exception as exc:  # noqa: BLE001 - surface any failure in the UI, don't crash the page
            st.error(f"Failed to start run: {exc}")
    if c2.button("🤖 AI-controlled", use_container_width=True, help="LLM agent drives setpoints end to end"):
        try:
            result = api_post("/runs/start-ai-controlled")
            st.session_state["selected_run"] = result["run_id"]
            st.success(f"Started {result['run_id']}")
        except Exception as exc:  # noqa: BLE001 - surface any failure in the UI, don't crash the page
            st.error(f"Failed to start run: {exc}")

    st.divider()
    options = run_options()
    labels = [f"{o['run_id']}  ·  {o['mode']}  ·  {o['status']}" for o in options]
    id_by_label = {label: o["run_id"] for label, o in zip(labels, options)}

    default_idx = 0
    if "selected_run" in st.session_state:
        for i, o in enumerate(options):
            if o["run_id"] == st.session_state["selected_run"]:
                default_idx = i
                break

    selected_label = st.selectbox("Active run", labels, index=default_idx if labels else None)
    selected_run = id_by_label.get(selected_label) if selected_label else None

    if selected_run and st.button("⏹ Stop selected run", use_container_width=True):
        try:
            api_post(f"/runs/{selected_run}/stop")
            st.info("Stop requested")
        except Exception as exc:  # noqa: BLE001 - surface any failure in the UI, don't crash the page
            st.error(f"Failed to stop run: {exc}")

    st.divider()
    auto_refresh = st.checkbox("Live auto-refresh", value=True)
    refresh_seconds = st.slider("Refresh interval (s)", 2, 30, _settings.dashboard.refresh_seconds)


# --------------------------------------------------------------------------
# Tabs
# --------------------------------------------------------------------------
tab_live, tab_compare = st.tabs(["📡 Live Monitor", "⚖️ Baseline vs AI Comparison"])


def render_live(run_id: str) -> None:
    status: dict[str, Any] = safe_get(f"/runs/{run_id}/status", default={}) or {}
    state: dict[str, Any] = safe_get(f"/runs/{run_id}/state", default={}) or {}
    weather: dict[str, Any] = safe_get(f"/runs/{run_id}/weather", default={}) or {}
    history = safe_get(f"/telemetry/{run_id}/history", params={"limit": 200000}, default=[]) or []
    decisions = safe_get(f"/runs/{run_id}/decisions", default=[]) or []

    badge = {"running": "🟢", "finished": "⚪", "failed": "🔴"}.get(status.get("status", ""), "❔")
    st.subheader(f"{badge} {run_id}  ·  mode: `{status.get('mode', '?')}`  ·  status: `{status.get('status', '?')}`")
    if status.get("error"):
        st.error(status["error"])

    kpi = st.columns(5)
    kpi[0].metric("Sim time (h)", f"{state.get('sim_time_hours', 0):.1f}")
    kpi[1].metric("Zone temp (°C)", f"{state.get('zone_air_temp_c', 0):.1f}")
    kpi[2].metric("PMV", f"{state.get('zone_pmv', 0):.2f}")
    kpi[3].metric("Heating SP (°C)", f"{state.get('current_heating_setpoint_c', 0):.1f}")
    kpi[4].metric("Cooling SP (°C)", f"{state.get('current_cooling_setpoint_c', 0):.1f}")

    if not history:
        st.info("No telemetry yet - waiting for the simulation to warm up.")
        return

    df = pd.DataFrame(history)

    st.markdown("**Zone temperature, setpoints & outdoor conditions**")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df.sim_time_hours, y=df.zone_air_temp_c, name="Zone temp", line={"color": "#2563eb"}))
    fig.add_trace(go.Scatter(x=df.sim_time_hours, y=df.outdoor_air_temp_c, name="Outdoor temp", line={"color": "#94a3b8", "dash": "dot"}))
    if df.heating_setpoint_c.notna().any():
        fig.add_trace(go.Scatter(x=df.sim_time_hours, y=df.heating_setpoint_c, name="Heating SP", line={"color": "#f97316", "dash": "dash"}))
    if df.cooling_setpoint_c.notna().any():
        fig.add_trace(go.Scatter(x=df.sim_time_hours, y=df.cooling_setpoint_c, name="Cooling SP", line={"color": "#0ea5e9", "dash": "dash"}))
    if weather.get("outdoor_temp_forecast_c"):
        last_hour = df.sim_time_hours.iloc[-1]
        fig.add_trace(
            go.Scatter(
                x=[last_hour + h for h in weather["hours_ahead"]],
                y=weather["outdoor_temp_forecast_c"],
                name="Outdoor forecast",
                line={"color": "#94a3b8", "dash": "dot"},
                opacity=0.5,
            )
        )
    fig.update_layout(height=350, margin={"l": 10, "r": 10, "t": 10, "b": 10}, legend={"orientation": "h"})
    st.plotly_chart(fig, use_container_width=True)

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Thermal comfort (PMV)**")
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=df.sim_time_hours, y=df.zone_pmv, name="PMV", line={"color": "#7c3aed"}))
        pmv_min = state.get("comfort_pmv_min", -0.5)
        pmv_max = state.get("comfort_pmv_max", 0.5)
        fig.add_hrect(y0=pmv_min, y1=pmv_max, fillcolor="#22c55e", opacity=0.12, line_width=0)
        fig.update_layout(height=300, margin={"l": 10, "r": 10, "t": 10, "b": 10})
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        st.markdown("**Energy per timestep**")
        fig = go.Figure()
        fig.add_trace(go.Bar(x=df.sim_time_hours, y=df.electricity_facility_j / 3.6e6, name="Electricity (kWh)"))
        fig.add_trace(go.Bar(x=df.sim_time_hours, y=df.district_heating_facility_j / 3.6e6, name="Heating (kWh)"))
        fig.add_trace(go.Bar(x=df.sim_time_hours, y=df.district_cooling_facility_j / 3.6e6, name="Cooling (kWh)"))
        fig.update_layout(barmode="stack", height=300, margin={"l": 10, "r": 10, "t": 10, "b": 10}, legend={"orientation": "h"})
        st.plotly_chart(fig, use_container_width=True)

    st.markdown("**LLM decision timeline**")
    if decisions:
        ddf = pd.DataFrame(decisions)
        ddf = ddf[["sim_time_hours", "heating_setpoint_c", "cooling_setpoint_c", "is_fallback", "rationale"]]

        def _highlight_fallback(row: pd.Series) -> list[str]:
            return ["background-color: #fef3c7" if row["is_fallback"] else ""] * len(row)

        st.dataframe(ddf.style.apply(_highlight_fallback, axis=1), use_container_width=True, hide_index=True)
    else:
        st.caption("No LLM reasoning cycles yet for this run (baseline/manual runs never call the agent).")


def render_comparison() -> None:
    options = run_options()
    if len(options) < 2:
        st.info("Start at least one baseline run and one AI-controlled run to compare them.")
        return

    labels = [f"{o['run_id']} · {o['mode']} · {o['status']}" for o in options]
    ids = [o["run_id"] for o in options]
    baseline_default = next((i for i, o in enumerate(options) if o["mode"] == "manual"), 0)
    ai_default = next((i for i, o in enumerate(options) if o["mode"] == "ai_controlled"), min(1, len(options) - 1))

    c1, c2 = st.columns(2)
    baseline_run = ids[c1.selectbox("Baseline run", range(len(labels)), format_func=lambda i: labels[i], index=baseline_default)]
    ai_run = ids[c2.selectbox("AI-controlled run", range(len(labels)), format_func=lambda i: labels[i], index=ai_default)]

    baseline_summary = safe_get(f"/runs/{baseline_run}/summary")
    ai_summary = safe_get(f"/runs/{ai_run}/summary")
    if not baseline_summary or not ai_summary:
        return

    if baseline_summary["sim_hours_covered"] != ai_summary["sim_hours_covered"]:
        st.caption(
            f"⚠️ Runs cover different simulated durations "
            f"(baseline: {baseline_summary['sim_hours_covered']:.1f}h, AI: {ai_summary['sim_hours_covered']:.1f}h) - "
            "the headline savings figure below uses energy *intensity* (kWh/hour) so it's still a fair comparison, "
            "but for a clean demo, stop both runs at the same sim_time_hours."
        )

    baseline_intensity = baseline_summary["energy_intensity_kwh_per_hour"]
    ai_intensity = ai_summary["energy_intensity_kwh_per_hour"]
    energy_savings_pct = 0.0
    if baseline_intensity > 0:
        energy_savings_pct = 100.0 * (baseline_intensity - ai_intensity) / baseline_intensity

    st.metric(
        "Energy savings (AI vs baseline, per simulated hour)",
        f"{energy_savings_pct:+.1f}%",
        help="Compares kWh-per-simulated-hour rather than raw totals, so it stays fair even if the two runs cover different durations.",
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Baseline energy (kWh/h)", f"{baseline_intensity:.2f}")
    m2.metric("AI energy (kWh/h)", f"{ai_intensity:.2f}")
    m3.metric("Baseline comfort violations", f"{baseline_summary['comfort_violation_pct']:.1f}%")
    m4.metric("AI comfort violations", f"{ai_summary['comfort_violation_pct']:.1f}%")

    fig = go.Figure()
    categories = ["Electricity", "Heating", "Cooling", "Carbon (kg)"]
    fig.add_trace(
        go.Bar(
            name="Baseline",
            x=categories,
            y=[
                baseline_summary["total_electricity_kwh"],
                baseline_summary["total_heating_kwh"],
                baseline_summary["total_cooling_kwh"],
                baseline_summary["estimated_carbon_kg"],
            ],
            marker_color="#94a3b8",
        )
    )
    fig.add_trace(
        go.Bar(
            name="AI-controlled",
            x=categories,
            y=[
                ai_summary["total_electricity_kwh"],
                ai_summary["total_heating_kwh"],
                ai_summary["total_cooling_kwh"],
                ai_summary["estimated_carbon_kg"],
            ],
            marker_color="#22c55e",
        )
    )
    fig.update_layout(barmode="group", height=400, margin={"l": 10, "r": 10, "t": 10, "b": 10})
    st.plotly_chart(fig, use_container_width=True)

    st.caption(
        "Carbon is a directional estimate only (no live grid carbon-intensity feed): "
        "total energy × a static ~0.4 kgCO2/kWh grid-average assumption."
    )

    with st.expander("Raw summaries"):
        st.json({"baseline": baseline_summary, "ai_controlled": ai_summary})


with tab_live:
    if not selected_run:
        st.info("Start a run from the sidebar to see live telemetry here.")
    else:
        render_live(selected_run)

with tab_compare:
    render_comparison()


if auto_refresh:
    time.sleep(refresh_seconds)
    st.rerun()
