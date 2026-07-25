"""Telemetry record shape - one row per simulation timestep per run."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TelemetryRecord:
    """A recorded timestep: sensor/meter readings plus any control action applied."""

    run_id: str
    recorded_at: str
    sim_time_hours: float
    zone_air_temp_c: float
    zone_pmv: float
    outdoor_air_temp_c: float
    electricity_facility_j: float
    district_heating_facility_j: float
    district_cooling_facility_j: float
    heating_setpoint_c: float | None = None
    cooling_setpoint_c: float | None = None


@dataclass
class DecisionRecord:
    """One LLM reasoning cycle: what it was asked, what it decided, and why."""

    run_id: str
    recorded_at: str
    sim_time_hours: float
    heating_setpoint_c: float
    cooling_setpoint_c: float
    rationale: str
    is_fallback: bool
