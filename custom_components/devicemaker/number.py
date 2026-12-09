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
    "start_watts": ("W", 0.01, 100000, 0.01),
    "stop_watts": ("W", 0, 100000, 0.01),
    "drying_watts": ("W", 0, 100000, 0.01),
    "light_min_watts": ("W", 0, 100000, 0.01),
    "light_max_watts": ("W", 0, 100000, 0.01),
    "outdoor_cutoff": ("°C", -100, 100, 0.1),
    "minimum_temperature": ("°C", -100, 1000, 0.1),
    "off_delta": ("°C", 0, 1000, 0.01),
    "burn_delta": ("°C", 0, 1000, 0.01),
    "burn_rate": ("°C/h", 0.01, 1000, 0.01),
    "cool_rate": ("°C/h", -1000, -0.01, 0.01),
    "rise_rate": ("pp/min", 0.01, 100, 0.01),
    "end_rate": ("pp/min", -100, 100, 0.01),
    "dry_margin": ("pp", 0, 100, 0.01),
}
POSITIVE_SECONDS = {
    "trend_seconds",
    "baseline_seconds",
    "max_age",
    "drying_delay",
    "drying_duration",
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
    _attr_mode = NumberMode.BOX

    def __init__(self, runtime: DeviceRuntime, key: str) -> None:
        super().__init__(runtime, key)
        self._default = initial_options(runtime.entry.data, None).get(key)
        unit, low, high, step = RANGES.get(
            key, ("s", 0.01 if key in POSITIVE_SECONDS else 0, 31536000, 0.01)
        )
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
