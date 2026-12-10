"""Profile transitions, source loss, and durable completed-cycle statistics."""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from test_foundation import load_core, set_limits

from custom_components.devicemaker.detection import Detector
from custom_components.devicemaker.hood import Hood
from custom_components.devicemaker.tuning import initial_options


def test_hood_levels_and_continuous_confirmation() -> None:
    options = initial_options(
        {"profile": "cooktop", "source": "sensor.extractor"}, None
    )
    hood = Hood()
    detector = Detector("cooktop", options)
    for now, watts, level, cooking in [
        (0, 0, None, "off"),
        (5, 0, "off", "off"),
        (10, 4, "off", "off"),
        (15, 4, "light", "off"),
        (20, 140, "light", "off"),
        (25, 140, "speed_1", "off"),
        (100, 175, "speed_1", "off"),
        (102, 151, "speed_1", "off"),
        (107, 151, "speed_2", "off"),
        (139, 151, "speed_2", "off"),
        (140, 151, "speed_2", "active"),
        (150, 155, "speed_2", "active"),
        (155, 155, "speed_3", "active"),
        (160, 4, "speed_3", "active"),
        (165, 4, "light", "active"),
        (175, 4, "light", "off"),
    ]:
        hood.update(watts, now, options)
        assert hood.level == level
        if level is not None:
            detector.update_from_hood(level.startswith("speed_"), hood.fan_since, now)
        assert detector.state == cooking


