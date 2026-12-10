"""Local detection enable switch."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .entity import DeviceMakerEntity, remove_unused_entities
from .stove import SEASONS
from .tuning import initial_options


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    keys = (
        ["wait_for_drying", "eco_pattern"]
        if entry.runtime_data.mode == "dishwasher"
        else []
    )
    if "socket" in entry.data:
        keys.append("auto_socket_off")
    if "season_source" in entry.data:
        keys.extend(f"allow_{season}" for season in SEASONS)
    remove_unused_entities(entry.runtime_data, "switch", ["enabled", *keys])
    async_add_entities(
        [
            DetectionSwitch(entry.runtime_data, "enabled"),
            *(TuningSwitch(entry.runtime_data, key) for key in keys),
        ]
    )


class TuningSwitch(DeviceMakerEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        if self.key in ("wait_for_drying", "auto_socket_off", "eco_pattern"):
            return self.runtime.entry.options.get(self.key, False)
        return (
            self.key.removeprefix("allow_")
            in self.runtime.entry.options["allowed_seasons"]
        )

    def _set(self, enabled: bool) -> None:
        options = initial_options(self.runtime.entry.data, self.runtime.entry.options)
        if self.key in ("wait_for_drying", "auto_socket_off", "eco_pattern"):
            options[self.key] = enabled
        else:
            season = self.key.removeprefix("allow_")
            allowed = set(options["allowed_seasons"])
            if enabled:
                allowed.add(season)
            else:
                allowed.discard(season)
            if not allowed:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="season_pair"
                )
            options["allowed_seasons"] = [s for s in SEASONS if s in allowed]
        self.runtime.apply_options(options)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._set(False)


class DetectionSwitch(DeviceMakerEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        return self.runtime.stats["enabled"]

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.runtime.enable(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.runtime.enable(False)
