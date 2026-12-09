"""Exercise the foundation through Core's config flow and registries."""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from homeassistant import bootstrap, loader
from homeassistant.config_entries import ConfigEntries, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

TEMPERATURE = {"device_class": "temperature", "unit_of_measurement": "°C"}


async def load_core(config_dir: Path) -> HomeAssistant:
    """Load Core's config entries and registries from the test configuration."""
    hass = HomeAssistant(str(config_dir))
    loader.async_setup(hass)
    hass.config_entries = ConfigEntries(hass, {})
    assert await bootstrap.async_load_base_functionality(hass)
    return hass


def stove_status(hass: HomeAssistant, entry: ConfigEntry) -> er.RegistryEntry:
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", "devicemaker", f"{entry.entry_id}_status"
    )
    assert entity_id is not None
    return registry.async_get(entity_id)


async def set_limits(hass: HomeAssistant, entry: ConfigEntry, **values: float) -> None:
    """Edit the same number entities exposed on the device page."""
    for key, value in values.items():
        entity_id = er.async_get(hass).async_get_entity_id(
            "number", "devicemaker", f"{entry.entry_id}_{key}"
        )
        assert entity_id
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": value},
            blocking=True,
        )


async def add_stove(hass: HomeAssistant, source: str) -> ConfigEntry:
    """Configure a stove through the user flow."""
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "wood_stove"})
    result = await flow.async_configure(
        result["flow_id"], {"name": "Stove", "stove_temperature": source}
    )
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state == ConfigEntryState.LOADED
    return entry


