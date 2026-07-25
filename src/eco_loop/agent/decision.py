"""The LLM's structured output - Module 6's entire execution contract.

Module 6 only ever needs `decision.to_control_action()`; everything else
here (rationale) exists for logging/dashboard explainability.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from eco_loop.energyplus.points import ControlAction


class ControlDecision(BaseModel):
    heating_setpoint_c: float = Field(description="Proposed heating setpoint in degrees Celsius.")
    cooling_setpoint_c: float = Field(description="Proposed cooling setpoint in degrees Celsius.")
    rationale: str = Field(description="One or two sentences explaining the decision.")
    is_fallback: bool = Field(
        default=False, description="True if this decision is a safe fallback, not real LLM reasoning."
    )

    def to_control_action(self) -> ControlAction:
        return ControlAction(
            heating_setpoint_c=self.heating_setpoint_c,
            cooling_setpoint_c=self.cooling_setpoint_c,
        )
