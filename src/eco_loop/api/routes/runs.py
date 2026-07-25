"""Endpoints to start/stop EnergyPlus runs and read/command live building state.

/runs/start currently starts a run with no setpoint commanded (the zone
holds the IDF's default schedule) - the loop only starts commanding
setpoints once something (an operator, or Module 5's LLM agent) calls
`POST /runs/{run_id}/setpoints`. That's a deliberate seam: Module 5/6 drive
this exact same mailbox, so this API surface doesn't change under them.
"""

from __future__ import annotations

import logging
import threading
import uuid

from fastapi import APIRouter, HTTPException, Request

from eco_loop.api.deps import get_context
from eco_loop.context import AppContext
from eco_loop.energyplus.points import ControlAction
from eco_loop.energyplus.runner import EnergyPlusRunner, TimestepCallback
from eco_loop.orchestration.controller import llm_controller_policy
from eco_loop.orchestration.registry import registry_policy
from eco_loop.telemetry.metrics import RunSummary, compute_run_summary
from eco_loop.telemetry.recorder import with_telemetry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/runs", tags=["runs"])


def _launch(ctx: AppContext, run_id: str, policy: TimestepCallback) -> None:
    def _execute() -> None:
        try:
            runner = EnergyPlusRunner(
                ctx.settings.energyplus,
                with_telemetry(ctx.telemetry, run_id, policy),
                should_stop=lambda: ctx.registry.should_stop(run_id),
            )
            exit_code = runner.run()
            ctx.telemetry.flush()
            ctx.registry.mark_finished(run_id, exit_code)
            logger.info("run finished", extra={"run_id": run_id, "exit_code": exit_code})
        except Exception as exc:
            ctx.registry.mark_failed(run_id, str(exc))
            logger.exception("run failed", extra={"run_id": run_id})

    threading.Thread(target=_execute, name=f"eplus-{run_id}", daemon=True).start()


@router.post("/start")
def start_run(request: Request) -> dict[str, str]:
    """Start a manually/API-controlled run (the 'baseline' mode) - setpoints only
    change when something calls POST /runs/{run_id}/setpoints."""
    ctx = get_context(request)
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    ctx.registry.create(run_id, mode="manual")
    _launch(ctx, run_id, registry_policy(ctx.registry, run_id))
    return {"run_id": run_id, "status": "started", "mode": "manual"}


@router.post("/start-ai-controlled")
def start_ai_controlled_run(request: Request) -> dict[str, str]:
    """Start a run driven end to end by the LLM agent (Module 5+6)."""
    ctx = get_context(request)
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    ctx.registry.create(run_id, mode="ai_controlled")
    interval_hours = ctx.settings.llm.reasoning_interval_minutes / 60.0
    policy = llm_controller_policy(ctx.agent, ctx.registry, ctx.telemetry, run_id, interval_hours)
    _launch(ctx, run_id, policy)
    return {"run_id": run_id, "status": "started", "mode": "ai_controlled"}


@router.get("/{run_id}/status")
def run_status(run_id: str, request: Request) -> dict[str, str | int | None]:
    handle = get_context(request).registry.get(run_id)
    if handle is None:
        raise HTTPException(status_code=404, detail="unknown run_id")
    return {
        "run_id": run_id,
        "mode": handle.mode,
        "status": handle.status,
        "exit_code": handle.exit_code,
        "error": handle.error,
    }


@router.post("/{run_id}/stop")
def stop_run(run_id: str, request: Request) -> dict[str, str]:
    if not get_context(request).registry.request_stop(run_id):
        raise HTTPException(status_code=404, detail="unknown run_id")
    return {"run_id": run_id, "status": "stop_requested"}


@router.get("/{run_id}/state")
def building_state(run_id: str, request: Request) -> dict[str, object]:
    handle = get_context(request).registry.get(run_id)
    if handle is None:
        raise HTTPException(status_code=404, detail="unknown run_id")
    if handle.building_state is None:
        return {"run_id": run_id, "status": handle.status, "detail": "no readings yet (still warming up)"}

    state = handle.building_state
    return {
        "run_id": run_id,
        "status": handle.status,
        "sim_time_hours": state.sim_time_hours,
        "zone_air_temp_c": state.zone_air_temp_c,
        "zone_pmv": state.zone_pmv,
        "outdoor_air_temp_c": state.outdoor_air_temp_c,
        "current_heating_setpoint_c": state.current_heating_setpoint_c,
        "current_cooling_setpoint_c": state.current_cooling_setpoint_c,
        "comfort_pmv_min": state.comfort.pmv_min,
        "comfort_pmv_max": state.comfort.pmv_max,
        "comfort_zone_temp_min_c": state.comfort.zone_temp_min_c,
        "comfort_zone_temp_max_c": state.comfort.zone_temp_max_c,
    }


@router.get("/{run_id}/weather")
def weather_forecast(run_id: str, request: Request) -> dict[str, object]:
    handle = get_context(request).registry.get(run_id)
    if handle is None:
        raise HTTPException(status_code=404, detail="unknown run_id")
    return {
        "run_id": run_id,
        "outdoor_temp_forecast_c": handle.weather_forecast_c,
        "hours_ahead": list(range(1, len(handle.weather_forecast_c) + 1)),
    }


@router.post("/{run_id}/setpoints")
def set_setpoints(
    run_id: str,
    request: Request,
    heating_setpoint_c: float | None = None,
    cooling_setpoint_c: float | None = None,
) -> dict[str, object]:
    if heating_setpoint_c is None and cooling_setpoint_c is None:
        raise HTTPException(status_code=400, detail="provide heating_setpoint_c and/or cooling_setpoint_c")

    ctx = get_context(request)
    action = ControlAction(heating_setpoint_c=heating_setpoint_c, cooling_setpoint_c=cooling_setpoint_c)
    if not ctx.registry.set_pending_action(run_id, action):
        raise HTTPException(status_code=404, detail="unknown run_id")

    return {
        "run_id": run_id,
        "heating_setpoint_c": heating_setpoint_c,
        "cooling_setpoint_c": cooling_setpoint_c,
    }


@router.get("/{run_id}/decisions")
def decisions(run_id: str, request: Request) -> list[dict[str, object]]:
    records = get_context(request).telemetry.get_decisions(run_id)
    return [
        {
            "run_id": d.run_id,
            "recorded_at": d.recorded_at,
            "sim_time_hours": d.sim_time_hours,
            "heating_setpoint_c": d.heating_setpoint_c,
            "cooling_setpoint_c": d.cooling_setpoint_c,
            "rationale": d.rationale,
            "is_fallback": d.is_fallback,
        }
        for d in records
    ]


@router.get("/{run_id}/summary")
def summary(run_id: str, request: Request) -> RunSummary:
    ctx = get_context(request)
    return compute_run_summary(ctx.telemetry, run_id, ctx.settings.comfort.pmv_min, ctx.settings.comfort.pmv_max)
