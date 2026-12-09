"""Manual acknowledgement of a completed laundry load."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DeviceMakerEntity, remove_unused_entities
from .profiles import LAUNDRY
from .tuning import OPTIONAL_GROUPS, reset_groups


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime = entry.runtime_data
    entities: list[DeviceMakerEntity] = [
        ResetLimit(runtime, f"reset_{group}")
        for group in reset_groups(runtime.mode, entry.data, entry.options)
    ]
    if runtime.mode in LAUNDRY:
        entities.append(AcknowledgeUnload(runtime, "acknowledge_unload"))
    remove_unused_entities(runtime, "button", [entity.key for entity in entities])
    async_add_entities(entities)


class ResetLimit(DeviceMakerEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def available(self) -> bool:
        return any(
            key in self.runtime.entry.options
            for key in OPTIONAL_GROUPS[self.key.removeprefix("reset_")]
        )

    async def async_press(self) -> None:
        options = dict(self.runtime.entry.options)
        for key in OPTIONAL_GROUPS[self.key.removeprefix("reset_")]:
            options.pop(key, None)
        self.runtime.apply_options(options)


class AcknowledgeUnload(DeviceMakerEntity, ButtonEntity):
    async def async_press(self) -> None:
        self.runtime.acknowledge_unload()
