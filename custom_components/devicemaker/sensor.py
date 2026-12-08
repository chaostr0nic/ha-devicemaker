"""Status of a virtual wood stove."""

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DeviceMakerEntity, remove_unused_entities
from .profiles import APPLIANCES
from .runtime import DeviceRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Register one status entity per virtual device."""
    keys = [
        "status",
        "detection_reason",
        "current_runtime",
        "last_runtime",
        "last_start",
        "last_end",
        "total_cycles",
        "total_runtime",
    ]
    if "energy" in entry.data:
        keys.append("last_energy")
    if "drying_duration" in entry.options:
        keys.append("drying_estimated_end")
    if entry.data["profile"] == "shower":
        keys += [
            "humidity",
            "humidity_rate",
            "baseline_humidity",
            "humidity_excess",
            "since_shower",
        ]
        if "temperature" in entry.data:
            keys.append("temperature")
        if "window" in entry.data or "fan" in entry.data:
            keys.append("last_ventilation_duration")
    elif entry.data["profile"] == "wood_stove":
        keys += [
            "burn_history",
            "ceiling_temperature",
            "temperature_rate",
        ]
        if entry.data.get("room_sources"):
            keys.extend(("room_temperature", "temperature_delta"))
    elif entry.data["mode"] != "washing_machine_binary":
        keys.append("power")
    if entry.data["profile"] != "wood_stove":
        keys.append("transition_at")
    remove_unused_entities(entry.runtime_data, "sensor", keys)
    async_add_entities(ActivitySensor(entry.runtime_data, key) for key in keys)


class ActivitySensor(DeviceMakerEntity, SensorEntity):
    def __init__(self, runtime: DeviceRuntime, key: str) -> None:
        super().__init__(runtime, key)
        if key == "status":
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = ["off", "active"]
            if runtime.entry.data["profile"] in APPLIANCES:
                self._attr_options.append("finished")
            elif runtime.mode == "shower":
                self._attr_options.append("drying")
            elif runtime.mode == "wood_stove":
                self._attr_translation_key = "stove_status"
                self._attr_options.append("cooldown")
                if "co_alarm" in runtime.entry.data:
                    self._attr_options.append("co_alarm")
        elif key == "detection_reason":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = [
                "detection_disabled",
                "source_unavailable",
                "outdoor_unavailable",
                "outdoor_cutoff",
                "season_unavailable",
                "season_excluded",
                "co_alarm",
                "alarm_unavailable",
                "waiting_for_trend",
                "below_off_difference",
                "temperature_rising",
                "below_minimum_temperature",
                "above_minimum_temperature",
                "no_heating_trend",
                "temperature_falling",
                "above_burn_difference",
                "cooldown_range",
                "confirming_start",
                "confirming_stop",
                "drying_quiet_time",
                "finished_hold",
                "waiting_for_baseline",
                "shower_confirmed",
                "no_sustained_rise",
                "activity_input_on",
                "activity_input_off",
                "power_cycle_active",
                "no_confirmed_start",
            ]
        elif key in ("ceiling_temperature", "room_temperature"):
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = "°C"
        elif key in ("temperature_delta", "temperature_rate"):
            self._attr_native_unit_of_measurement = (
                "°C" if key == "temperature_delta" else "°C/h"
            )
        elif key in (
            "last_start",
            "last_end",
            "transition_at",
            "burn_history",
            "drying_estimated_end",
        ):
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        elif key in (
            "current_runtime",
            "last_runtime",
            "total_runtime",
            "since_shower",
            "last_ventilation_duration",
        ):
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = "s"
        elif key in (
            "power",
            "humidity",
            "temperature",
            "last_energy",
            "humidity_rate",
            "baseline_humidity",
            "humidity_excess",
        ):
            self._attr_device_class, self._attr_native_unit_of_measurement = {
                "power": (SensorDeviceClass.POWER, "W"),
                "humidity": (SensorDeviceClass.HUMIDITY, "%"),
                "temperature": (SensorDeviceClass.TEMPERATURE, "°C"),
                "last_energy": (SensorDeviceClass.ENERGY, "kWh"),
                "humidity_rate": (None, "%/min"),
                "baseline_humidity": (SensorDeviceClass.HUMIDITY, "%"),
                "humidity_excess": (None, "pp"),
            }[key]
        if key in ("total_cycles", "total_runtime"):
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING

    @property
    def available(self) -> bool:
        if self.key == "status" and "co_alarm" in self.runtime.entry.data:
            alarm = self.runtime.values.get("co_alarm")
            return alarm == 1 or (alarm is not None and self.runtime.available)
        return self.key not in ("status", "current_runtime") or self.runtime.available

    @property
    def extra_state_attributes(self):
        if self.key == "burn_history":
            return {"burns": self.runtime.stats.get("burn_history", [])}
        return None

    @property
    def native_value(self):
        return self.runtime.sensor_value(
            "source" if self.key in ("power", "humidity") else self.key
        )
