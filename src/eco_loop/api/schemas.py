"""Pydantic response schemas for the API."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class TelemetryRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
