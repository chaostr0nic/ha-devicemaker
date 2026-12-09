"""PC power detection and opt-in socket control through Home Assistant."""

from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.helpers import entity_registry as er
from test_foundation import load_core, set_limits


@pytest.mark.asyncio
async def test_pc_socket_shutdown(tmp_path: Path) -> None:
    hass = await load_core(tmp_path)
    power = "sensor.test_pc_power"
    socket = "switch.test_pc_plug"
    attrs = {"device_class": "power", "unit_of_measurement": "W"}

    async def report(value: str) -> None:
        hass.states.async_set(power, value, attrs)
        await hass.async_block_till_done()

    hass.states.async_set(socket, "on")
    await report("0")
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "pc"})
    result = await flow.async_configure(
        result["flow_id"], {"name": "PC", "source": power, "socket": socket}
    )
    entry = result["result"]
    await hass.async_block_till_done()
    toggle = er.async_get(hass).async_get_entity_id(
        "switch", "devicemaker", f"{entry.entry_id}_auto_socket_off"
    )
    assert hass.states.get(toggle).state == "off"
    with patch.object(type(hass.services), "async_call", autospec=True) as calls:
        await report("0.3")
        assert entry.runtime_data.sensor_value("status") == "active"
        await report("0")
        assert entry.runtime_data.stats["total_cycles"] == 1
        calls.assert_not_awaited()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": toggle}, blocking=True
    )
    await set_limits(hass, entry, socket_cutoff=2)
    assert await hass.config_entries.async_reload(entry.entry_id)
    with patch.object(type(hass.services), "async_call", autospec=True) as calls:
        hass.states.async_set(socket, "off")
        hass.states.async_set(socket, "on")
        await report("0")
        await report("10")
        await report("unavailable")
        assert not entry.runtime_data.available
        await report("0")
        await report("2")
        calls.assert_not_awaited()
        await report("1.9")
        calls.assert_awaited_once_with(
            hass.services,
            "switch",
            "turn_off",
            target={"entity_id": socket},
            blocking=True,
        )
        await report("0")
        assert calls.await_count == 1
    assert hass.states.get(toggle).state == "on"
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)
