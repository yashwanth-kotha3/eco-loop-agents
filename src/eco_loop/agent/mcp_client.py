"""Thin MCP client: the agent's only view into the building is through these tool calls."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import TextContent


class _ToolCaller:
    def __init__(self, session: ClientSession) -> None:
        self._session = session

    async def call(self, tool: str, **kwargs: Any) -> Any:
        result = await self._session.call_tool(tool, kwargs)

        # Prefer structuredContent: for a tool returning a list, FastMCP emits
        # one text content block *per list item* (so content[0] alone is only
        # ever the first item, silently wrong for multi-item results) and
        # zero blocks for an empty list (content[0] raises IndexError).
        # structuredContent always carries the real, complete return value,
        # wrapped as {"result": ...} when the underlying value isn't itself a
        # JSON object (e.g. a bare list), to satisfy MCP's requirement that
        # structuredContent be an object.
        if result.structuredContent is not None:
            payload = result.structuredContent
            if isinstance(payload, dict) and payload.keys() == {"result"}:
                return payload["result"]
            return payload

        if result.content:
            first = result.content[0]
            if isinstance(first, TextContent):
                return json.loads(first.text)
            raise TypeError(f"Unexpected non-text MCP content block: {type(first).__name__}")

        return None


class BuildingMCPClient:
    """Opens one MCP session per `async with` block and exposes tool calls on it."""

    def __init__(self, url: str) -> None:
        self._url = url

    @asynccontextmanager
    async def session(self) -> AsyncIterator[_ToolCaller]:
        async with (
            streamablehttp_client(self._url) as (read, write, _get_session_id),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            yield _ToolCaller(session)
