"""Live weather lookahead, read directly from the running EnergyPlus state.

Must only be called from within a registered EnergyPlus runtime callback -
these ctypes calls are only valid while the simulation is actively inside a
callback invocation, not safely callable from another thread at arbitrary
times.
"""

from __future__ import annotations

from typing import Any


def get_outdoor_temp_forecast(api: Any, state: object, hours_ahead: int = 12) -> list[float]:
    """Next `hours_ahead` hours of outdoor dry-bulb temp (deg C), rolling into tomorrow."""
    current_hour = api.exchange.hour(state)
    timestep = api.exchange.zone_time_step_number(state)

    forecast: list[float] = []
    for offset in range(1, hours_ahead + 1):
        hour = current_hour + offset
        if hour <= 23:
            value = api.exchange.today_weather_outdoor_dry_bulb_at_time(state, hour, timestep)
        else:
            value = api.exchange.tomorrow_weather_outdoor_dry_bulb_at_time(state, hour - 24, timestep)
        forecast.append(value)
    return forecast
