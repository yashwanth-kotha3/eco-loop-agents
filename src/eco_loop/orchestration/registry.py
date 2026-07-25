"""Shared, thread-safe state for active EnergyPlus runs.

This is the "mailbox" the closed loop is built around: the EnergyPlus
timestep callback (running inside its own worker thread) writes live
building state/weather into it and reads pending control actions/stop
requests back out. The API layer, MCP tools, and (Module 6) the LLM
controller all talk to runs exclusively through this registry - none of
them touch pyenergyplus state directly.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from eco_loop.config import ComfortConstraints
from eco_loop.energyplus.points import ControlAction, SensorReading
from eco_loop.energyplus.runner import TimestepCallback


@dataclass
class BuildingState:
    """A snapshot of the building's current condition + comfort targets."""

    run_id: str
    status: str
    sim_time_hours: float
    zone_air_temp_c: float
    zone_pmv: float
    outdoor_air_temp_c: float
    current_heating_setpoint_c: float
    current_cooling_setpoint_c: float
    comfort: ComfortConstraints
    updated_at: float = field(default_factory=time.time)


@dataclass
class RunHandle:
    run_id: str
    mode: str = "manual"  # manual | ai_controlled
    status: str = "running"  # running | finished | failed
    pending_action: ControlAction | None = None
    stop_requested: bool = False
    building_state: BuildingState | None = None
    weather_forecast_c: list[float] = field(default_factory=list)
    exit_code: int | None = None
    error: str | None = None


class RunRegistry:
    """In-memory registry of active/recent EnergyPlus runs, keyed by run_id."""

    def __init__(self, comfort: ComfortConstraints) -> None:
        self._comfort = comfort
        self._lock = threading.Lock()
        self._runs: dict[str, RunHandle] = {}

    def create(self, run_id: str, mode: str = "manual") -> None:
        with self._lock:
            self._runs[run_id] = RunHandle(run_id=run_id, mode=mode)

    def get(self, run_id: str) -> RunHandle | None:
        with self._lock:
            return self._runs.get(run_id)

    def list_run_ids(self) -> list[str]:
        with self._lock:
            return list(self._runs.keys())

    def set_pending_action(self, run_id: str, action: ControlAction) -> bool:
        with self._lock:
            handle = self._runs.get(run_id)
            if handle is None:
                return False
            handle.pending_action = action
            return True

    def get_pending_action(self, run_id: str) -> ControlAction | None:
        with self._lock:
            handle = self._runs.get(run_id)
            return handle.pending_action if handle else None

    def request_stop(self, run_id: str) -> bool:
        with self._lock:
            handle = self._runs.get(run_id)
            if handle is None:
                return False
            handle.stop_requested = True
            return True

    def should_stop(self, run_id: str) -> bool:
        with self._lock:
            handle = self._runs.get(run_id)
            return bool(handle and handle.stop_requested)

    def record_reading(self, run_id: str, reading: SensorReading) -> None:
        """Called from the EnergyPlus callback thread every timestep."""
        with self._lock:
            handle = self._runs.get(run_id)
            if handle is None:
                return
            handle.weather_forecast_c = reading.outdoor_temp_forecast_c
            handle.building_state = BuildingState(
                run_id=run_id,
                status=handle.status,
                sim_time_hours=reading.sim_time_hours,
                zone_air_temp_c=reading.zone_air_temp_c,
                zone_pmv=reading.zone_pmv,
                outdoor_air_temp_c=reading.outdoor_air_temp_c,
                current_heating_setpoint_c=reading.current_heating_setpoint_c,
                current_cooling_setpoint_c=reading.current_cooling_setpoint_c,
                comfort=self._comfort,
            )

    def mark_finished(self, run_id: str, exit_code: int) -> None:
        with self._lock:
            handle = self._runs.get(run_id)
            if handle is None:
                return
            handle.status = "finished"
            handle.exit_code = exit_code

    def mark_failed(self, run_id: str, error: str) -> None:
        with self._lock:
            handle = self._runs.get(run_id)
            if handle is None:
                return
            handle.status = "failed"
            handle.error = error


def registry_policy(registry: RunRegistry, run_id: str) -> TimestepCallback:
    """The timestep policy used for API/MCP/LLM-driven runs.

    Records live state into the registry, then applies whatever control
    action is currently sitting in that run's mailbox (set via the
    `set_hvac_setpoints` MCP tool / API endpoint, held until replaced).
    """

    def _policy(reading: SensorReading) -> ControlAction | None:
        registry.record_reading(run_id, reading)
        return registry.get_pending_action(run_id)

    return _policy
