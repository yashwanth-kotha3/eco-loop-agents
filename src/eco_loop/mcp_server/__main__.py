"""Entrypoint: `python -m eco_loop.mcp_server` starts the MCP tool server."""

from __future__ import annotations

from eco_loop.config import get_settings
from eco_loop.logging_config import setup_logging
from eco_loop.mcp_server.server import build_mcp_server


def main() -> None:
    settings = get_settings()
    setup_logging(settings.logging)
    mcp = build_mcp_server(settings.mcp)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
