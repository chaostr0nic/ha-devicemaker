"""Configure and reconfigure local virtual devices."""

from datetime import timedelta
from math import isfinite
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import section
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    AreaSelector,
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import DOMAIN
from .profiles import PROFILES, inputs, profile_for, settings
from .stove import SEASONS, STOVE_THRESHOLDS

NUMBER = NumberSelector(NumberSelectorConfig(mode=NumberSelectorMode.BOX, step="any"))
PROFILE_DEFAULTS = {
    "shower": {
        "rise_rate": 2,
        "trend_seconds": 180,
        "start_delay": 30,
        "end_rate": 0,
        "stop_delay": 60,
        "dry_margin": 3,
    },
    "dryer": {
        "start_watts": 20,
        "start_delay": 30,
        "stop_watts": 5,
        "stop_delay": 300,
        "finished_hold": 300,
    },
    "washing_machine": {
        "start_watts": 10,
        "start_delay": 0,
        "stop_watts": 5,
        "stop_delay": 120,
        "finished_hold": 300,
    },
    "cooktop": {
        "start_watts": 20,
        "start_delay": 300,
        "stop_watts": 5,
        "stop_delay": 10,
    },
    "dishwasher": {
        "start_watts": 10,
        "start_delay": 30,
        "stop_watts": 1,
        "stop_delay": 120,
        "finished_hold": 300,
    },
}

FORM_SECTIONS = {
    "stove_limits": (
        "minimum_temperature",
        "off_delta",
        "burn_rate",
        "cool_rate",
        "burn_delta",
    ),
    "stove_season": (
        "outdoor_source",
        "outdoor_cutoff",
        "season_source",
        "allowed_seasons",
    ),
    "humidity_limits": (
        "trend_seconds",
        "rise_rate",
        "end_rate",
        "dry_margin",
        "baseline_seconds",
    ),
    "power_limits": ("start_watts", "stop_watts"),
    "timing": ("start_delay", "stop_delay", "finished_hold"),
    "drying_limits": (
        "wait_for_drying",
        "drying_delay",
        "drying_watts",
        "drying_start_delay",
        "drying_duration",
    ),
    "hood_light": ("light_min_watts", "light_max_watts"),
}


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


