"""Aggregate run metrics: energy, comfort, estimated carbon, runtime stats.

EnergyPlus meter values (via the runtime API) are reported as a per-timestep
delta - energy used since the meter was last read - not a running total, so
totals here are SUMs over the run's recorded history, confirmed empirically
against live telemetry (a constant electric load reads as the *same* value
every timestep, not a monotonically increasing one).
"""

from __future__ import annotations

from dataclasses import dataclass

from eco_loop.telemetry.store import TelemetryStore

_JOULES_PER_KWH = 3_600_000.0
# No live grid carbon-intensity feed is available; this is a documented,
# static approximation (roughly a global grid average) used only to give a
# directional carbon estimate, not a certified figure.
_DEFAULT_CARBON_INTENSITY_KG_PER_KWH = 0.4


@dataclass
class RunSummary:
    run_id: str
    timestep_count: int
    sim_hours_covered: float
    total_electricity_kwh: float
    total_heating_kwh: float
    total_cooling_kwh: float
    total_energy_kwh: float
    energy_intensity_kwh_per_hour: float
    estimated_carbon_kg: float
    avg_pmv: float
    min_pmv: float
    max_pmv: float
    comfort_violation_pct: float
    decision_count: int
    llm_failure_count: int


def compute_run_summary(
    telemetry: TelemetryStore, run_id: str, pmv_min: float, pmv_max: float
) -> RunSummary:
    records = telemetry.get_history(run_id, limit=2_000_000)
    if not records:
        return RunSummary(run_id, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0)

    total_electricity_j = sum(r.electricity_facility_j for r in records)
    total_heating_j = sum(r.district_heating_facility_j for r in records)
    total_cooling_j = sum(r.district_cooling_facility_j for r in records)
    total_energy_kwh = (total_electricity_j + total_heating_j + total_cooling_j) / _JOULES_PER_KWH

    pmvs = [r.zone_pmv for r in records]
    violations = sum(1 for v in pmvs if v < pmv_min or v > pmv_max)

    decisions = telemetry.get_decisions(run_id)
    sim_hours_covered = records[-1].sim_time_hours - records[0].sim_time_hours

    return RunSummary(
        run_id=run_id,
        timestep_count=len(records),
        sim_hours_covered=sim_hours_covered,
        total_electricity_kwh=total_electricity_j / _JOULES_PER_KWH,
        total_heating_kwh=total_heating_j / _JOULES_PER_KWH,
        total_cooling_kwh=total_cooling_j / _JOULES_PER_KWH,
        total_energy_kwh=total_energy_kwh,
        energy_intensity_kwh_per_hour=total_energy_kwh / sim_hours_covered if sim_hours_covered > 0 else 0.0,
        estimated_carbon_kg=total_energy_kwh * _DEFAULT_CARBON_INTENSITY_KG_PER_KWH,
        avg_pmv=sum(pmvs) / len(pmvs),
        min_pmv=min(pmvs),
        max_pmv=max(pmvs),
        comfort_violation_pct=100.0 * violations / len(pmvs),
        decision_count=len(decisions),
        llm_failure_count=sum(1 for d in decisions if d.is_fallback),
    )
