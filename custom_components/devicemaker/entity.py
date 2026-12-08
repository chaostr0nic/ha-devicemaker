"""Registry identity and event-driven updates for detector-backed entities."""

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .runtime import DeviceRuntime


def remove_unused_entities(
    runtime: DeviceRuntime, domain: str, keys: list[str]
) -> None:
    """Drop optional entities whose inputs were removed during reconfiguration."""
    registry = er.async_get(runtime.hass)
    expected = {f"{runtime.entry.entry_id}_{key}" for key in keys}
    for item in er.async_entries_for_config_entry(registry, runtime.entry.entry_id):
        if item.domain == domain and item.unique_id not in expected:
            registry.async_remove(item.entity_id)


class DeviceMakerEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, runtime: DeviceRuntime, key: str) -> None:
        self.runtime = runtime
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{runtime.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, runtime.entry.entry_id)},
            name=runtime.entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self.runtime.signal, self.async_write_ha_state
            )
        )
