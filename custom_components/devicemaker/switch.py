"""Local detection enable switch."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DeviceMakerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([DetectionSwitch(entry.runtime_data, "enabled")])


class DetectionSwitch(DeviceMakerEntity, SwitchEntity):
    @property
    def is_on(self) -> bool:
        return self.runtime.stats["enabled"]

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.runtime.enable(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.runtime.enable(False)
