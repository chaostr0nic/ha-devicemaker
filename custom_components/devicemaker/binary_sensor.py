"""Activity and ventilation indicators."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DeviceMakerEntity, remove_unused_entities
from .profiles import LAUNDRY


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    keys = ["active"]
    if entry.runtime_data.mode in LAUNDRY:
        keys.append("needs_unloading")
    if entry.data["profile"] == "dishwasher":
        keys.append("drying_phase")
    if entry.data["profile"] == "shower":
        keys.append("ventilation_required")
        if "window" in entry.data or "fan" in entry.data:
            keys += ["ventilation_active", "ventilated"]
    remove_unused_entities(entry.runtime_data, "binary_sensor", keys)
    async_add_entities(Indicator(entry.runtime_data, key) for key in keys)


class Indicator(DeviceMakerEntity, BinarySensorEntity):
    @property
    def available(self) -> bool:
        if self.key == "needs_unloading":
            return True
        if self.key in ("active", "drying_phase", "ventilation_required"):
            if (
                self.key == "drying_phase"
                and "drying_watts" not in self.runtime.entry.options
                and not self.runtime.entry.options.get("eco_pattern")
            ):
                return False
            return self.runtime.available
        return self.runtime.ventilation_active is not None

    @property
    def is_on(self) -> bool | None:
        if self.key == "needs_unloading":
            return self.runtime.stats.get("needs_unloading", False)
        if self.key == "drying_phase":
            return self.runtime.detector.drying
        if self.key == "active":
            if self.runtime.detector.state == "unknown":
                return None
            return self.runtime.detector.state == "active"
        if self.key == "ventilation_active":
            return self.runtime.ventilation_active
        if self.key == "ventilated":
            return self.runtime.ventilated
        return "post_shower_baseline" in self.runtime.stats