@pytest.mark.asyncio
async def test_cooktop_source_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass = await load_core(tmp_path)
    attrs = {"device_class": "power", "unit_of_measurement": "W"}
    hass.states.async_set("sensor.extractor", "4", attrs)
    hass.states.async_set("sensor.hob", "0", attrs)
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "cooktop"})
    result = await flow.async_configure(result["flow_id"], {"name": "Hob"})
    assert result["errors"] == {"hood_power": "cooktop_source_required"}
    data = {"name": "Hob", "hood_power": "sensor.extractor"}
    result = await flow.async_configure(result["flow_id"], data)
    entry = result["result"]
    await hass.async_block_till_done()
    await set_limits(hass, entry, hood_settle=0)
    runtime = entry.runtime_data
    assert runtime.sensor_value("hood_status") == "light"
    now = hass.loop.time()
    monkeypatch.setattr(hass.loop, "time", lambda: now)
    hass.states.async_set("sensor.extractor", "140", attrs)
    await hass.async_block_till_done()
    now += 80
    hass.states.async_set("sensor.extractor", "151", attrs)
    await hass.async_block_till_done()
    assert runtime.sensor_value("status") == "off"
    now += 40
    runtime.evaluate()
    assert runtime.sensor_value("status") == "active"
    result = await flow.async_init(
        "devicemaker", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    await flow.async_configure(
        result["flow_id"], {**data, "direct_power": "sensor.hob"}
    )
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert runtime.sensor_value("hood_status") == "speed_2"
    assert runtime.sensor_value("status") == "off"
    hass.states.async_set("sensor.hob", "1000", attrs)
    await hass.async_block_till_done()
    assert runtime.sensor_value("status") == "active"
    hass.states.async_set("sensor.hob", "unavailable", attrs)
    await hass.async_block_till_done()
    assert not runtime.available
    assert runtime.sensor_value("hood_status") == "speed_2"
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


@pytest.mark.parametrize("mode", ["dryer", "dishwasher", "washing_machine", "cooktop"])
def test_sustained_power(mode: str) -> None:
    detector = Detector(
        mode,
        {
            "start_watts": 50,
            "stop_watts": 10,
            "start_delay": 300,
            "stop_delay": 5,
            "finished_hold": 20,
        },
    )
    for now, value in [(0, 60), (299, 0), (300, 70), (599, 70)]:
        detector.update(value, now)
        assert detector.state == "off"
    detector.update(70, 601)
    assert detector.state == "active"
    for now, value in [(602, 5), (605, 60), (606, 0)]:
        detector.update(value, now)
        assert detector.state == "active"
    detector.update(0, 611)
    assert detector.state == ("off" if mode == "cooktop" else "finished")
    detector.update(0, 631)
    assert detector.state == "off"


def test_shower_humidity_and_drying() -> None:
    detector = Detector(
        "shower",
        {
            "rise_rate": 2,
            "trend_seconds": 60,
            "start_delay": 0,
            "end_rate": 0,
            "stop_delay": 0,
            "dry_margin": 2,
        },
    )
    detector.update(40, 0)
    detector.update(41, 60)
    assert detector.state == "off"
    detector.update(50, 90)
    assert detector.state == "active"
    detector.update(60, 120)
    assert detector.state == "active"
    detector.update(52, 180)
    assert detector.state == "drying"
    detector.update(41, 250)
    assert detector.state == "off"


@pytest.mark.parametrize("wait_for_drying", [True, False])
def test_dishwasher_eco_heating_groups_and_final_pulse(wait_for_drying: bool) -> None:
    settings = initial_options({"profile": "dishwasher"}, None)
    detector = Detector(
        "dishwasher",
        {**settings, "wait_for_drying": wait_for_drying},
    )
    for now, watts in [
        (0, 36),
        (30, 36),
        (90, 1900),
        (150, 0),
        (210, 1900),
        (1200, 36),
        (4700, 0),
        (5200, 36),
        (5400, 1900),
        (5600, 36),
        (5700, 1900),
        (6000, 0),
    ]:
        detector.update(watts, now)
        if now >= 30:
            assert detector.state == "active" and not detector.drying
    detector.update(0, 6300, sample=False)
    if not wait_for_drying:
        assert detector.state == "finished" and not detector.drying
        return
    for now, watts in [
        (6720, 15),
        (6750, 0),
        (7200, 2),
        (7250, 0),
        (8700, 0),
        (9000, 17),
    ]:
        detector.update(watts, now)
        assert detector.drying and detector.candidate_due is None
    detector.update(0, 9005)
    assert detector.candidate_due == 9125
    detector.update(0, 9125, sample=False)
    assert detector.state == "finished" and not detector.drying
    detector.update(17, 9130)
    assert detector.state == "finished"


def test_dishwasher_drying_marker_and_finish_deadline_are_independent() -> None:
    detector = Detector(
        "dishwasher",
        {
            "start_watts": 10,
            "stop_watts": 1,
            "wait_for_drying": True,
            "drying_delay": 600,
            "drying_watts": 3,
            "drying_start_delay": 30,
            "finished_hold": 60,
        },
    )
    detector.update(100, 0)
    detector.update(2, 10)
    assert detector.due == 40
    detector.update(2, 40, sample=False)
    assert detector.drying
    detector.update(1, 50)
    assert detector.candidate_due == 650
    detector.update(2, 60)
    assert detector.drying and detector.candidate_due is None
    detector.update(100, 70)
    assert not detector.drying and detector.state == "active"


def test_combined_washer_waits_for_both_inputs() -> None:
    detector = Detector(
        "washing_machine",
        {
            "start_watts": 10,
            "stop_watts": 5,
            "start_delay": 0,
            "stop_delay": 120,
            "finished_hold": 300,
        },
    )
    detector.update(0, 0, activity_on=True)
    assert detector.state == "active"
    detector.update(20, 10)
    assert detector.pending is None
    detector.update(0, 20)
    detector.update(0, 139, activity_on=True)
    assert detector.pending is None
    detector.update(0, 150)
    assert detector.due == 270
    detector.update(0, 270)
    assert detector.state == "finished"


@pytest.mark.asyncio
async def test_appliance_statistics(tmp_path: Path) -> None:
    hass = await load_core(tmp_path)
    source = "binary_sensor.laundry"
    hass.states.async_set(source, "off")
    motion = "binary_sensor.laundry_motion"
    hass.states.async_set(motion, "on")
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "washing_machine"})
    result = await flow.async_configure(
        result["flow_id"],
        {
            "name": "Laundry",
            "activity_source": source,
            "unload_source": motion,
        },
    )
    entry = result["result"]
    await hass.async_block_till_done()
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    ids = {
        e.unique_id.removeprefix(f"{entry.entry_id}_"): e.entity_id for e in entities
    }
    for measurement, status in [
        ("on", "active"),
        ("unknown", "unavailable"),
        ("off", "off"),
        ("on", "active"),
        ("off", "finished"),
    ]:
        hass.states.async_set(source, measurement)
        await hass.async_block_till_done()
        assert hass.states.get(ids["status"]).state == status
    assert hass.states.get(ids["total_cycles"]).state == "1"
    assert hass.states.get(ids["active"]).state == "off"
    assert hass.states.get(ids["enabled"]).state == "on"
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ids["total_cycles"]).state == "1"
    assert hass.states.get(ids["needs_unloading"]).state == "on"
    hass.states.async_set(motion, "off")
    hass.states.async_set(motion, "on")
    await hass.async_block_till_done()
    assert hass.states.get(ids["needs_unloading"]).state == "off"
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["dryer", "dishwasher", "washing_machine", "cooktop"])
async def test_power_profile_flow(
    tmp_path: Path, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass = await load_core(tmp_path)
    attrs = {"device_class": "power", "unit_of_measurement": "kW"}
    hass.states.async_set("sensor.power", "0", attrs)
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": mode})
    data = {
        "name": "Power device",
        {"washing_machine": "washer_power", "cooktop": "direct_power"}.get(
            mode, "source"
        ): "sensor.power",
    }
    result = await flow.async_configure(result["flow_id"], data)
    entry = result["result"]
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    if mode == "dishwasher":
        assert entry.options["eco_pattern"]
        assert entry.options["wait_for_drying"]
        assert entry.options["drying_watts"] == 3
        assert entry.options["drying_start_delay"] == 300
        eco_switch = er.async_get(hass).async_get_entity_id(
            "switch", "devicemaker", f"{entry.entry_id}_eco_pattern"
        )
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": eco_switch}, blocking=True
        )
        await set_limits(hass, entry, start_watts=60, drying_watts=20)
    await set_limits(hass, entry, start_watts=60, stop_watts=10, stop_delay=0)
    with pytest.raises(ServiceValidationError):
        await set_limits(hass, entry, start_watts=5)
    assert entry.options["start_watts"] == 60
    if mode == "cooktop":
        await set_limits(hass, entry, start_delay=3)
    else:
        await set_limits(hass, entry, start_delay=0, finished_hold=20)
    if mode == "dishwasher":
        await set_limits(hass, entry, drying_watts=20, drying_start_delay=0)
    assert runtime.detector.state == "off"
    expected_units = {
        "current_runtime": "min",
        "total_runtime": "h",
        "last_runtime": "h" if mode in ("dishwasher", "washing_machine") else "min",
    }
    for key, unit in expected_units.items():
        entity_id = er.async_get(hass).async_get_entity_id(
            "sensor", "devicemaker", f"{entry.entry_id}_{key}"
        )
        assert hass.states.get(entity_id).attributes["unit_of_measurement"] == unit
    if mode == "cooktop":
        now = hass.loop.time()
        monkeypatch.setattr(hass.loop, "time", lambda: now)
    hass.states.async_set("sensor.power", "0.08", attrs)
    await hass.async_block_till_done()
    if mode == "cooktop":
        assert runtime.transition_at is not None
        now += 2
        await asyncio.sleep(0)
        assert runtime.detector.state == "off"
        now += 1
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    assert runtime.detector.state == "active"
    assert runtime.transition_at is None
    if mode == "dishwasher":
        started = runtime.started
        await set_limits(hass, entry, finished_hold=25)
        assert runtime.started == started
        for watts, status in [("0.015", "drying"), ("0.08", "active")]:
            hass.states.async_set("sensor.power", watts, attrs)
            await hass.async_block_till_done()
            assert runtime.sensor_value("status") == status
            assert runtime.started is not None
            assert runtime.stats["total_cycles"] == 0
        clear_id = er.async_get(hass).async_get_entity_id(
            "button", "devicemaker", f"{entry.entry_id}_reset_drying_phase"
        )
        await hass.services.async_call(
            "button", "press", {"entity_id": clear_id}, blocking=True
        )
        assert "drying_watts" not in entry.options
        assert "drying_start_delay" not in entry.options
    await hass.config_entries.async_reload(entry.entry_id)
    hass.states.async_set("sensor.power", "0", attrs)
    await hass.async_block_till_done()
    assert entry.runtime_data.stats["total_cycles"] == 0
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


