"""Unit tests for eco_loop.config."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from eco_loop.config import ComfortConstraints, Environment, LogFormat, Settings, get_settings


def test_defaults_load_without_env_file() -> None:
    settings = Settings(_env_file=None)

    assert settings.environment is Environment.DEV
    assert settings.logging.level == "INFO"
    assert settings.logging.format is LogFormat.CONSOLE
    assert settings.energyplus.timestep_minutes == 10
    assert settings.llm.provider == "ollama"
    assert settings.mcp.port == 8765
    assert settings.api.port == 8000
    assert settings.comfort.pmv_min == -0.5
    assert settings.comfort.pmv_max == 0.5


def test_flat_env_var_overrides_top_level_field(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ECO_LOOP_ENVIRONMENT", "prod")

    settings = Settings(_env_file=None)

    assert settings.environment is Environment.PROD


def test_nested_env_var_overrides_sub_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ECO_LOOP_LOGGING__LEVEL", "DEBUG")
    monkeypatch.setenv("ECO_LOOP_LOGGING__FORMAT", "json")
    monkeypatch.setenv("ECO_LOOP_LLM__MODEL", "llama3:8b-instruct")
    monkeypatch.setenv("ECO_LOOP_MCP__PORT", "9999")

    settings = Settings(_env_file=None)

    assert settings.logging.level == "DEBUG"
    assert settings.logging.format is LogFormat.JSON
    assert settings.llm.model == "llama3:8b-instruct"
    assert settings.mcp.port == 9999


def test_unknown_top_level_field_is_rejected_on_direct_construction() -> None:
    # Note: extra="forbid" guards explicit/programmatic construction (e.g. from a
    # config dict). It does NOT reject stray OS environment variables, since
    # pydantic-settings only ever looks up the env vars it expects rather than
    # enumerating the environment - an unmatched ECO_LOOP_* env var is silently
    # ignored by design, not an error.
    with pytest.raises(ValidationError):
        Settings(_env_file=None, totally_unknown_field="x")  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"pmv_min": 0.5, "pmv_max": 0.5},
        {"pmv_min": 1.0, "pmv_max": -1.0},
    ],
)
def test_comfort_constraints_reject_inverted_pmv_bounds(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValidationError, match="pmv_min"):
        ComfortConstraints(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"zone_temp_min_c": 26.0, "zone_temp_max_c": 26.0},
        {"zone_temp_min_c": 30.0, "zone_temp_max_c": 20.0},
    ],
)
def test_comfort_constraints_reject_inverted_temp_bounds(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValidationError, match="zone_temp_min_c"):
        ComfortConstraints(**kwargs)


def test_get_settings_returns_fresh_instance_reflecting_current_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ECO_LOOP_LLM__MODEL", raising=False)
    first = get_settings()
    assert first.llm.model == "llama3.2:latest"

    monkeypatch.setenv("ECO_LOOP_LLM__MODEL", "mistral:7b-instruct")
    second = get_settings()

    assert second.llm.model == "mistral:7b-instruct"
    assert first.llm.model == "llama3.2:latest"  # earlier instance is untouched


def test_comfort_constraints_accept_valid_bounds() -> None:
    constraints = ComfortConstraints(
        pmv_min=-0.4, pmv_max=0.4, zone_temp_min_c=21.0, zone_temp_max_c=25.0
    )

    assert constraints.pmv_min < constraints.pmv_max
    assert constraints.zone_temp_min_c < constraints.zone_temp_max_c
