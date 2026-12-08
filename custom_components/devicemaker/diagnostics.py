"""Export configuration shape without household names, entity IDs or history."""

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .profiles import inputs


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    mode = entry.data.get("mode", entry.data["profile"])
    return {
        "profile": entry.data["profile"],
        "mode": mode,
        "entry_state": entry.state.value,
        "configured_inputs": [key for key in inputs(mode) if key in entry.data],
        **(
            {"room_sensor_count": len(entry.data.get("room_sources", ()))}
            if mode == "wood_stove"
            else {}
        ),
        "settings": dict(entry.options),
    }
