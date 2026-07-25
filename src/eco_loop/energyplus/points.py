"""Declarative sensor/actuator points and the data structures exchanged each timestep.

Keeping the point list here (rather than scattered through the runner) means
swapping in a different building model mostly means editing this file plus
the IDF, not the control-loop logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class VariablePoint:
    """An EnergyPlus Output:Variable to read each timestep, identified by (name, key)."""

    label: str  # our internal name for this point, e.g. "zone_air_temp_c"
    variable_name: str  # EnergyPlus variable name, e.g. "Zone Mean Air Temperature"
    key: str  # the zone/object key, e.g. "ZONE1"


@dataclass(frozen=True)
class MeterPoint:
    """An EnergyPlus meter to read each timestep, e.g. Electricity:Facility."""

    label: str
    meter_name: str


@dataclass(frozen=True)
class ActuatorPoint:
    """An EnergyPlus actuator the controller may write to each timestep."""

    label: str
    component_type: str  # e.g. "Schedule:Constant"
    control_type: str  # e.g. "Schedule Value"
    key: str  # e.g. "HEATING SETPOINT"


# --- Baseline single-zone model point map -----------------------------------
# Matches the Zone/People/Schedule names in models/baseline.idf (Module 1).

ZONE_NAME = "ZONE1"

VARIABLE_POINTS: tuple[VariablePoint, ...] = (
    VariablePoint("zone_air_temp_c", "Zone Mean Air Temperature", ZONE_NAME),
    VariablePoint("zone_pmv", "Zone Thermal Comfort Fanger Model PMV", "ZONE1 PEOPLE"),
    VariablePoint("outdoor_air_temp_c", "Site Outdoor Air Drybulb Temperature", "Environment"),
)

METER_POINTS: tuple[MeterPoint, ...] = (
    # Lights/equipment/fans. Note: "Electricity:Facility" itself doesn't resolve
    # to a valid handle on this EnergyPlus build (get_meter_handle returns -1
    # despite the meter existing per eplusout.mtd - verified empirically).
    # "Electricity:Building" aggregates the same end uses and is equivalent for
    # a single-building model.
    MeterPoint("electricity_facility_j", "Electricity:Building"),
    # IdealLoadsAirSystem heating/cooling is metered as purchased district energy,
    # not electricity - both must be tracked to get a real total-energy picture.
    MeterPoint("district_heating_facility_j", "DistrictHeatingWater:Facility"),
    MeterPoint("district_cooling_facility_j", "DistrictCooling:Facility"),
)

ACTUATOR_POINTS: tuple[ActuatorPoint, ...] = (
    ActuatorPoint("heating_setpoint_c", "Schedule:Constant", "Schedule Value", "Heating Setpoint Schedule"),
    ActuatorPoint("cooling_setpoint_c", "Schedule:Constant", "Schedule Value", "Cooling Setpoint Schedule"),
)


@dataclass
class SensorReading:
    """A snapshot of all monitored points at one simulation timestep."""

    sim_time_hours: float
    zone_air_temp_c: float
    zone_pmv: float
    outdoor_air_temp_c: float
    electricity_facility_j: float
    district_heating_facility_j: float
    district_cooling_facility_j: float
    current_heating_setpoint_c: float = 0.0
    current_cooling_setpoint_c: float = 0.0
    # Next N hours of outdoor dry-bulb forecast, read live from the EnergyPlus
    # weather file via the running simulation - not persisted to SQLite,
    # just carried through to the registry's live building-state cache.
    outdoor_temp_forecast_c: list[float] = field(default_factory=list)


@dataclass
class ControlAction:
    """Setpoint values to write back into the running EnergyPlus instance."""

    heating_setpoint_c: float | None = None
    cooling_setpoint_c: float | None = None
