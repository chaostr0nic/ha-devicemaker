"""Local virtual device activity for Home Assistant."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .runtime import DeviceRuntime
from .tuning import initial_options

type DeviceMakerConfigEntry = ConfigEntry[DeviceRuntime]


PLATFORMS = (
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.BUTTON,
    Platform.NUMBER,
)


async def async_setup_entry(hass: HomeAssistant, entry: DeviceMakerConfigEntry) -> None:
    """Set up one virtual device."""
    area_id = entry.data.get("area_id")
    devices = dr.async_get(hass)
    identifier = (DOMAIN, entry.entry_id)
    integration = await async_get_integration(hass, DOMAIN)
    labels = await async_get_translations(
        hass, hass.config.language, "selector", [DOMAIN]
    )
    profile = entry.data["profile"]
    is_new = devices.async_get_device_by_identifier(identifier, entry.entry_id) is None
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={identifier},
        name=entry.title,
        entry_type=dr.DeviceEntryType.SERVICE,
        manufacturer="DeviceMaker",
        model=labels.get(
            f"component.{DOMAIN}.selector.mode.options.{profile}", profile
        ),
        sw_version=integration.manifest["version"],
    )
    if is_new and area_id and ar.async_get(hass).async_get_area(area_id):
        devices.async_update_device(device.id, area_id=area_id)
    if profile == "pc":
        connections = {
            (kind, value)
            for kind, value in device.connections
            if kind != dr.CONNECTION_NETWORK_MAC
        }
        if mac := entry.data.get("mac_address"):
            connections.add((dr.CONNECTION_NETWORK_MAC, mac))
        if connections != device.connections:
            devices.async_update_device(device.id, new_connections=connections)
    if "max_age" in entry.options or (
        entry.data["profile"] == "cooktop" and "hood_run_delay" not in entry.options
    ):
        hass.config_entries.async_update_entry(
            entry, options=initial_options(entry.data, entry.options)
        )
    entry.runtime_data = DeviceRuntime(hass, entry, device.created_at)
    await entry.runtime_data.start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(
    hass: HomeAssistant, entry: DeviceMakerConfigEntry
) -> None:
    """Unload this device's entities and their subscriptions."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
    entry.runtime_data.close()
    await entry.runtime_data.store.async_save(dict(entry.runtime_data.stats))


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()