@pytest.mark.asyncio
async def test_stove_lifecycle(tmp_path: Path) -> None:
    """Create, reconfigure and remove a stove without inferring activity."""
    hass = await load_core(tmp_path)
    hass.states.async_set("sensor.stove_a", "22", TEMPERATURE)
    hass.states.async_set("sensor.stove_b", "unavailable", TEMPERATURE)
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    assert result["step_id"] == "user"
    result = await flow.async_configure(result["flow_id"], {"mode": "wood_stove"})
    result = await flow.async_configure(
        result["flow_id"], {"name": "Stove", "stove_temperature": "sensor.missing"}
    )
    assert result["errors"] == {"stove_temperature": "invalid_temperature_source"}
    result = await flow.async_configure(
        result["flow_id"], {"name": "Stove", "stove_temperature": "sensor.stove_a"}
    )
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.state == ConfigEntryState.LOADED
    registry = er.async_get(hass)
    status = stove_status(hass, entry)
    assert status.device_id
    assert hass.states.get(status.entity_id).state == "unknown"

    second = await flow.async_init("devicemaker", context={"source": "user"})
    second = await flow.async_configure(second["flow_id"], {"mode": "wood_stove"})
    second = await flow.async_configure(
        second["flow_id"],
        {"name": "Second stove", "stove_temperature": "sensor.stove_a"},
    )
    await hass.async_block_till_done()
    other = stove_status(hass, second["result"])
    assert other.device_id != status.device_id

    flow_result = await flow.async_init(
        "devicemaker", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    await flow.async_configure(
        flow_result["flow_id"],
        {"name": "Renamed", "stove_temperature": "sensor.stove_b"},
    )
    await hass.async_block_till_done()
    updated = stove_status(hass, entry)
    assert (updated.id, updated.device_id) == (status.id, status.device_id)
    assert hass.states.get(status.entity_id).state == "unavailable"
    for value, expected in [("nan", "unavailable"), ("36", "unknown")]:
        hass.states.async_set("sensor.stove_b", value, TEMPERATURE)
        await hass.async_block_till_done()
        assert hass.states.get(status.entity_id).state == expected

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(status.entity_id) is None
    assert hass.states.get("sensor.stove_b").state == "36"
    assert hass.states.get(other.entity_id).state == "unknown"
    await hass.config_entries.async_remove(second["result"].entry_id)


@pytest.mark.asyncio
async def test_restart_with_missing_source(tmp_path: Path) -> None:
    """Recover the same device from disk and wait for a fresh source reading."""
    first = await load_core(tmp_path)
    source = er.async_get(first).async_get_or_create("sensor", "test", "temperature")
    first.states.async_set(source.entity_id, "22", TEMPERATURE)
    entry = await add_stove(first, source.entity_id)
    before = stove_status(first, entry)
    device = dr.async_get(first).async_get(before.device_id)
    assert (device.manufacturer, device.model) == ("DeviceMaker", "Wood stove")
    added = er.async_get(first).async_get_entity_id(
        "sensor", "devicemaker", f"{entry.entry_id}_added_at"
    )
    added_at = device.created_at.isoformat(timespec="seconds")
    assert first.states.get(added).state == added_at
    assert first.states.get(before.entity_id).state == "unknown"
    await first.async_stop(force=True)

    restarted = await load_core(tmp_path)
    try:
        (restored,) = restarted.config_entries.async_entries("devicemaker")
        assert restored.entry_id == entry.entry_id
        assert restored.data["source"] == source.id
        await restarted.config_entries.async_setup(restored.entry_id)
        await restarted.async_block_till_done()
        after = stove_status(restarted, restored)
        assert restarted.states.get(added).state == added_at
        assert (after.id, after.entity_id, after.device_id) == (
            before.id,
            before.entity_id,
            before.device_id,
        )
        assert restarted.states.get(after.entity_id).state == "unavailable"
        restarted.states.async_set(
            source.entity_id, "25", {**TEMPERATURE, "restored": True}
        )
        await restarted.async_block_till_done()
        assert restarted.states.get(after.entity_id).state == "unavailable"
        restarted.states.async_set(source.entity_id, "25", TEMPERATURE)
        await restarted.async_block_till_done()
        assert restarted.states.get(after.entity_id).state == "unknown"
    finally:
        await restarted.async_stop(force=True)


@pytest.mark.asyncio
async def test_listener_lifetime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each setup owns one live subscription of each kind, including after reload."""
    from custom_components.devicemaker import runtime

    removers: dict[str, list[Mock]] = {}

    def observe_registration(name: str) -> None:
        register = getattr(runtime, name)
        removers[name] = []

        def track(*args: Any) -> Mock:
            remove = Mock(wraps=register(*args))
            removers[name].append(remove)
            return remove

        monkeypatch.setattr(runtime, name, track)

    observe_registration("async_track_state_change_event")
    observe_registration("async_track_entity_registry_updated_event")
    hass = await load_core(tmp_path)
    hass.states.async_set("sensor.stove", "22", TEMPERATURE)
    entry = await add_stove(hass, "sensor.stove")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    for previous, current in removers.values():
        previous.assert_called_once_with()
        current.assert_not_called()

    status = stove_status(hass, entry)
    hass.states.async_set("sensor.stove", "unavailable", TEMPERATURE)
    await hass.async_block_till_done()
    assert hass.states.get(status.entity_id).state == "unavailable"
    await hass.config_entries.async_unload(entry.entry_id)
    for previous, current in removers.values():
        previous.assert_called_once_with()
        current.assert_called_once_with()
    assert entry.state == ConfigEntryState.NOT_LOADED
    await hass.async_stop(force=True)


@pytest.mark.asyncio
async def test_transition_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Advance the loop clock without sensor events; only live deadlines fire."""
    hass = await load_core(tmp_path)
    hass.states.async_set("sensor.stove", "22", TEMPERATURE)
    entry = await add_stove(hass, "sensor.stove")
    now = hass.loop.time()
    monkeypatch.setattr(hass.loop, "time", lambda: now)

    async def advance(seconds: int) -> None:
        nonlocal now
        now += seconds
        # A due timer is queued by the loop, then dispatched on its next turn.
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    delay = timedelta(seconds=10)
    obsolete = Mock()
    due = Mock()
    deadline = entry.runtime_data.deadline
    deadline.schedule(delay, obsolete)
    await advance(5)
    deadline.schedule(delay, due)
    await advance(9)
    obsolete.assert_not_called()
    due.assert_not_called()
    await advance(1)
    due.assert_called_once_with()

    deadline.schedule(delay, obsolete)
    deadline.cancel()
    await advance(10)
    deadline.schedule(delay, obsolete)
    await hass.config_entries.async_reload(entry.entry_id)
    entry.runtime_data.deadline.schedule(delay, obsolete)
    await hass.config_entries.async_unload(entry.entry_id)
    await advance(11)
    obsolete.assert_not_called()
    due.assert_called_once_with()
    await hass.async_stop(force=True)
