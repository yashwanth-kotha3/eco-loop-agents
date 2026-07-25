"""The closed-loop control policy: periodically invokes the LLM agent and
feeds safe, deadband/oscillation-protected setpoints into the run's mailbox.

Runs synchronously on the EnergyPlus callback thread. For a hackathon-scale
demo run (a short period, a coarse reasoning cadence) blocking the sim for
the few seconds an LLM call takes is simpler and more predictable than an
out-of-band async scheduler, and keeps observation and action strictly
ordered - no races over "what did the building look like when this decision
was made."
"""

from __future__ import annotations

import asyncio
import logging

from eco_loop.agent.agent import BuildingAgent
from eco_loop.agent.decision import ControlDecision
from eco_loop.agent.safety import suppress_oscillation
from eco_loop.energyplus.points import ControlAction, SensorReading
from eco_loop.energyplus.runner import TimestepCallback
from eco_loop.orchestration.registry import RunRegistry
from eco_loop.telemetry.store import TelemetryStore

logger = logging.getLogger(__name__)


def llm_controller_policy(
    agent: BuildingAgent,
    registry: RunRegistry,
    telemetry: TelemetryStore,
    run_id: str,
    reasoning_interval_hours: float,
) -> TimestepCallback:
    next_reasoning_hour = 0.0
    consecutive_failures = 0

    def _policy(reading: SensorReading) -> ControlAction | None:
        nonlocal next_reasoning_hour, consecutive_failures

        # Fresh state visible to the agent's MCP calls *before* it reasons.
        registry.record_reading(run_id, reading)

        if reading.sim_time_hours >= next_reasoning_hour:
            next_reasoning_hour = reading.sim_time_hours + reasoning_interval_hours
            previous_action = registry.get_pending_action(run_id)

            try:
                decision = asyncio.run(agent.decide(run_id))
                decision = suppress_oscillation(decision, previous_action)
                registry.set_pending_action(run_id, decision.to_control_action())
                consecutive_failures = 0
            except Exception:
                consecutive_failures += 1
                logger.exception(
                    "controller: reasoning pipeline failed (%d consecutive); holding setpoints",
                    consecutive_failures,
                    extra={"run_id": run_id, "sim_time_hours": reading.sim_time_hours},
                )
                fallback_heating = (
                    previous_action.heating_setpoint_c
                    if previous_action and previous_action.heating_setpoint_c is not None
                    else reading.current_heating_setpoint_c
                )
                fallback_cooling = (
                    previous_action.cooling_setpoint_c
                    if previous_action and previous_action.cooling_setpoint_c is not None
                    else reading.current_cooling_setpoint_c
                )
                decision = ControlDecision(
                    heating_setpoint_c=fallback_heating,
                    cooling_setpoint_c=fallback_cooling,
                    rationale=f"Controller-level failure ({consecutive_failures} consecutive); holding setpoints.",
                    is_fallback=True,
                )
                # Setpoints are unchanged, but still applied explicitly so the
                # simulation keeps running on a known-good, comfort-safe state.
                registry.set_pending_action(run_id, decision.to_control_action())

            telemetry.record_decision(run_id, reading.sim_time_hours, decision)

        return registry.get_pending_action(run_id)

    return _policy
