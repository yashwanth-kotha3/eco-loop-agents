"""Wraps an EnergyPlusRunner timestep callback so every reading/action is recorded."""

from __future__ import annotations

from eco_loop.energyplus.points import ControlAction, SensorReading
from eco_loop.energyplus.runner import TimestepCallback
from eco_loop.telemetry.store import TelemetryStore


def with_telemetry(store: TelemetryStore, run_id: str, inner: TimestepCallback) -> TimestepCallback:
    """Return a callback that records telemetry around `inner`'s decision.

    Keeps telemetry capture decoupled from control logic - Module 6's LLM
    controller and any simpler baseline policy both get recorded the same way.
    """

    def _callback(reading: SensorReading) -> ControlAction | None:
        action = inner(reading)
        store.record(run_id, reading, action)
        return action

    return _callback
