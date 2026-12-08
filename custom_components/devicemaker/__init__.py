"""Local virtual device activity for Home Assistant."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .profiles import LAUNDRY
from .runtime import DeviceRuntime

type DeviceMakerConfigEntry = ConfigEntry[DeviceRuntime]


def platforms(entry: DeviceMakerConfigEntry) -> tuple[Platform, ...]:
    if entry.runtime_data.mode in LAUNDRY:
        return (
            Platform.SENSOR,
            Platform.BINARY_SENSOR,
            Platform.SWITCH,
            Platform.BUTTON,
        )
    return (Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SWITCH)


async def async_setup_entry(hass: HomeAssistant, entry: DeviceMakerConfigEntry) -> None:
    """Set up one virtual device."""
    area_id = entry.data.get("area_id")
    devices = dr.async_get(hass)
    if (
        area_id
        and not devices.async_get_device_by_identifier(
            (DOMAIN, entry.entry_id), entry.entry_id
        )
        and ar.async_get(hass).async_get_area(area_id)
    ):
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=dr.DeviceEntryType.SERVICE,
        )
        devices.async_update_device(device.id, area_id=area_id)
    entry.runtime_data = DeviceRuntime(hass, entry)
    await entry.runtime_data.start()
    await hass.config_entries.async_forward_entry_setups(entry, platforms(entry))


async def async_unload_entry(
    hass: HomeAssistant, entry: DeviceMakerConfigEntry
) -> None:
    """Unload this device's entities and their subscriptions."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, platforms(entry))
    entry.runtime_data.close()
    await entry.runtime_data.store.async_save(dict(entry.runtime_data.stats))


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()
