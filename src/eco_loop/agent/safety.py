"""Hard safety clamp on the LLM's proposed setpoints.

The LLM's reasoning is advisory, not authoritative: whatever it proposes gets
clipped into the configured comfort band and a minimum heating/cooling
deadband before it's ever allowed near an actuator. This is what keeps a bad
or hallucinated LLM output from ever compromising occupant comfort or
short-cycling the HVAC system.
"""

from __future__ import annotations

from eco_loop.agent.decision import ControlDecision
from eco_loop.config import ComfortConstraints
from eco_loop.energyplus.points import ControlAction

_MIN_DEADBAND_C = 1.0
_MIN_SETPOINT_CHANGE_C = 0.3


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(value, high))


def enforce_safety_bounds(decision: ControlDecision, comfort: ComfortConstraints) -> ControlDecision:
    heating = _clip(decision.heating_setpoint_c, comfort.zone_temp_min_c, comfort.zone_temp_max_c)
    cooling = _clip(decision.cooling_setpoint_c, comfort.zone_temp_min_c, comfort.zone_temp_max_c)

    if cooling - heating < _MIN_DEADBAND_C:
        midpoint = (heating + cooling) / 2
        heating = midpoint - _MIN_DEADBAND_C / 2
        cooling = midpoint + _MIN_DEADBAND_C / 2

    was_clamped = heating != decision.heating_setpoint_c or cooling != decision.cooling_setpoint_c
    rationale = decision.rationale
    if was_clamped:
        rationale = f"{rationale} [safety-clamped to comfort bounds]"

    return ControlDecision(
        heating_setpoint_c=heating,
        cooling_setpoint_c=cooling,
        rationale=rationale,
        is_fallback=decision.is_fallback,
    )


def suppress_oscillation(decision: ControlDecision, previous_action: ControlAction | None) -> ControlDecision:
    """Hold the previous setpoint if the new proposal barely differs from it.

    Prevents reasoning-cycle-to-reasoning-cycle noise from flapping/
    short-cycling the HVAC equipment between near-identical setpoints.
    """
    if previous_action is None or previous_action.heating_setpoint_c is None or previous_action.cooling_setpoint_c is None:
        return decision

    heating, cooling = decision.heating_setpoint_c, decision.cooling_setpoint_c
    suppressed = False

    if abs(heating - previous_action.heating_setpoint_c) < _MIN_SETPOINT_CHANGE_C:
        heating = previous_action.heating_setpoint_c
        suppressed = True
    if abs(cooling - previous_action.cooling_setpoint_c) < _MIN_SETPOINT_CHANGE_C:
        cooling = previous_action.cooling_setpoint_c
        suppressed = True

    if not suppressed:
        return decision

    return ControlDecision(
        heating_setpoint_c=heating,
        cooling_setpoint_c=cooling,
        rationale=f"{decision.rationale} [minor change suppressed to avoid oscillation]",
        is_fallback=decision.is_fallback,
    )
