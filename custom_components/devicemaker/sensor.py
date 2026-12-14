"""Status of a virtual wood stove."""

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DeviceMakerEntity, remove_unused_entities
from .hood import LEVELS
from .profiles import APPLIANCES
from .runtime import DeviceRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Register one status entity per virtual device."""
    keys = [
        "added_at",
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
        if entry.data["profile"] == "pc":
            keys.append("energy")
    if entry.data["profile"] == "dishwasher":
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
    elif entry.data["profile"] == "cooktop":
        if "source" in entry.data:
            keys.extend(("power", "hood_status"))
        if "direct_power" in entry.data:
            keys.append("direct_power")
    elif entry.data["mode"] != "washing_machine_binary":
        keys.append("power")
    if entry.data["profile"] not in ("wood_stove", "pc", "cooktop"):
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
                if runtime.mode == "dishwasher":
                    self._attr_translation_key = "dishwasher_status"
                    self._attr_options.append("drying")
            elif runtime.mode == "shower":
                self._attr_options.append("drying")
            elif runtime.mode == "wood_stove":
                self._attr_translation_key = "stove_status"
                self._attr_options.append("cooldown")
                if "co_alarm" in runtime.entry.data:
                    self._attr_options.append("co_alarm")
        elif key == "hood_status":
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = list(LEVELS)
        elif key == "detection_reason":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = [
                "detection_disabled",
                "source_unavailable",
                "holding_stove_state",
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
                "confirming_hood_level",
                "confirming_stop",
                "drying_quiet_time",
                "waiting_for_final_pulse",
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
            "added_at",
            "last_start",
            "last_end",
            "transition_at",
            "drying_estimated_end",
        ):
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
            if key in ("added_at", "transition_at"):
                self._attr_entity_category = EntityCategory.DIAGNOSTIC
        elif key == "burn_history":
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = ["empty", "completed", "interrupted"]
        elif key in (
            "current_runtime",
            "last_runtime",
            "total_runtime",
            "since_shower",
            "last_ventilation_duration",
        ):
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = "s"
            self._attr_suggested_unit_of_measurement = "min"
            if (
                key in ("total_runtime", "since_shower")
                or (
                    key == "last_runtime"
                    and runtime.entry.data["profile"]
                    in ("washing_machine", "dishwasher", "pc")
                )
                or (key == "current_runtime" and runtime.mode in ("pc", "wood_stove"))
            ):
                self._attr_suggested_unit_of_measurement = "h"
            elif key == "last_ventilation_duration":
                self._attr_suggested_unit_of_measurement = "s"
        elif key in (
            "power",
            "direct_power",
            "humidity",
            "temperature",
            "last_energy",
            "energy",
            "humidity_rate",
            "baseline_humidity",
            "humidity_excess",
        ):
            self._attr_device_class, self._attr_native_unit_of_measurement = {
                "power": (SensorDeviceClass.POWER, "W"),
                "direct_power": (SensorDeviceClass.POWER, "W"),
                "humidity": (SensorDeviceClass.HUMIDITY, "%"),
                "temperature": (SensorDeviceClass.TEMPERATURE, "°C"),
                "last_energy": (SensorDeviceClass.ENERGY, "kWh"),
                "energy": (SensorDeviceClass.ENERGY, "kWh"),
                "humidity_rate": (None, "%/min"),
                "baseline_humidity": (SensorDeviceClass.HUMIDITY, "%"),
                "humidity_excess": (None, "%"),
            }[key]
        if key == "power" and runtime.mode == "cooktop":
            self._attr_translation_key = "hood_power"
        if key in ("energy", "total_cycles", "total_runtime"):
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        if self.native_unit_of_measurement is not None:
            self._attr_suggested_display_precision = 2

    async def async_prepare_to_add_to_hass(self) -> None:
        # HA initializes suggested units only for new entities. Apply the same
        # defaults to existing registrations, leaving explicit user options alone.
        if self.device_class == SensorDeviceClass.DURATION:
            registry = er.async_get(self.hass)
            entity_id = registry.async_get_entity_id(
                "sensor", self.platform.platform_name, self.unique_id
            )
            existing = registry.async_get(entity_id) if entity_id else None
            if existing:
                for domain, options in (
                    self.get_initial_entity_options() or {}
                ).items():
                    if existing.options.get(domain) != options:
                        registry.async_update_entity_options(
                            existing.entity_id, domain, options
                        )
        await super().async_prepare_to_add_to_hass()

    @property
    def available(self) -> bool:
        if self.key == "energy":
            return self.runtime.values.get("energy") is not None
        if self.key == "hood_status":
            return (
                bool(self.runtime.stats["enabled"])
                and self.runtime.values.get("source") is not None
            )
        if self.key == "drying_estimated_end":
            return "drying_duration" in self.runtime.entry.options
        if self.key == "status" and "co_alarm" in self.runtime.entry.data:
            alarm = self.runtime.values.get("co_alarm")
            return alarm == 1 or (alarm is not None and self.runtime.available)
        return self.key not in ("status", "current_runtime") or self.runtime.available

    @property
    def extra_state_attributes(self):
        if self.key == "burn_history":
            return {"burns": self.runtime.stats.get("burn_history", [])}
        if self.key == "detection_reason" and self.runtime.mode == "wood_stove":
            return {
                "missing_inputs": self.runtime.missing_stove_inputs,
                "idle_observed": self.runtime.observed_idle,
                "tracking_burn": self.runtime.burn_began is not None,
            }
        if self.key == "humidity_rate":
            return {"samples_in_window": len(self.runtime.detector.samples)}
        return None

    @property
    def native_value(self):
        return self.runtime.sensor_value(
            "source" if self.key in ("power", "humidity") else self.key
        )
