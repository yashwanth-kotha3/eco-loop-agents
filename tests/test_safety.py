"""Unit tests for eco_loop.agent.safety and eco_loop.agent.decision.

Pure-function tests - no EnergyPlus, no LLM, no network. These back the
"advisory, never authoritative" safety claims in the README with something
beyond narrative: the same clamping/oscillation logic that caught a real
hallucinated 4.0C setpoint during live testing (see docs/ARCHITECTURE.md
Sec7) is exercised here directly.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from eco_loop.agent.decision import ControlDecision
from eco_loop.agent.safety import enforce_safety_bounds, suppress_oscillation
from eco_loop.config import ComfortConstraints
from eco_loop.energyplus.points import ControlAction

COMFORT = ComfortConstraints(pmv_min=-0.5, pmv_max=0.5, zone_temp_min_c=20.0, zone_temp_max_c=26.0)


def _decision(heating: float, cooling: float, is_fallback: bool = False) -> ControlDecision:
    return ControlDecision(
        heating_setpoint_c=heating,
        cooling_setpoint_c=cooling,
        rationale="test rationale",
        is_fallback=is_fallback,
    )


# --- enforce_safety_bounds ---------------------------------------------------


def test_enforce_safety_bounds_leaves_in_bounds_decision_unchanged() -> None:
    decision = _decision(heating=21.0, cooling=24.0)

    result = enforce_safety_bounds(decision, COMFORT)

    assert result.heating_setpoint_c == 21.0
    assert result.cooling_setpoint_c == 24.0
    assert result.rationale == "test rationale"


def test_enforce_safety_bounds_clamps_hallucinated_low_heating_setpoint() -> None:
    # The exact scenario caught during live testing: the LLM proposed 4.0C
    # while reasoning from an already out-of-bounds PMV reading.
    decision = _decision(heating=4.0, cooling=24.0)

    result = enforce_safety_bounds(decision, COMFORT)

    assert result.heating_setpoint_c == COMFORT.zone_temp_min_c
    assert "[safety-clamped to comfort bounds]" in result.rationale


def test_enforce_safety_bounds_clamps_above_max() -> None:
    decision = _decision(heating=22.0, cooling=40.0)

    result = enforce_safety_bounds(decision, COMFORT)

    assert result.cooling_setpoint_c == COMFORT.zone_temp_max_c
    assert "[safety-clamped to comfort bounds]" in result.rationale


def test_enforce_safety_bounds_widens_setpoints_that_violate_min_deadband() -> None:
    # Heating and cooling proposed too close together - would short-cycle the
    # HVAC system if applied as-is.
    decision = _decision(heating=22.0, cooling=22.3)

    result = enforce_safety_bounds(decision, COMFORT)

    assert result.cooling_setpoint_c - result.heating_setpoint_c >= 1.0
    assert "[safety-clamped to comfort bounds]" in result.rationale


def test_enforce_safety_bounds_preserves_is_fallback_flag() -> None:
    decision = _decision(heating=4.0, cooling=24.0, is_fallback=True)

    result = enforce_safety_bounds(decision, COMFORT)

    assert result.is_fallback is True


# --- suppress_oscillation ----------------------------------------------------


def test_suppress_oscillation_passes_through_when_no_previous_action() -> None:
    decision = _decision(heating=21.0, cooling=24.0)

    result = suppress_oscillation(decision, None)

    assert result is decision


def test_suppress_oscillation_passes_through_when_previous_action_incomplete() -> None:
    decision = _decision(heating=21.0, cooling=24.0)
    previous = ControlAction(heating_setpoint_c=None, cooling_setpoint_c=None)

    result = suppress_oscillation(decision, previous)

    assert result is decision


def test_suppress_oscillation_holds_minor_change_on_both_setpoints() -> None:
    decision = _decision(heating=21.1, cooling=24.1)
    previous = ControlAction(heating_setpoint_c=21.0, cooling_setpoint_c=24.0)

    result = suppress_oscillation(decision, previous)

    assert result.heating_setpoint_c == 21.0
    assert result.cooling_setpoint_c == 24.0
    assert "[minor change suppressed to avoid oscillation]" in result.rationale


def test_suppress_oscillation_holds_only_the_setpoint_that_barely_changed() -> None:
    # Heating barely moved, cooling moved a lot - only heating should be held.
    decision = _decision(heating=21.1, cooling=25.0)
    previous = ControlAction(heating_setpoint_c=21.0, cooling_setpoint_c=24.0)

    result = suppress_oscillation(decision, previous)

    assert result.heating_setpoint_c == 21.0
    assert result.cooling_setpoint_c == 25.0


def test_suppress_oscillation_allows_a_real_change_through_unsuppressed() -> None:
    decision = _decision(heating=19.5, cooling=20.5)
    previous = ControlAction(heating_setpoint_c=21.0, cooling_setpoint_c=24.0)

    result = suppress_oscillation(decision, previous)

    assert result is decision
    assert "[minor change suppressed" not in result.rationale


def test_suppress_oscillation_boundary_at_exact_threshold_is_not_suppressed() -> None:
    # The threshold check is strict '<', so a change of exactly 0.3 counts as real.
    decision = _decision(heating=21.3, cooling=24.0)
    previous = ControlAction(heating_setpoint_c=21.0, cooling_setpoint_c=24.0)

    result = suppress_oscillation(decision, previous)

    assert result.heating_setpoint_c == 21.3


# --- ControlDecision ----------------------------------------------------------


def test_control_decision_is_fallback_defaults_to_false() -> None:
    decision = ControlDecision(heating_setpoint_c=21.0, cooling_setpoint_c=24.0, rationale="x")

    assert decision.is_fallback is False


def test_control_decision_to_control_action_maps_setpoints_only() -> None:
    decision = _decision(heating=21.0, cooling=24.0)

    action = decision.to_control_action()

    assert action.heating_setpoint_c == 21.0
    assert action.cooling_setpoint_c == 24.0


@pytest.mark.parametrize("missing_field", ["heating_setpoint_c", "cooling_setpoint_c", "rationale"])
def test_control_decision_requires_all_mandatory_fields(missing_field: str) -> None:
    fields: dict[str, object] = {"heating_setpoint_c": 21.0, "cooling_setpoint_c": 24.0, "rationale": "x"}
    del fields[missing_field]

    with pytest.raises(ValidationError):
        ControlDecision(**fields)  # type: ignore[arg-type]  # deliberately missing a required field


def test_control_decision_rejects_non_numeric_setpoint() -> None:
    with pytest.raises(ValidationError):
        ControlDecision(
            heating_setpoint_c="not-a-number",  # type: ignore[arg-type]  # deliberately wrong type
            cooling_setpoint_c=24.0,
            rationale="x",
        )