TIME_SETTINGS = {
    "start_delay",
    "stop_delay",
    "finished_hold",
    "max_age",
    "trend_seconds",
    "drying_delay",
    "drying_start_delay",
    "drying_duration",
    "baseline_seconds",
}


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
            if self._mode == "shower" and key == "source":
                return "humidity_source"
            if washer and key == "source":
                return "washer_power"
            return "stove_temperature" if stove and key == "source" else key

        for key, (domain, device_class) in sources.items():
            if key in ("season_source", "outdoor_source", "co_alarm"):
                continue  # Present the optional stove controls after the thresholds.
            selector = EntitySelectorConfig(domain=domain)
            if key == "fan":
                selector = EntitySelectorConfig(
                    domain=["fan", "switch", "binary_sensor"]
                )
            if device_class:
                selector["device_class"] = device_class
            field = vol.Required if key == "source" and not washer else vol.Optional
            schema[field(field_name(key))] = EntitySelector(selector)
        preset = PROFILE_DEFAULTS.get(self._mode, {})
        for key in settings(self._mode):
            field = vol.Required(key)
            if key in preset:
                default = entry.options.get(key, preset[key]) if entry else preset[key]
                field = vol.Required(key, default=default)
            schema[field] = NUMBER
        if self._mode == "dishwasher":
            # Preserve the normal stop delay for entries created before this option.
            drying_enabled = (
                entry.options.get("wait_for_drying", False) if entry else True
            )
            drying_delay = entry.options.get("drying_delay", 600) if entry else 600
            schema[vol.Required("wait_for_drying", default=drying_enabled)] = (
                BooleanSelector()
            )
            schema[vol.Required("drying_delay", default=drying_delay)] = NUMBER
            schema[vol.Optional("drying_watts")] = NUMBER
            schema[vol.Optional("drying_start_delay")] = NUMBER
            schema[vol.Optional("drying_duration")] = NUMBER
        if self._mode == "shower":
            schema[vol.Optional("baseline_seconds")] = NUMBER
        if self._mode == "cooktop":
            schema[vol.Optional("light_min_watts")] = NUMBER
            schema[vol.Optional("light_max_watts")] = NUMBER
        if self._mode == "wood_stove":
            schema[vol.Optional("room_sources")] = EntitySelector(
                EntitySelectorConfig(
                    domain="sensor", device_class="temperature", multiple=True
                )
            )
            schema[vol.Optional("minimum_temperature")] = NUMBER
            for key, default in STOVE_THRESHOLDS.items():
                schema[
                    vol.Required(
                        key,
                        default=entry.options.get(key, default) if entry else default,
                    )
                ] = NUMBER
            schema[vol.Optional("outdoor_source")] = EntitySelector(
                EntitySelectorConfig(
                    filter=[
                        {"domain": "weather"},
                        {"domain": "sensor", "device_class": "temperature"},
                    ]
                )
            )
            schema[vol.Optional("outdoor_cutoff")] = NUMBER
            schema[vol.Optional("season_source")] = EntitySelector(
                EntitySelectorConfig(
                    filter={"domain": "sensor", "integration": "season"}
                )
            )
            seasons = (
                entry.options.get("allowed_seasons", ["autumn", "winter"])
                if entry
                else ["autumn", "winter"]
            )
            schema[vol.Optional("allowed_seasons", default=seasons)] = SelectSelector(
                SelectSelectorConfig(
                    options=list(SEASONS), multiple=True, translation_key="seasons"
                )
            )
        else:
            schema[vol.Optional("max_age")] = NUMBER
        if "co_alarm" in sources:
            domain, device_class = sources["co_alarm"]
            schema[vol.Optional("co_alarm")] = EntitySelector(
                EntitySelectorConfig(domain=domain, device_class=device_class)
            )
        defaults: dict[str, Any] = {}
        device = None
        if entry:
            defaults.update(entry.options)
            defaults["name"] = entry.title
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
            for group in FORM_SECTIONS:
                values.update(values.pop(group, {}))
            defaults = values
            name = values["name"].strip()
            if not name:
                errors["name"] = "empty_name"
            data: dict[str, Any] = {
                "profile": profile_for(self._mode),
                "mode": self._mode,
            }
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
            options = {
                k: v
                for k, v in values.items()
                if k
                not in (
                    "name",
                    "area_id",
                    "room_sources",
                    "stove_temperature",
                    "washer_power",
                    "humidity_source",
                )
                and k not in sources
            }
            if data["mode"] == "washing_machine_binary":
                for key in ("start_watts", "stop_watts", "start_delay", "stop_delay"):
                    options.pop(key, None)
            if stove and "season_source" not in data:
                options.pop("allowed_seasons", None)
            if stove and entry and "max_age" in entry.options:
                options["max_age"] = entry.options["max_age"]
            for k, v in options.items():
                if k == "allowed_seasons":
                    if not set(v).issubset(SEASONS):
                        errors[k] = "invalid_setting"
                    continue
                if (
                    not isfinite(v)
                    or (k in TIME_SETTINGS and v >= timedelta.max.total_seconds())
                    or (
                        k
                        not in (
                            "end_rate",
                            "cool_rate",
                            "outdoor_cutoff",
                            "minimum_temperature",
                        )
                        and v < 0
                    )
                    or (k == "cool_rate" and v >= 0)
                    or (k == "burn_rate" and v <= 0)
                    or (
                        k
                        in (
                            "trend_seconds",
                            "rise_rate",
                            "max_age",
                            "drying_delay",
                            "baseline_seconds",
                        )
                        and v == 0
                    )
                ):
                    errors[k] = "invalid_setting"
            if ("drying_watts" in options) != ("drying_start_delay" in options):
                errors["drying_watts"] = "drying_pair"
            if "drying_duration" in options and (
                "drying_watts" not in options or options["drying_duration"] <= 0
            ):
                errors["drying_duration"] = "drying_estimate"
            if "drying_watts" in options and not (
                options["stop_watts"]
                <= options["drying_watts"]
                < options["start_watts"]
            ):
                errors["drying_watts"] = "drying_range"
            if ("season_source" in data) != bool(options.get("allowed_seasons")):
                errors["allowed_seasons"] = "season_pair"
            if ("outdoor_source" in data) != ("outdoor_cutoff" in options):
                errors["outdoor_cutoff"] = "outdoor_pair"
            if (
                "start_watts" in options
                and options["start_watts"] <= options["stop_watts"]
            ):
                errors["start_watts"] = "threshold_order"
            if (
                "light_min_watts" in options or "light_max_watts" in options
            ) and options.get("light_min_watts", float("inf")) > options.get(
                "light_max_watts", -1
            ):
                errors["light_max_watts"] = "light_range"
            if not errors:
                if entry:
                    result = self.async_update_reload_and_abort(
                        entry, title=name, data=data, options=options
                    )
                    if device and device.area_id != data.get("area_id"):
                        dr.async_get(self.hass).async_update_device(
                            device.id, area_id=data.get("area_id")
                        )
                    return result
                return self.async_create_entry(title=name, data=data, options=options)
        grouped_schema = {}
        defaults = dict(defaults)
        for marker, validator in schema.items():
            group = next(
                (name for name, keys in FORM_SECTIONS.items() if marker in keys), None
            )
            if group is None:
                grouped_schema[marker] = validator
            elif group not in grouped_schema:
                fields = {k: v for k, v in schema.items() if k in FORM_SECTIONS[group]}
                # The frontend initializes the whole section from its default
                # before considering individual field defaults.
                group_defaults = {
                    str(k): k.default() for k in fields if k.default is not vol.UNDEFINED
                }
                saved = {str(k): defaults.pop(k) for k in fields if k in defaults}
                group_defaults.update(saved)
                grouped_schema[vol.Required(group, default=group_defaults)] = section(
                    vol.Schema(fields),
                    {
                        "collapsed": group
                        in ("stove_season", "drying_limits", "hood_light")
                        and not any(k in errors for k in fields)
                    },
                )
                defaults[group] = saved
                for key in fields:
                    if key in errors:
                        errors.setdefault(group, errors.pop(key))
        return self.async_show_form(
            step_id="reconfigure" if entry else "device",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(grouped_schema), defaults
            ),
            errors=errors,
        )
