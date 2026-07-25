"""Manual verification: drive every MCP tool over the real protocol against a
real EnergyPlus run. Not a pytest suite (hackathon-speed mode) - just proof
the MCP layer actually works end to end, run on demand.
"""

from __future__ import annotations

import asyncio
import json
import time

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

MCP_URL = "http://localhost:8765/mcp"


async def main() -> None:
    async with streamablehttp_client(MCP_URL) as (read, write, _get_session_id):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("TOOLS:", [t.name for t in tools.tools])

            result = await session.call_tool("start_simulation", {})
            payload = json.loads(result.content[0].text)
            run_id = payload["run_id"]
            print("start_simulation ->", payload)

            print("waiting for warmup to clear...")
            time.sleep(5)

            result = await session.call_tool("get_building_state", {"run_id": run_id})
            print("get_building_state ->", result.content[0].text)

            result = await session.call_tool("get_weather_forecast", {"run_id": run_id})
            print("get_weather_forecast ->", result.content[0].text)

            result = await session.call_tool("get_current_telemetry", {"run_id": run_id})
            print("get_current_telemetry ->", result.content[0].text)

            result = await session.call_tool(
                "set_hvac_setpoints", {"run_id": run_id, "heating_setpoint_c": 19.5, "cooling_setpoint_c": 25.5}
            )
            print("set_hvac_setpoints ->", result.content[0].text)

            time.sleep(3)
            result = await session.call_tool("get_building_state", {"run_id": run_id})
            print("get_building_state (after setpoint change) ->", result.content[0].text)

            result = await session.call_tool(
                "get_historical_telemetry", {"run_id": run_id, "limit": 5, "offset": 0}
            )
            # List-returning tools emit one content block *per item* (and zero
            # blocks for an empty list) - structuredContent carries the real,
            # complete value. See eco_loop.agent.mcp_client for the same fix
            # applied to the actual agent's MCP client.
            print("get_historical_telemetry ->", result.structuredContent)

            result = await session.call_tool("stop_simulation", {"run_id": run_id})
            print("stop_simulation ->", result.content[0].text)

            time.sleep(3)
            result = await session.call_tool("get_simulation_status", {"run_id": run_id})
            print("get_simulation_status ->", result.content[0].text)


if __name__ == "__main__":
    asyncio.run(main())