HUMIDITY = {"device_class": "humidity", "unit_of_measurement": "%"}


async def add_shower(
    hass: HomeAssistant, initial_humidity: str, *, with_window: bool = True
) -> ConfigEntry:
    hass.states.async_set("sensor.humidity", initial_humidity, HUMIDITY)
    hass.states.async_set("binary_sensor.window", "off")
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "shower"})
    result = await flow.async_configure(
        result["flow_id"],
        {
            "name": "Shower",
            "humidity_source": "sensor.humidity",
            **({"window": "binary_sensor.window"} if with_window else {}),
        },
    )
    await hass.async_block_till_done()
    await set_limits(
        hass,
        result["result"],
        trend_seconds=30,
        dry_margin=1,
        start_delay=0,
        stop_delay=0,
    )
    return result["result"]


@pytest.mark.asyncio
@pytest.mark.parametrize("with_window", [True, False])
async def test_ventilation_reminder_follows_humidity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_window: bool
) -> None:
    hass = await load_core(tmp_path)
    now = hass.loop.time()
    monkeypatch.setattr(hass.loop, "time", lambda: now)
    entry = await add_shower(hass, "45", with_window=with_window)
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", "devicemaker", f"{entry.entry_id}_ventilation_required"
    )
    assert hass.states.get(entity_id).state == "off"
    for delay, humidity, expected in [
        (1, "45", "off"),
        (1, "60", "off"),
        (30, "58", "on"),
    ]:
        now += delay
        hass.states.async_set("sensor.humidity", humidity, HUMIDITY)
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == expected
    hass.states.async_set("binary_sensor.window", "on")
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "on"
    hass.states.async_set("sensor.humidity", "unavailable", HUMIDITY)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "unavailable"
    await hass.config_entries.async_reload(entry.entry_id)
    for humidity, expected in [("50", "on"), ("46", "off")]:
        hass.states.async_set("sensor.humidity", humidity, HUMIDITY)
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == expected
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("open_window", [True, False])
async def test_shower_flow(tmp_path: Path, open_window: bool) -> None:
    hass = await load_core(tmp_path)
    entry = await add_shower(hass, "45")
    # A repeated report at idle establishes the pre-shower baseline.
    hass.states.async_set("sensor.humidity", "45", HUMIDITY)
    await hass.async_block_till_done()
    hass.states.async_set("sensor.humidity", "60", HUMIDITY)
    await hass.async_block_till_done()
    assert entry.runtime_data.detector.state == "active"
    if open_window:
        hass.states.async_set("binary_sensor.window", "on")
    await hass.async_block_till_done()
    assert entry.runtime_data.detector.state == "active"
    hass.states.async_set("sensor.humidity", "44", HUMIDITY)
    await hass.async_block_till_done()
    assert entry.runtime_data.ventilated is open_window
    assert entry.runtime_data.stats["total_cycles"] == 1
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.runtime_data.ventilated is open_window
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("outage", [False, True])
async def test_shower_first_seen_in_progress(tmp_path: Path, outage: bool) -> None:
    hass = await load_core(tmp_path)
    entry = await add_shower(hass, "76")
    if outage:
        for value in ("76", "unavailable", "76"):
            hass.states.async_set("sensor.humidity", value, HUMIDITY)
            await hass.async_block_till_done()
    for value, expected in [("80", "active"), ("75", "drying")]:
        hass.states.async_set("sensor.humidity", value, HUMIDITY)
        await hass.async_block_till_done()
        assert entry.runtime_data.detector.state == expected
    assert entry.runtime_data.stats["total_cycles"] == 0
    assert entry.runtime_data.stats["total_runtime"] == 0
    assert entry.runtime_data.sensor_value("last_start") is None
    assert entry.runtime_data.sensor_value("last_end") is None
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


