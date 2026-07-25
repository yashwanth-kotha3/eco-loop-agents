"""Runs an EnergyPlus simulation with a live, in-process sensor/actuator callback loop.

This is the "Forward Injection" mechanism the hackathon brief requires: a
Python callback fires every simulation timestep, reads live sensor data, and
may write actuator values back into the *same active* EnergyPlus run before
its HVAC managers execute that timestep - not a batch run/stop/edit/rerun.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from eco_loop.config import EnergyPlusSettings
from eco_loop.energyplus.api_loader import load_energyplus_api
from eco_loop.energyplus.points import (
    ACTUATOR_POINTS,
    METER_POINTS,
    VARIABLE_POINTS,
    ControlAction,
    SensorReading,
)
from eco_loop.energyplus.weather import get_outdoor_temp_forecast

logger = logging.getLogger(__name__)

TimestepCallback = Callable[[SensorReading], "ControlAction | None"]


class EnergyPlusRunner:
    """Runs one IDF to completion, invoking `on_timestep` every simulation timestep."""

    def __init__(
        self,
        settings: EnergyPlusSettings,
        on_timestep: TimestepCallback,
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        self._settings = settings
        self._on_timestep = on_timestep
        self._should_stop = should_stop
        self._api = load_energyplus_api(settings.install_dir)
        self._state = self._api.state_manager.new_state()
        self._handles_ready = False
        self._variable_handles: dict[str, int] = {}
        self._meter_handles: dict[str, int] = {}
        self._actuator_handles: dict[str, int] = {}

        # Must be requested before the run starts, so EnergyPlus tracks them
        # even though they're not declared as Output:Variable in the IDF.
        for point in VARIABLE_POINTS:
            self._api.exchange.request_variable(self._state, point.variable_name, point.key)

    def run(self) -> int:
        """Run the configured IDF to completion. Returns the EnergyPlus exit code."""
        self._settings.output_dir.mkdir(parents=True, exist_ok=True)

        self._api.runtime.callback_after_predictor_before_hvac_managers(
            self._state, self._on_energyplus_timestep
        )

        argv = [
            "-w",
            str(self._settings.weather_file),
            "-d",
            str(self._settings.output_dir),
            str(self._settings.idf_path),
        ]
        logger.info("starting EnergyPlus run", extra={"idf": str(self._settings.idf_path)})
        try:
            exit_code = self._api.runtime.run_energyplus(self._state, argv)
        finally:
            self._api.state_manager.delete_state(self._state)
        logger.info("EnergyPlus run finished", extra={"exit_code": exit_code})
        return int(exit_code)  # pyenergyplus has no type stubs; exit_code is Any to mypy

    def _ensure_handles(self) -> None:
        if self._handles_ready:
            return
        if not self._api.exchange.api_data_fully_ready(self._state):
            return

        for variable_point in VARIABLE_POINTS:
            self._variable_handles[variable_point.label] = self._api.exchange.get_variable_handle(
                self._state, variable_point.variable_name, variable_point.key
            )
        for meter_point in METER_POINTS:
            self._meter_handles[meter_point.label] = self._api.exchange.get_meter_handle(
                self._state, meter_point.meter_name
            )
        for actuator_point in ACTUATOR_POINTS:
            self._actuator_handles[actuator_point.label] = self._api.exchange.get_actuator_handle(
                self._state, actuator_point.component_type, actuator_point.control_type, actuator_point.key
            )

        missing = [
            label
            for mapping in (self._variable_handles, self._meter_handles, self._actuator_handles)
            for label, handle in mapping.items()
            if handle == -1
        ]
        if missing and self._api.exchange.warmup_flag(self._state):
            # Some handles (meters in particular) aren't resolvable on the very
            # first callback even once api_data_fully_ready() is true. Retry on
            # a later warmup timestep instead of latching a permanently-invalid
            # handle - but only while still in warmup, so a genuinely-wrong
            # point name (e.g. a typo'd meter) can't stall every timestep of
            # the actual simulation.
            logger.warning("EnergyPlus handles not all resolved yet, will retry", extra={"missing": missing})
            return
        if missing:
            logger.error("EnergyPlus handles permanently unresolved after warmup", extra={"missing": missing})

        self._handles_ready = True

    def _on_energyplus_timestep(self, _state: object) -> None:
        self._ensure_handles()
        if not self._handles_ready or self._api.exchange.warmup_flag(self._state):
            return

        reading = SensorReading(
            sim_time_hours=self._api.exchange.current_sim_time(self._state),
            zone_air_temp_c=self._api.exchange.get_variable_value(
                self._state, self._variable_handles["zone_air_temp_c"]
            ),
            zone_pmv=self._api.exchange.get_variable_value(
                self._state, self._variable_handles["zone_pmv"]
            ),
            outdoor_air_temp_c=self._api.exchange.get_variable_value(
                self._state, self._variable_handles["outdoor_air_temp_c"]
            ),
            electricity_facility_j=self._api.exchange.get_meter_value(
                self._state, self._meter_handles["electricity_facility_j"]
            ),
            district_heating_facility_j=self._api.exchange.get_meter_value(
                self._state, self._meter_handles["district_heating_facility_j"]
            ),
            district_cooling_facility_j=self._api.exchange.get_meter_value(
                self._state, self._meter_handles["district_cooling_facility_j"]
            ),
            current_heating_setpoint_c=self._api.exchange.get_actuator_value(
                self._state, self._actuator_handles["heating_setpoint_c"]
            ),
            current_cooling_setpoint_c=self._api.exchange.get_actuator_value(
                self._state, self._actuator_handles["cooling_setpoint_c"]
            ),
            outdoor_temp_forecast_c=get_outdoor_temp_forecast(self._api, self._state),
        )

        try:
            action = self._on_timestep(reading)
        except Exception:
            logger.exception("on_timestep callback raised; skipping control action this step")
            action = None

        if action is not None:
            if action.heating_setpoint_c is not None:
                self._api.exchange.set_actuator_value(
                    self._state,
                    self._actuator_handles["heating_setpoint_c"],
                    action.heating_setpoint_c,
                )
            if action.cooling_setpoint_c is not None:
                self._api.exchange.set_actuator_value(
                    self._state,
                    self._actuator_handles["cooling_setpoint_c"],
                    action.cooling_setpoint_c,
                )

        if self._should_stop is not None and self._should_stop():
            logger.info("stop requested; ending simulation early", extra={"sim_time_hours": reading.sim_time_hours})
            self._api.runtime.stop_simulation(self._state)
