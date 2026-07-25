"""The set of shared objects every subsystem (API routes, MCP tools, LLM agent) depends on."""

from __future__ import annotations

from dataclasses import dataclass

from eco_loop.agent.agent import BuildingAgent
from eco_loop.config import Settings
from eco_loop.orchestration.registry import RunRegistry
from eco_loop.telemetry.store import TelemetryStore


@dataclass
class AppContext:
    settings: Settings
    telemetry: TelemetryStore
    registry: RunRegistry
    agent: BuildingAgent

    @classmethod
    def build(cls, settings: Settings) -> AppContext:
        return cls(
            settings=settings,
            telemetry=TelemetryStore(settings.telemetry),
            registry=RunRegistry(settings.comfort),
            agent=BuildingAgent(settings.mcp, settings.llm, settings.comfort),
        )

    def close(self) -> None:
        self.telemetry.close()
