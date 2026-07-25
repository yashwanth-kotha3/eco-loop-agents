"""Prompt construction for the building control LLM."""

from __future__ import annotations

import json
from typing import Any

from eco_loop.config import ComfortConstraints

SYSTEM_PROMPT = """You are the autonomous HVAC control agent for a Honeywell Eco-Loop smart building.
Every reasoning cycle you receive the building's current state, a short recent history, and an
outdoor temperature forecast, and you must propose heating and cooling setpoints for the next
control interval.

Objectives, in priority order:
1. Occupant thermal comfort: keep the Fanger PMV comfort index within the given bounds. Comfort
   is a hard requirement, not a preference.
2. Minimize energy consumption (electricity + district heating/cooling), which is also the
   dominant driver of the building's carbon footprint - there is no separate grid carbon signal,
   so treat lower energy use as a direct proxy for lower emissions.
3. Anticipate the weather forecast: pre-heat or pre-cool moderately ahead of a temperature swing
   rather than reacting only after the zone drifts, if that reduces peak energy demand without
   harming comfort.

Always respond with the requested structured JSON: heating_setpoint_c, cooling_setpoint_c, and a
short rationale. Setpoints must stay within the comfort bounds you are given - never propose a
value outside them."""


def build_messages(
    building_state: dict[str, Any],
    weather_forecast: dict[str, Any],
    recent_telemetry: list[dict[str, Any]],
    comfort: ComfortConstraints,
) -> list[dict[str, str]]:
    observation = {
        "building_state": building_state,
        "weather_forecast_next_hours_c": weather_forecast.get("outdoor_temp_forecast_c", []),
        "recent_telemetry": recent_telemetry,
        "comfort_bounds": {
            "pmv_min": comfort.pmv_min,
            "pmv_max": comfort.pmv_max,
            "zone_temp_min_c": comfort.zone_temp_min_c,
            "zone_temp_max_c": comfort.zone_temp_max_c,
        },
    }
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(observation, indent=2)},
    ]
