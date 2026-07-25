"""Manual check that actuator writes take effect in the same running EnergyPlus instance."""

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
    if 100 <= _seen <= 110:
        print(f"[{_seen}] t={reading.sim_time_hours:.2f}h zone_temp={reading.zone_air_temp_c:.2f}C -> forcing heating setpoint to 22C")
        return ControlAction(heating_setpoint_c=22.0)
    return None


if __name__ == "__main__":
    settings = get_settings()
    runner = EnergyPlusRunner(settings.energyplus, on_timestep)
    exit_code = runner.run()
    print(f"exit_code={exit_code} timesteps={_seen}")
