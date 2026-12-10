"""Editable detection thresholds and timing on the virtual device."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .entity import DeviceMakerEntity, remove_unused_entities
from .runtime import DeviceRuntime
from .tuning import initial_options, number_keys, updated_limits

# Unit, minimum, maximum and input increment. Retain the range of saved
# values from the original unrestricted setup form.
RANGES = {
    "eco_final_watts": ("W", 3, 20, 0.5),
    "socket_cutoff": ("W", 0.1, 20, 0.1),
    "hood_light_watts": ("W", 0.1, 150, 0.1),
    "hood_speed_1": ("W", 1, 400, 0.5),
    "hood_speed_2": ("W", 1, 400, 0.5),
    "hood_speed_3": ("W", 1, 400, 0.5),
    "hood_settle": ("s", 0, 60, 1),
    "hood_run_delay": ("s", 0, 600, 1),
    "start_watts": ("W", 0.5, 250, 0.5),
    "stop_watts": ("W", 0, 100, 0.5),
    "drying_watts": ("W", 0, 100, 0.5),
    "light_min_watts": ("W", 0, 150, 0.5),
    "light_max_watts": ("W", 0, 150, 0.5),
    "outdoor_cutoff": ("°C", -20, 40, 0.5),
    "minimum_temperature": ("°C", 0, 100, 0.5),
    "off_delta": ("°C", 0, 25, 0.1),
    "burn_delta": ("°C", 0, 25, 0.1),
    "burn_rate": ("°C/h", 0.1, 25, 0.1),
    "cool_rate": ("°C/h", -25, -0.1, 0.1),
    "rise_rate": ("%/min", 0.1, 10, 0.1),
    "end_rate": ("%/min", -10, 10, 0.1),
    "dry_margin": ("%", 0, 20, 0.1),
    "trend_seconds": ("s", 5, 1800, 5),
    "baseline_seconds": ("s", 5, 3600, 5),
    "start_delay": ("s", 0, 600, 1),
    "stop_delay": ("s", 0, 1800, 1),
    "finished_hold": ("s", 0, 1800, 5),
    "drying_start_delay": ("s", 0, 1800, 5),
    "drying_delay": ("s", 5, 3600, 5),
    "drying_duration": ("s", 5, 7200, 5),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    keys = number_keys(entry.data, entry.options)
    remove_unused_entities(entry.runtime_data, "number", keys)
    async_add_entities(TuningNumber(entry.runtime_data, key) for key in keys)


class TuningNumber(DeviceMakerEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER

    def __init__(self, runtime: DeviceRuntime, key: str) -> None:
        super().__init__(runtime, key)
        self._default = initial_options(runtime.entry.data, None).get(key)
        if key in ("drying_watts", "drying_start_delay"):
            self._default = None  # These defaults are applied only at creation.
        unit, low, high, step = RANGES[key]
        self._attr_icon = {
            "W": "mdi:flash",
            "s": "mdi:timer-outline",
            "°C": "mdi:thermometer",
            "°C/h": "mdi:thermometer-lines",
            "%/min": "mdi:water-percent",
            "%": "mdi:water-percent",
        }[unit]
        value = self.native_value
        self._attr_native_unit_of_measurement = unit
        self._attr_native_min_value = low if value is None else min(low, value)
        self._attr_native_max_value = high if value is None else max(high, value)
        self._attr_native_step = step

    @property
    def native_value(self) -> float | None:
        return self.runtime.entry.options.get(self.key, self._default)

    async def async_set_native_value(self, value: float) -> None:
        try:
            if not self.native_min_value <= value <= self.native_max_value:
                raise ValueError("invalid_setting")
            options = initial_options(
                self.runtime.entry.data, self.runtime.entry.options
            )
            updated = updated_limits(options, self.key, value)
        except ValueError as exc:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key=str(exc)
            ) from exc
        self.runtime.apply_options(updated)