@pytest.mark.asyncio
async def test_idle_shower_trend_expires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass = await load_core(tmp_path)
    now = hass.loop.time()
    monkeypatch.setattr(hass.loop, "time", lambda: now)
    entry = await add_shower(hass, "45")
    await hass.async_block_till_done()
    rate = er.async_get(hass).async_get_entity_id(
        "sensor", "devicemaker", f"{entry.entry_id}_humidity_rate"
    )
    now += 10
    hass.states.async_set("sensor.humidity", "45.2", HUMIDITY)
    await hass.async_block_till_done()
    assert float(hass.states.get(rate).state) == pytest.approx(1.2)
    now += 21  # First sample just left the 30-second window.
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert float(hass.states.get(rate).state) == 0
    assert entry.runtime_data.detector.rate is None
    assert entry.runtime_data.detector.state == "off"
    hass.states.async_set("sensor.humidity", "45.2", HUMIDITY)
    await hass.async_block_till_done()
    assert float(hass.states.get(rate).state) == 0
    hass.states.async_set("sensor.humidity", "unavailable", HUMIDITY)
    await hass.async_block_till_done()
    assert hass.states.get(rate).state == "unknown"
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)


@pytest.mark.asyncio
async def test_energy_and_enable_survive_restart(tmp_path: Path) -> None:
    hass = await load_core(tmp_path)
    power = {"device_class": "power", "unit_of_measurement": "W"}
    energy = {"device_class": "energy", "unit_of_measurement": "Wh"}
    hass.states.async_set("sensor.power", "0", power)
    hass.states.async_set("sensor.energy", "1000", energy)
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "dryer"})
    result = await flow.async_configure(
        result["flow_id"],
        {
            "name": "Dryer",
            "source": "sensor.power",
            "energy": "sensor.energy",
        },
    )
    entry = result["result"]
    await hass.async_block_till_done()
    await set_limits(
        hass,
        entry,
        start_watts=40,
        stop_watts=2,
        start_delay=0,
        stop_delay=0,
        finished_hold=30,
    )
    hass.states.async_set("sensor.power", "50", power)
    hass.states.async_set("sensor.energy", "1500", energy)
    hass.states.async_set("sensor.power", "0", power)
    await hass.async_block_till_done()
    assert entry.runtime_data.stats["last_energy"] == 0.5
    assert entry.runtime_data.stats["total_cycles"] == 1
    entry.runtime_data.enable(False)
    await hass.async_stop(force=True)
    restored = await load_core(tmp_path)
    await restored.config_entries.async_setup(entry.entry_id)
    await restored.async_block_till_done()
    runtime = restored.config_entries.async_get_entry(entry.entry_id).runtime_data
    assert runtime.stats["total_cycles"] == 1
    assert runtime.stats["last_energy"] == 0.5
    assert not runtime.stats["enabled"]
    assert not runtime.available
    await restored.config_entries.async_remove(entry.entry_id)
    assert not (tmp_path / ".storage" / f"devicemaker.{entry.entry_id}").exists()
    await restored.async_stop(force=True)


