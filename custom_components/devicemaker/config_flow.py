"""Configure and reconfigure local virtual devices."""

import re
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    AreaSelector,
    EntitySelector,
    EntitySelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import DOMAIN
from .profiles import PROFILES, inputs, profile_for
from .tuning import initial_options


def source_reference(
    registry: er.EntityRegistry,
    hass: HomeAssistant,
    entity_id: str,
    domain: str,
    device_class: str | None,
) -> str | None:
    """Validate a binding and prefer its rename-safe registry ID."""
    state = hass.states.get(entity_id)
    item = registry.async_get(entity_id)
    actual = state.attributes.get("device_class") if state else None
    if not actual and item:
        actual = item.device_class or item.original_device_class
    if (
        not entity_id.startswith(f"{domain}.")
        or not (state or item)
        or (device_class and actual != device_class)
        or (item and item.platform == DOMAIN)
    ):
        return None
    return item.id if item else entity_id


class DeviceMakerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Keep the profile and device identity stable across source changes."""

    VERSION = 1
    _mode = "wood_stove"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None and user_input["mode"] in PROFILES:
            self._mode = user_input["mode"]
            return await self.async_step_device()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("mode"): SelectSelector(
                        SelectSelectorConfig(
                            options=list(PROFILES), translation_key="mode"
                        )
                    )
                }
            ),
        )

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self._device_form(user_input, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        self._mode = entry.data["profile"]
        return self._device_form(user_input, entry)

    def _device_form(
        self, values: dict[str, Any] | None, entry: ConfigEntry | None
    ) -> ConfigFlowResult:
        registry = er.async_get(self.hass)
        schema: dict = {vol.Required("name"): str}
        schema[vol.Optional("area_id")] = AreaSelector()
        sources = inputs(self._mode)
        stove = self._mode == "wood_stove"
        washer = self._mode == "washing_machine"

        def field_name(key: str) -> str:
            if self._mode == "cooktop" and key == "source":
                return "hood_power"
            if self._mode == "shower" and key == "source":
                return "humidity_source"
            if washer and key == "source":
                return "washer_power"
            return "stove_temperature" if stove and key == "source" else key

        for key, (domain, device_class) in sources.items():
            if key in ("season_source", "outdoor_source", "co_alarm"):
                continue  # Present the optional stove controls after the primary sensors.
            selector = EntitySelectorConfig(domain=domain)
            if key == "fan":
                selector = EntitySelectorConfig(
                    domain=["fan", "switch", "binary_sensor"]
                )
            if device_class:
                selector["device_class"] = device_class
            field = (
                vol.Required
                if key == "source" and not washer and self._mode != "cooktop"
                else vol.Optional
            )
            schema[field(field_name(key))] = EntitySelector(selector)
        if self._mode == "pc":
            schema[vol.Optional("mac_address")] = str
        if self._mode == "wood_stove":
            schema[vol.Optional("room_sources")] = EntitySelector(
                EntitySelectorConfig(
                    domain="sensor", device_class="temperature", multiple=True
                )
            )
            schema[vol.Optional("outdoor_source")] = EntitySelector(
                EntitySelectorConfig(
                    filter=[
                        {"domain": "weather"},
                        {"domain": "sensor", "device_class": "temperature"},
                    ]
                )
            )
            schema[vol.Optional("season_source")] = EntitySelector(
                EntitySelectorConfig(
                    filter={"domain": "sensor", "integration": "season"}
                )
            )
        if "co_alarm" in sources:
            schema[vol.Optional("co_alarm")] = EntitySelector(
                EntitySelectorConfig(domain="binary_sensor")
            )
        defaults: dict[str, Any] = {}
        device = None
        if entry:
            defaults["name"] = entry.title
            if "mac_address" in entry.data:
                defaults["mac_address"] = entry.data["mac_address"]
            device = dr.async_get(self.hass).async_get_device_by_identifier(
                (DOMAIN, entry.entry_id), entry.entry_id
            )
            area_id = device.area_id if device else entry.data.get("area_id")
            if area_id:
                defaults["area_id"] = area_id
            if "room_sources" in entry.data:
                defaults["room_sources"] = [
                    source
                    for ref in entry.data["room_sources"]
                    if (source := er.async_resolve_entity_id(registry, ref))
                ]
            for key in sources:
                if key in entry.data and (
                    source := er.async_resolve_entity_id(registry, entry.data[key])
                ):
                    if (
                        key == "source"
                        and entry.data.get("mode") == "washing_machine_binary"
                    ):
                        defaults["activity_source"] = source
                    else:
                        defaults[field_name(key)] = source

        errors: dict[str, str] = {}
        if values is not None:
            values = dict(values)
            defaults = values
            name = values["name"].strip()
            if not name:
                errors["name"] = "empty_name"
            data: dict[str, Any] = {
                "profile": profile_for(self._mode),
                "mode": self._mode,
            }
            if self._mode == "pc" and (mac := values.get("mac_address", "").strip()):
                mac = dr.format_mac(mac)
                if re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
                    data["mac_address"] = mac
                else:
                    errors["mac_address"] = "invalid_mac"
            if area_id := values.get("area_id"):
                if ar.async_get(self.hass).async_get_area(area_id) is None:
                    errors["area_id"] = "invalid_area"
                else:
                    data["area_id"] = area_id
            for key, (domain, device_class) in sources.items():
                field_key = field_name(key)
                if field_key not in values:
                    continue
                entity_id = values[field_key]
                if key == "fan" and entity_id.split(".", 1)[0] in (
                    "switch",
                    "binary_sensor",
                ):
                    domain = entity_id.split(".", 1)[0]
                if key == "outdoor_source" and entity_id.startswith("weather."):
                    domain, device_class = "weather", None
                reference = source_reference(
                    registry, self.hass, entity_id, domain, device_class
                )
                if reference is None:
                    errors[field_key] = (
                        "invalid_temperature_source"
                        if self._mode == "wood_stove" and key == "source"
                        else "invalid_source"
                    )
                else:
                    data[key] = reference
                if key == "season_source":
                    item = registry.async_get(entity_id)
                    if not item or item.platform != "season":
                        errors[key] = "invalid_source"
            if rooms := values.get("room_sources"):
                refs = [
                    source_reference(registry, self.hass, room, "sensor", "temperature")
                    for room in rooms
                ]
                if (
                    None in refs
                    or data.get("source") in refs
                    or len(set(refs)) != len(refs)
                ):
                    errors["room_sources"] = "invalid_room_sources"
                else:
                    data["room_sources"] = refs
            if self._mode == "cooktop":
                if not errors and not ("source" in data or "direct_power" in data):
                    errors["hood_power"] = "cooktop_source_required"
                elif "source" in data and data["source"] == data.get("direct_power"):
                    errors["direct_power"] = "duplicate_power"
            if washer and "source" not in data:
                if "activity_source" in data:
                    data["mode"] = "washing_machine_binary"
                    data["source"] = data.pop("activity_source")
                elif not errors:
                    errors["washer_power"] = "washer_input_required"
            if "unload_source" in data and data["unload_source"] in (
                data.get("source"),
                data.get("activity_source"),
            ):
                errors["unload_source"] = "invalid_source"
            if not errors:
                options = initial_options(data, entry.options if entry else None)
                if entry:
                    if self._mode == "pc" and any(
                        entry.data.get(key) != data.get(key)
                        for key in ("source", "socket")
                    ):
                        options.pop("auto_socket_off", None)
                    result = self.async_update_reload_and_abort(
                        entry, title=name, data=data, options=options
                    )
                    if device and device.area_id != data.get("area_id"):
                        dr.async_get(self.hass).async_update_device(
                            device.id, area_id=data.get("area_id")
                        )
                    return result
                return self.async_create_entry(title=name, data=data, options=options)
        return self.async_show_form(
            step_id="reconfigure" if entry else "device",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), defaults
            ),
            errors=errors,
        )
