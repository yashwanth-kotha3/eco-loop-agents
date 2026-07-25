"""BuildingAgent: observes live state via MCP, reasons with an OSS LLM, decides setpoints.

Module 6's entire integration surface with this module is:

    decision = await agent.decide(run_id)
    registry.set_pending_action(run_id, decision.to_control_action())

Everything about MCP, prompting, and the LLM backend is contained here.
"""

from __future__ import annotations

import logging

from eco_loop.agent.decision import ControlDecision
from eco_loop.agent.llm_client import LLMClient
from eco_loop.agent.mcp_client import BuildingMCPClient
from eco_loop.agent.prompts import build_messages
from eco_loop.agent.safety import enforce_safety_bounds
from eco_loop.config import ComfortConstraints, LLMSettings, MCPSettings

logger = logging.getLogger(__name__)


class BuildingAgent:
    def __init__(self, mcp_settings: MCPSettings, llm_settings: LLMSettings, comfort: ComfortConstraints) -> None:
        self._mcp_client = BuildingMCPClient(mcp_settings.client_url)
        self._llm = LLMClient(llm_settings)
        self._comfort = comfort

    async def decide(self, run_id: str) -> ControlDecision:
        async with self._mcp_client.session() as caller:
            state = await caller.call("get_building_state", run_id=run_id)
            weather = await caller.call("get_weather_forecast", run_id=run_id)
            recent = await caller.call("get_historical_telemetry", run_id=run_id, limit=6, offset=0)

        try:
            decision = self._llm.decide(build_messages(state, weather, recent, self._comfort))
        except Exception:
            logger.exception("LLM reasoning failed; holding last known setpoints as a safe fallback")
            decision = ControlDecision(
                heating_setpoint_c=state.get("current_heating_setpoint_c") or self._comfort.zone_temp_min_c,
                cooling_setpoint_c=state.get("current_cooling_setpoint_c") or self._comfort.zone_temp_max_c,
                rationale="LLM call failed; holding last known setpoints.",
                is_fallback=True,
            )

        return enforce_safety_bounds(decision, self._comfort)