@pytest.mark.asyncio
async def test_saved_reading_age_no_longer_interrupts_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass = await load_core(tmp_path)
    source = "sensor.dryer_power"
    attrs = {"device_class": "power", "unit_of_measurement": "W"}
    hass.states.async_set(source, "0", attrs)
    flow = hass.config_entries.flow
    result = await flow.async_init("devicemaker", context={"source": "user"})
    result = await flow.async_configure(result["flow_id"], {"mode": "dryer"})
    result = await flow.async_configure(
        result["flow_id"],
        {
            "name": "Dryer",
            "source": source,
        },
    )
    entry = result["result"]
    await hass.async_block_till_done()
    await set_limits(
        hass,
        entry,
        start_watts=40,
        stop_watts=2,
        start_delay=30,
        stop_delay=0,
    )
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "max_age": 5}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert "max_age" not in entry.options
    hass.states.async_set(source, "80", attrs)
    await hass.async_block_till_done()
    assert entry.runtime_data.detector.pending == "active"
    later = hass.loop.time() + 40
    wall = dt_util.utcnow() + timedelta(seconds=40)
    with monkeypatch.context() as clock:
        clock.setattr(hass.loop, "time", lambda: later)
        clock.setattr(dt_util, "utcnow", lambda: wall)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert entry.runtime_data.available
        assert entry.runtime_data.detector.state == "active"
        assert entry.runtime_data.detector.pending is None
    hass.states.async_set(source, "unavailable", attrs)
    await hass.async_block_till_done()
    assert not entry.runtime_data.available
    assert entry.runtime_data.stats["total_cycles"] == 0
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop(force=True)
