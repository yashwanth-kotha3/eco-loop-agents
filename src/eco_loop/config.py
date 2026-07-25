"""Central application configuration for the Eco-Loop building agent.

All settings are loaded from environment variables (and an optional `.env`
file) via pydantic-settings. Every setting is namespaced under the
``ECO_LOOP_`` prefix; nested groups use a double-underscore delimiter, e.g.::

    ECO_LOOP_ENERGYPLUS__IDF_PATH=models/baseline.idf
    ECO_LOOP_LLM__MODEL=llama3.2:latest
    ECO_LOOP_COMFORT__PMV_MAX=0.5

Downstream modules must obtain configuration exclusively through
:func:`get_settings` rather than reading environment variables directly, so
behavior stays centrally auditable and testable.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(str, Enum):
    """Deployment environment, used to gate verbose/dangerous behavior."""

    DEV = "dev"
    STAGING = "staging"
    PROD = "prod"


class LogFormat(str, Enum):
    """Supported log rendering formats."""

    CONSOLE = "console"
    JSON = "json"


class LoggingSettings(BaseModel):
    """Controls for the application-wide logging setup."""

    level: str = Field(default="INFO", description="Root log level.")
    format: LogFormat = Field(default=LogFormat.CONSOLE, description="Log rendering format.")
    log_dir: Path = Field(default=Path("logs"), description="Directory for rotating log files.")
    max_bytes: int = Field(default=10_000_000, gt=0, description="Rotate a log file past this size.")
    backup_count: int = Field(default=5, ge=0, description="Number of rotated log files to keep.")


class EnergyPlusSettings(BaseModel):
    """Everything the EnergyPlus integration layer needs to launch a run."""

    install_dir: Path = Field(
        default=Path("/usr/local/EnergyPlus-24-1-0"),
        description="EnergyPlus installation directory containing the pyenergyplus package.",
    )
    idf_path: Path = Field(
        default=Path("models/baseline.idf"),
        description="Path to the baseline building Input Data File.",
    )
    weather_file: Path = Field(
        default=Path("models/weather.epw"),
        description="EnergyPlus weather (.epw) file for the simulation run.",
    )
    output_dir: Path = Field(
        default=Path("runs"),
        description="Directory EnergyPlus writes simulation outputs to.",
    )
    timestep_minutes: int = Field(
        default=10, ge=1, le=60, description="Simulation timestep in minutes."
    )


class LLMSettings(BaseModel):
    """Connection and cadence settings for the open-source reasoning LLM."""

    provider: str = Field(default="ollama", description="LLM serving backend identifier.")
    base_url: str = Field(
        default="http://localhost:11434", description="OpenAI-compatible base URL."
    )
    model: str = Field(default="llama3.2:latest", description="Model name/tag to invoke.")
    reasoning_interval_minutes: int = Field(
        default=60,
        ge=1,
        description=(
            "Simulated-time cadence at which the LLM is invoked to reason and issue new "
            "setpoints. Deliberately decoupled from the much finer simulation timestep, "
            "since an LLM call is too slow/costly to run every timestep."
        ),
    )
    request_timeout_seconds: float = Field(
        default=60.0, gt=0, description="Generous headroom for CPU contention with the running simulation."
    )


class TelemetrySettings(BaseModel):
    """Storage for per-timestep sensor/meter/actuator telemetry."""

    db_path: Path = Field(default=Path("runs/telemetry.db"), description="SQLite telemetry store.")
    in_memory_maxlen: int = Field(
        default=2000, ge=1, description="Most recent readings kept in memory per run for fast reads."
    )


class MCPSettings(BaseModel):
    """Bind address for the MCP server exposing building tools to the LLM."""

    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8765, ge=1, le=65535)
    api_base_url: str = Field(
        default="http://localhost:8000",
        description="Where the MCP tool adapter reaches the FastAPI backend it wraps.",
    )
    client_url: str = Field(
        default="http://localhost:8765/mcp",
        description="Where MCP clients (the LLM agent) reach this server. Distinct from host/port "
        "above, which is a bind address (e.g. 0.0.0.0) and not necessarily connectable.",
    )


class APISettings(BaseModel):
    """Bind address for the FastAPI orchestration/telemetry service."""

    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000, ge=1, le=65535)


class DashboardSettings(BaseModel):
    """Where the Streamlit dashboard reaches the FastAPI backend, and refresh cadence."""

    api_base_url: str = Field(default="http://localhost:8000")
    refresh_seconds: int = Field(default=5, ge=1)


class ComfortConstraints(BaseModel):
    """Hard occupant-comfort bounds the controller must never let the LLM violate."""

    pmv_min: float = Field(default=-0.5, description="Minimum acceptable Predicted Mean Vote.")
    pmv_max: float = Field(default=0.5, description="Maximum acceptable Predicted Mean Vote.")
    zone_temp_min_c: float = Field(default=20.0, description="Hard floor on zone air temperature.")
    zone_temp_max_c: float = Field(default=26.0, description="Hard ceiling on zone air temperature.")

    @model_validator(mode="after")
    def _bounds_are_ordered(self) -> ComfortConstraints:
        if self.pmv_min >= self.pmv_max:
            raise ValueError(f"comfort.pmv_min ({self.pmv_min}) must be < comfort.pmv_max ({self.pmv_max})")
        if self.zone_temp_min_c >= self.zone_temp_max_c:
            raise ValueError(
                f"comfort.zone_temp_min_c ({self.zone_temp_min_c}) must be < "
                f"comfort.zone_temp_max_c ({self.zone_temp_max_c})"
            )
        return self


class Settings(BaseSettings):
    """Root settings object composed of nested, domain-scoped settings groups.

    Note on ``extra="forbid"``: this guards explicit/programmatic construction
    (e.g. ``Settings(**config_dict)``). It does not reject stray OS environment
    variables under the ``ECO_LOOP_`` prefix - pydantic-settings only looks up
    the env vars it expects rather than enumerating the environment, so a
    misspelled ``ECO_LOOP_...`` env var is silently ignored rather than raising.
    Validate configuration in CI via a dict-based construction path if that
    class of typo needs to be caught automatically.
    """

    model_config = SettingsConfigDict(
        env_prefix="ECO_LOOP_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="forbid",
    )

    environment: Environment = Field(default=Environment.DEV)

    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    energyplus: EnergyPlusSettings = Field(default_factory=EnergyPlusSettings)
    telemetry: TelemetrySettings = Field(default_factory=TelemetrySettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    mcp: MCPSettings = Field(default_factory=MCPSettings)
    api: APISettings = Field(default_factory=APISettings)
    dashboard: DashboardSettings = Field(default_factory=DashboardSettings)
    comfort: ComfortConstraints = Field(default_factory=ComfortConstraints)


def get_settings() -> Settings:
    """Load and return a fresh :class:`Settings` instance.

    Intentionally not cached (e.g. via ``lru_cache``) at module scope: tests
    and multi-config tooling need to freely vary environment variables
    between calls without stale settings leaking across calls.
    """
    return Settings()
