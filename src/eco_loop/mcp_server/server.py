"""MCP server exposing building-control tools, backed by the FastAPI service.

Deliberately a thin HTTP adapter over the FastAPI backend (Module 3) rather
than a second implementation of "how to talk to EnergyPlus": there's exactly
one control path (API -> registry -> runner), and both a human hitting the
REST API and an LLM calling these MCP tools go through it identically.
"""

from __future__ import annotations

import logging
from typing import Any, cast

import httpx
from mcp.server.fastmcp import FastMCP

from eco_loop.config import MCPSettings

logger = logging.getLogger(__name__)

JSONObject = dict[str, Any]
JSONObjectList = list[JSONObject]


def _get_object(client: httpx.Client, path: str, **params: Any) -> JSONObject:
    resp = client.get(path, params=params or None)
    resp.raise_for_status()
    return cast(JSONObject, resp.json())


def _get_object_list(client: httpx.Client, path: str, **params: Any) -> JSONObjectList:
    resp = client.get(path, params=params or None)
    resp.raise_for_status()
    return cast(JSONObjectList, resp.json())


def _post_object(client: httpx.Client, path: str, **params: Any) -> JSONObject:
    resp = client.post(path, params=params or None)
    resp.raise_for_status()
    return cast(JSONObject, resp.json())


def build_mcp_server(settings: MCPSettings) -> FastMCP:
    mcp: FastMCP = FastMCP(name="eco-loop-building-agent", host=settings.host, port=settings.port)
    client = httpx.Client(base_url=settings.api_base_url, timeout=10.0)

    @mcp.tool()
    def get_current_telemetry(run_id: str) -> JSONObject:
        """Latest sensor/meter reading for a run: zone temp, PMV, energy meters."""
        return _get_object(client, f"/telemetry/{run_id}/latest") or {"detail": "no telemetry yet"}

    @mcp.tool()
    def get_historical_telemetry(run_id: str, limit: int = 200, offset: int = 0) -> JSONObjectList:
        """Persisted timestep history for a run, oldest first."""
        return _get_object_list(client, f"/telemetry/{run_id}/history", limit=limit, offset=offset)

    @mcp.tool()
    def get_building_state(run_id: str) -> JSONObject:
        """Current zone conditions, active setpoints, and comfort bounds for a run."""
        return _get_object(client, f"/runs/{run_id}/state")

    @mcp.tool()
    def get_weather_forecast(run_id: str) -> JSONObject:
        """Outdoor dry-bulb temperature forecast for the next ~12 hours, from the live sim."""
        return _get_object(client, f"/runs/{run_id}/weather")

    @mcp.tool()
    def set_hvac_setpoints(
        run_id: str,
        heating_setpoint_c: float | None = None,
        cooling_setpoint_c: float | None = None,
    ) -> JSONObject:
        """Command new heating/cooling setpoints. Held until changed again; pass only what should change."""
        return _post_object(
            client,
            f"/runs/{run_id}/setpoints",
            heating_setpoint_c=heating_setpoint_c,
            cooling_setpoint_c=cooling_setpoint_c,
        )

    @mcp.tool()
    def start_simulation() -> JSONObject:
        """Start a new EnergyPlus run. Returns the run_id every other tool needs."""
        return _post_object(client, "/runs/start")

    @mcp.tool()
    def stop_simulation(run_id: str) -> JSONObject:
        """Request the running simulation to stop early."""
        return _post_object(client, f"/runs/{run_id}/stop")

    @mcp.tool()
    def get_simulation_status(run_id: str) -> JSONObject:
        """Status of a run: running, finished, or failed."""
        return _get_object(client, f"/runs/{run_id}/status")

    return mcp
