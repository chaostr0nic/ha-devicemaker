"""Manual acknowledgement of a completed laundry load."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DeviceMakerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([AcknowledgeUnload(entry.runtime_data, "acknowledge_unload")])


class AcknowledgeUnload(DeviceMakerEntity, ButtonEntity):
    async def async_press(self) -> None:
        self.runtime.acknowledge_unload()
