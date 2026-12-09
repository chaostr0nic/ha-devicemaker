"""Wood stove helper parity, recovery and upgrade from a source-only entry."""

from pathlib import Path

import pytest
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from test_foundation import TEMPERATURE, add_stove, load_core, set_limits, stove_status

from custom_components.devicemaker.stove import (
    StoveTrend,
    single_sensor_decision,
    stove_state,
)


def test_single_temperature_sensor_tracks_a_burn() -> None:
    options = {"minimum_temperature": 26}
    previous = "off"
    for temperature, rate, expected in [
        (25, 4, "off"),
        (26, 0, "off"),
        (26, 4, "active"),
        (29, 0, "active"),
        (28, -2, "cooldown"),
        (28, 4, "active"),
        (25, -2, "off"),
    ]:
        previous, _ = single_sensor_decision(temperature, rate, previous, options)
        assert previous == expected
    assert single_sensor_decision(21, 3, "off", {})[0] == "active"


@pytest.mark.asyncio
async def test_season_change_and_outdoor_cutoff(tmp_path: Path) -> None:
    hass = await load_core(tmp_path)
    season = er.async_get(hass).async_get_or_create("sensor", "season", "local")
    hass.states.async_set(season.entity_id, "winter")
    hass.states.async_set("sensor.ceiling", "20", TEMPERATURE)
    hass.states.async_set("sensor.room", "20", TEMPERATURE)
    weather = "weather.fixture"
    hass.states.async_set(
        weather, "sunny", {"temperature": 50, "temperature_unit": "°F"}
    )
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "wood_stove"})
    data = {
        "name": "Stove",
        "stove_temperature": "sensor.ceiling",
        "room_sources": ["sensor.room"],
        "season_source": season.entity_id,
        "outdoor_source": weather,
    }
    result = await flow.async_configure(result["flow_id"], data)
    entry = result["result"]
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    await set_limits(hass, entry, outdoor_cutoff=15)
    reason = er.async_get(hass).async_get_entity_id(
        "sensor", "devicemaker", f"{entry.entry_id}_detection_reason"
    )
    for ceiling, expected in [("20", "off"), ("30", "active")]:
        hass.states.async_set("sensor.ceiling", ceiling, TEMPERATURE)
        await hass.async_block_till_done()
        assert runtime.sensor_value("status") == expected

    hass.states.async_set(season.entity_id, "summer")
    await hass.async_block_till_done()
    assert runtime.sensor_value("status") == "active"
    # 59 °F is exactly the configured cutoff; interrupt without claiming completion.
    hass.states.async_set(
        weather, "sunny", {"temperature": 59, "temperature_unit": "°F"}
    )
    await hass.async_block_till_done()
    assert runtime.sensor_value("status") == "off"
    assert hass.states.get(reason).state == "outdoor_cutoff"
    assert runtime.stats["burn_history"][0]["outcome"] == "outdoor_cutoff"
    assert runtime.stats["total_cycles"] == 0
    hass.states.async_set(
        weather, "sunny", {"temperature": 50, "temperature_unit": "°F"}
    )
    await hass.async_block_till_done()
    assert runtime.sensor_value("status") == "off"  # Still summer.
    assert hass.states.get(reason).state == "season_excluded"
    hass.states.async_set(season.entity_id, "unavailable")
    await hass.async_block_till_done()
    assert not runtime.available
    assert hass.states.get(reason).state == "season_unavailable"
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "co", [{"device_class": "carbon_monoxide"}, {"device_class": "safety"}, {}]
)
async def test_stove_area_thresholds_and_co_alarm(tmp_path: Path, co: dict) -> None:
    hass = await load_core(tmp_path)
    areas = ar.async_get(hass)
    first = areas.async_create("First room")
    second = areas.async_create("Second room")
    hass.states.async_set("sensor.ceiling", "25", TEMPERATURE)
    hass.states.async_set("sensor.room", "21", TEMPERATURE)
    hass.states.async_set("binary_sensor.alarm", "off", co)
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "wood_stove"})
    fields = [str(key) for key in result["data_schema"].schema]
    assert fields[:4] == ["name", "area_id", "stove_temperature", "room_sources"]
    assert fields[-1] == "co_alarm"
    assert "stove_limits" not in fields
    assert "max_age" not in fields
    data = {
        "name": "Stove",
        "area_id": first.id,
        "stove_temperature": "sensor.ceiling",
        "room_sources": ["sensor.room"],
        "co_alarm": "binary_sensor.alarm",
    }
    result = await flow.async_configure(result["flow_id"], data)
    entry = result["result"]
    await hass.async_block_till_done()
    await set_limits(hass, entry, burn_delta=3.5)
    devices = dr.async_get(hass)
    device = devices.async_get_device_by_identifier(
        ("devicemaker", entry.entry_id), entry.entry_id
    )
    assert device.area_id == first.id
    status = er.async_get(hass).async_get_entity_id(
        "sensor", "devicemaker", f"{entry.entry_id}_status"
    )
    hass.states.async_set("sensor.ceiling", "25", TEMPERATURE)
    await hass.async_block_till_done()
    assert hass.states.get(status).state == "active"  # Custom 3.5 °C threshold.
    for alarm, expected in [
        ("on", "co_alarm"),
        ("unavailable", "unavailable"),
        ("off", "active"),
    ]:
        hass.states.async_set("binary_sensor.alarm", alarm, co)
        await hass.async_block_till_done()
        assert hass.states.get(status).state == expected
    hass.states.async_set("sensor.room", "unavailable", TEMPERATURE)
    hass.states.async_set("binary_sensor.alarm", "on", co)
    await hass.async_block_till_done()
    assert hass.states.get(status).state == "co_alarm"
    assert entry.runtime_data.stats["total_cycles"] == 0

    result = await flow.async_init(
        "devicemaker", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    assert "burn_delta" not in result["data_schema"].schema
    del data["co_alarm"]
    await flow.async_configure(
        result["flow_id"],
        {
            **data,
            "area_id": second.id,
        },
    )
    await hass.async_block_till_done()
    assert entry.options["burn_delta"] == 3.5
    await set_limits(hass, entry, burn_rate=4, cool_rate=-3)
    assert devices.async_get(device.id).area_id == second.id
    assert "co_alarm" not in entry.data
    assert hass.states.get(status).state == "unavailable"
    assert stove_state(3.2, 3, entry.options) == "cooldown"
    assert stove_state(4, -2, entry.options) == "active"
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


def test_windowed_temperature_trend() -> None:
    trend = StoveTrend()
    trend.report(0, 20)
    assert trend.rate is None
    trend.report(600, 22)
    assert trend.rate == 6  # Half a window at 12 °C/h.
    trend.report(1500, 22)
    assert trend.rate == 3  # Only the last half of the rising segment remains.
    trend.report(2700, 22)
    assert trend.rate == 0
    trend.report(4500, 23.123)
    assert trend.rate == pytest.approx(2.246)


@pytest.mark.parametrize(
    ("delta", "rate", "expected"),
    [
        (2.99, 10, "off"),
        (3, 2, "cooldown"),
        (3, 2.01, "active"),
        (6, -1.01, "cooldown"),
        (6, -1, "active"),
        (5, 0, "cooldown"),
    ],
)
def test_stove_rule_boundaries(delta: float, rate: float, expected: str) -> None:
    assert stove_state(delta, rate, {}) == expected


@pytest.mark.asyncio
async def test_stove_reconfigure_and_cycles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass = await load_core(tmp_path)
    ceiling = "sensor.ceiling"
    hass.states.async_set(ceiling, "26", TEMPERATURE)
    hass.states.async_set(
        "sensor.room_a", "68", {**TEMPERATURE, "unit_of_measurement": "°F"}
    )
    hass.states.async_set("sensor.room_b", "24", TEMPERATURE)
    entry = await add_stove(hass, ceiling)
    registry = er.async_get(hass)
    status = stove_status(hass, entry)
    flow = hass.config_entries.flow
    result = await flow.async_init(
        "devicemaker", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    data = {
        "name": "Stove",
        "stove_temperature": ceiling,
    }
    bad = await flow.async_configure(
        result["flow_id"], {**data, "room_sources": [ceiling]}
    )
    assert bad["errors"] == {"room_sources": "invalid_room_sources"}
    await flow.async_configure(
        result["flow_id"], {**data, "room_sources": ["sensor.room_a", "sensor.room_b"]}
    )
    await hass.async_block_till_done()
    await set_limits(hass, entry, off_delta=4.5)
    assert registry.async_get(status.entity_id).id == status.id
    assert registry.async_get(status.entity_id).device_id == status.device_id
    runtime = entry.runtime_data
    assert runtime.sensor_value("room_temperature") == 22
    assert hass.states.get(status.entity_id).state == "off"
    assert runtime.sensor_value("burn_history") == "empty"
    origin = dt_util.utcnow().timestamp()
    start = hass.loop.time()
    now = start
    monkeypatch.setattr(hass.loop, "time", lambda: now)

    async def report(seconds: int, value: str, expected: str) -> None:
        nonlocal now
        now = start + seconds
        hass.states.async_set(ceiling, value, TEMPERATURE, timestamp=origin + seconds)
        await hass.async_block_till_done()
        assert hass.states.get(status.entity_id).state == expected

    await report(1, "26", "off")  # Idle offset 4 °C would not pass the template's 3 °C.
    await report(1201, "30", "active")
    assert runtime.sensor_value("last_start") is not None
    await report(2401, "28", "cooldown")
    await report(3601, "30", "active")
    await report(4801, "26", "off")
    assert runtime.stats["total_cycles"] == 1
    assert runtime.sensor_value("burn_history") == "completed"
    assert runtime.sensor_value("last_end") is not None
    assert runtime.stats["last_runtime"] == pytest.approx(2400, abs=1e-6)
    await report(6001, "30", "active")
    hass.states.async_set("sensor.room_b", "unavailable", TEMPERATURE)
    await hass.async_block_till_done()
    assert hass.states.get(status.entity_id).state == "active"
    assert runtime.reason == "holding_stove_state"
    assert runtime.missing_stove_inputs == ["sensor.room_b"]
    now += 60
    hass.states.async_set("sensor.room_b", "24", TEMPERATURE)
    await hass.async_block_till_done()
    assert hass.states.get(status.entity_id).state == "active"
    assert runtime.sensor_value("current_runtime") == pytest.approx(0)
    hass.states.async_set("sensor.room_b", "unavailable", TEMPERATURE)
    await hass.async_block_till_done()
    now += 301
    runtime.evaluate()
    assert runtime.sensor_value("status") is None
    assert runtime.sensor_value("burn_history") == "interrupted"
    hass.states.async_set("sensor.room_b", "24", TEMPERATURE)
    await hass.async_block_till_done()
    await report(7201, "30", "unknown")
    await report(8401, "30", "active")
    await hass.config_entries.async_reload(entry.entry_id)
    await report(9601, "26", "off")
    assert entry.runtime_data.stats["total_cycles"] == 1
    await report(10801, "30", "active")
    await hass.async_stop(force=True)

    restarted = await load_core(tmp_path)
    restarted.states.async_set(ceiling, "26", TEMPERATURE)
    restarted.states.async_set("sensor.room_a", "20", TEMPERATURE)
    restarted.states.async_set("sensor.room_b", "24", TEMPERATURE)
    await restarted.config_entries.async_setup(entry.entry_id)
    await restarted.async_block_till_done()
    assert restarted.states.get(status.entity_id).state == "off"
    restarted.states.async_set(ceiling, "26", TEMPERATURE)
    await restarted.async_block_till_done()
    assert restarted.states.get(status.entity_id).state == "off"
    restored = restarted.config_entries.async_get_entry(entry.entry_id)
    assert restored.runtime_data.stats["total_cycles"] == 1
    assert restored.runtime_data.stats["total_runtime"] == pytest.approx(2400, abs=1e-6)
    await restarted.config_entries.async_remove(entry.entry_id)
    await restarted.async_stop(force=True)
