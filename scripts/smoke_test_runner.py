"""Manual smoke test for the EnergyPlusRunner - not part of the pytest suite.

Runs the baseline model and prints the first few sensor readings plus the
final exit code, to sanity-check the wiring against a real EnergyPlus
install. Run inside the `api` container/image (needs pyenergyplus), e.g.:
`docker compose run --rm --no-deps api python3 scripts/smoke_test_runner.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from eco_loop.config import get_settings
from eco_loop.energyplus.points import ControlAction, SensorReading
from eco_loop.energyplus.runner import EnergyPlusRunner

_seen = 0


def on_timestep(reading: SensorReading) -> ControlAction | None:
    global _seen
    _seen += 1
    if _seen <= 5 or _seen % 500 == 0:
        print(
            f"[{_seen}] t={reading.sim_time_hours:.2f}h "
            f"zone_temp={reading.zone_air_temp_c:.2f}C pmv={reading.zone_pmv:.2f} "
            f"elec_J={reading.electricity_facility_j:.0f} "
            f"heat_J={reading.district_heating_facility_j:.0f} "
            f"cool_J={reading.district_cooling_facility_j:.0f}"
        )
    return None


if __name__ == "__main__":
    settings = get_settings()
    runner = EnergyPlusRunner(settings.energyplus, on_timestep)
    exit_code = runner.run()
    print(f"EnergyPlus exit code: {exit_code}, timesteps observed: {_seen}")
    sys.exit(0 if exit_code == 0 else 1)
