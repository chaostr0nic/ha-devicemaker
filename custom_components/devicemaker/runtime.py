"""Home Assistant event, deadline and storage adapter for one detector."""

from datetime import datetime, timedelta
from math import isfinite
from statistics import mean
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_STATE_REPORTED
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_entity_registry_updated_event,
    async_track_state_change_event,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    EnergyConverter,
    PowerConverter,
    TemperatureConverter,
)

from .const import DOMAIN
from .deadline import TransitionDeadline
from .detection import Detector
from .hood import LEVELS, LIMITS, Hood
from .profiles import LAUNDRY, inputs
from .stove import (
    SEASONS,
    STOVE_THRESHOLDS,
    StoveTrend,
    single_sensor_decision,
    stove_decision,
)

STOVE_GRACE_SECONDS = 300


def reading(state: State | None, kind: str | None) -> float | None:
    if state is None or state.attributes.get("restored"):
        return None
    if kind is None:
        return {"on": 1.0, "off": 0.0}.get(state.state)
    if kind == "weather_temperature":
        if state.state in ("unknown", "unavailable"):
            return None
        raw = state.attributes.get("temperature")
        unit = state.attributes.get("temperature_unit")
        kind = "temperature"
    elif state.attributes.get("device_class") != kind:
        return None
    else:
        raw = state.state
        unit = state.attributes.get("unit_of_measurement")
    try:
        value = float(raw)
        if not isfinite(value):
            return None
        if kind == "humidity":
            return value if unit == "%" and 0 <= value <= 100 else None
        converter, target = {
            "energy": (EnergyConverter, "kWh"),
            "power": (PowerConverter, "W"),
            "temperature": (TemperatureConverter, "°C"),
        }[kind]
        if unit not in converter.VALID_UNITS:
            return None
        converted = converter.convert(value, unit, target)
        if not isfinite(converted) or (kind in ("energy", "power") and converted < 0):
            return None
        return converted
    except (ValueError, TypeError):
        return None


class DeviceRuntime:
    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, added_at: datetime
    ) -> None:
        self.hass = hass
        self.added_at = added_at
        self.entry = entry
        self.mode = entry.data.get("mode", entry.data["profile"])
        self.detector = Detector(self.mode, entry.options)
        self.hood = (
            Hood() if self.mode == "cooktop" and "source" in entry.data else None
        )
        self.indirect_cooktop = (
            self.hood is not None and "direct_power" not in entry.data
        )
        self.room_keys = {
            f"room_{index}": reference
            for index, reference in enumerate(entry.data.get("room_sources", ()))
        }
        self.stove_trend = StoveTrend()
        self.reason = "source_unavailable"
        self.stove_cycle_open = False
        self.stove_gap_since: float | None = None
        self.missing_stove_inputs: list[str] = []
        self.burning_seconds: float | None = None
        self.burn_began: float | None = None
        self.transition_due: float | None = None
        self.transition_at: datetime | None = None
        self.drying_end: datetime | None = None
        self.deadline = TransitionDeadline(hass)
        self.signal = f"{DOMAIN}_{entry.entry_id}"
        self.store = Store[dict[str, Any]](hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.stats: dict[str, Any] = {
            "total_cycles": 0,
            "total_runtime": 0.0,
            "enabled": True,
        }
        self.sources: dict[str, str] = {}
        self.states: dict[str, State | None] = {}
        self.values: dict[str, float | None] = {}
        self.available = False
        self.started: float | None = None
        self.observed_idle = False
        self.energy_start: float | None = None
        self.previous_energy: float | None = None
        self.ventilation_since: float | None = None
        self.ventilation_was_off = False
        self.ventilated: bool | None = None
        self.closed = False

    async def start(self) -> None:
        self.stats.update(await self.store.async_load() or {})
        if self.stats.get("open_burn"):
            # Only recorded observation time survives a restart, never the gap.
            self._archive_burn("interrupted")
        self.ventilated = self.stats.get("ventilated")
        registry = er.async_get(self.hass)
        bindings = {
            key: self.entry.data[key]
            for key in inputs(self.mode)
            if key in self.entry.data
        }
        bindings.update(self.room_keys)
        for key, reference in bindings.items():
            if source := er.async_resolve_entity_id(registry, reference):
                self.sources[key] = source
                self.states[source] = self.hass.states.get(source)

        @callback
        def registry_changed(_: Event) -> None:
            if any(
                er.async_resolve_entity_id(registry, bindings[k]) != v
                for k, v in self.sources.items()
            ):
                self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

        @callback
        def changed(event: Event) -> None:
            source = event.data["entity_id"]
            if (
                source == self.sources.get("unload_source")
                and reading(event.data.get("old_state"), None) == 0
                and reading(event.data.get("new_state"), None) == 1
            ):
                self.acknowledge_unload()
            self.states[source] = (
                event.data["new_state"]
                if "new_state" in event.data
                else self.hass.states.get(source)
            )
            state = self.states[source]
            if (
                source == self.sources.get("source")
                and "socket" in self.sources
                and self.entry.options.get("auto_socket_off")
                and event.data.get("new_state") is not None
            ):
                self._pc_power_changed(
                    event.data.get("old_state"), event.data["new_state"]
                )
            self.evaluate(
                sample=source
                in (
                    self.sources.get("direct_power", self.sources.get("source")),
                    self.sources.get("activity_source"),
                ),
                reported_at=state.last_reported if state else None,
            )

        if self.sources:
            self.entry.async_on_unload(
                async_track_state_change_event(
                    self.hass, self.sources.values(), changed
                )
            )
            self.entry.async_on_unload(
                async_track_entity_registry_updated_event(
                    self.hass, self.sources.values(), registry_changed
                )
            )

            @callback
            def primary_report(data: dict[str, Any]) -> bool:
                if self.mode == "wood_stove":
                    return data["entity_id"] in self.sources.values()
                return (
                    self.mode == "shower" or "max_age" in self.entry.options
                ) and data["entity_id"] in (
                    self.sources.get("source"),
                    self.sources.get("direct_power"),
                )

            self.entry.async_on_unload(
                self.hass.bus.async_listen(
                    EVENT_STATE_REPORTED, changed, event_filter=primary_report
                )
            )
        self.entry.async_on_unload(self.close)
        if (
            self.stats.get("last_end")
            and self.stats.get("last_start", "") <= self.stats["last_end"]
            and "finished_hold" in self.entry.options
        ):
            elapsed = (
                dt_util.utcnow() - datetime.fromisoformat(self.stats["last_end"])
            ).total_seconds()
            remaining = self.entry.options["finished_hold"] - elapsed
            if 0 <= elapsed and remaining > 0:
                self.detector.state = "finished"
                self.detector.finished_until = self.hass.loop.time() + remaining
        self.evaluate(sample=True)

    def _pc_power_changed(self, old: State | None, new: State) -> None:
        """Only a live falling power edge may request socket shutdown."""
        before, after = reading(old, "power"), reading(new, "power")
        limit = self.entry.options["socket_cutoff"]
        if (
            old is None
            or before is None
            or after is None
            or not after < limit <= before
        ):
            return
        socket_id = self.sources["socket"]
        socket = self.hass.states.get(socket_id)
        if (
            socket is None
            or reading(socket, None) != 1
            or socket.last_changed > old.last_reported
        ):
            return
        max_age = self.entry.options.get("max_age")
        if (
            max_age is not None
            and (new.last_reported - old.last_reported).total_seconds() >= max_age
        ):
            return

        async def turn_off() -> None:
            if (
                not self.closed
                and self.stats["enabled"]
                and self.entry.options.get("auto_socket_off")
                and self.entry.options["socket_cutoff"] == limit
                and self.hass.states.get(socket_id) is socket
                and self.hass.states.get(new.entity_id) is new
            ):
                await self.hass.services.async_call(
                    "switch", "turn_off", target={"entity_id": socket_id}, blocking=True
                )

        self.entry.async_create_task(self.hass, turn_off(), "PC socket shutdown")

    @callback
    def close(self) -> None:
        if not self.closed and self.burn_began is not None:
            if self.stove_gap_since is not None:
                self._archive_burn("interrupted")
            else:
                self._record_burn(
                    self.hass.loop.time(), dt_util.utcnow(), "interrupted"
                )
        self.closed = True
        self.deadline.cancel()

    @callback
    def save(self) -> None:
        self.store.async_delay_save(lambda: dict(self.stats), 1)

    @callback
    def acknowledge_unload(self) -> None:
        if self.stats.get("needs_unloading"):
            self.stats["needs_unloading"] = False
            self.save()
            async_dispatcher_send(self.hass, self.signal)

    @callback
    def enable(self, enabled: bool) -> None:
        if enabled == self.stats["enabled"]:
            return
        self.stats["enabled"] = enabled
        self.save()
        self.evaluate(sample=True)

    @callback
    def apply_options(self, options: dict[str, Any]) -> None:
        """Commit a validated edit without unloading or losing an observed cycle."""
        old = self.entry.options
        changed = {
            k for k in old.keys() | options.keys() if old.get(k) != options.get(k)
        }
        if not changed or self.closed:
            return
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self.detector.settings = self.entry.options
        if self.hood is not None and changed.intersection(
            (*LIMITS, "hood_settle", "light_min_watts", "light_max_watts")
        ):
            self.hood.candidate = self.hood.due = None
        if changed & {
            "start_delay",
            "hood_run_delay",
            "stop_delay",
            "start_watts",
            "stop_watts",
            "drying_delay",
            "wait_for_drying",
            "light_min_watts",
            "light_max_watts",
            "trend_seconds",
            "rise_rate",
            "end_rate",
        }:
            self.detector.clear_candidate()
        if changed & {"drying_watts", "drying_start_delay"}:
            self.detector.drying = False
            self.detector.drying_start_due = None
            self.drying_end = None
        if "drying_duration" in changed:
            self.drying_end = None
        if "finished_hold" in changed and self.detector.finished_until is not None:
            self.detector.finished_until += (
                options["finished_hold"] - old["finished_hold"]
            )
        self.evaluate()

    @callback
    def evaluate(
        self, *, sample: bool = False, reported_at: datetime | None = None
    ) -> None:
        if self.closed:
            return
        now = self.hass.loop.time()
        wall = dt_util.utcnow()
        delays: list[float] = []
        self.deadline.cancel()
        for key, source in self.sources.items():
            state = self.states[source]
            if key == "season_source":
                continue  # Categorical input, read directly by _stove_override.
            kind = "temperature" if key in self.room_keys else inputs(self.mode)[key][1]
            if key == "outdoor_source" and source.startswith("weather."):
                kind = "weather_temperature"
            self.values[key] = reading(state, kind)
            if (
                (
                    key in ("source", "direct_power", "outdoor_source")
                    or key in self.room_keys
                )
                and state
                and self.values[key] is not None
                and "max_age" in self.entry.options
            ):
                remaining = (
                    self.entry.options["max_age"]
                    - (wall - state.last_reported).total_seconds()
                )
                if remaining > 0:
                    delays.append(remaining)
                else:
                    self.values[key] = None
        value = self.values.get(
            "direct_power" if "direct_power" in self.entry.data else "source"
        )
        if self.hood is not None:
            watts = self.values.get("source")
            if watts is None or not self.stats["enabled"]:
                self.hood = Hood()
            else:
                self.hood.update(watts, now, self.entry.options)
                if self.hood.due is not None:
                    delays.append(self.hood.due - now)
            if self.indirect_cooktop and self.hood.level is None:
                value = None
        self.available = bool(self.stats["enabled"]) and value is not None
        if (
            "activity_source" in self.entry.data
            and self.values.get("activity_source") is None
        ):
            self.available = False
        override = None
        if self.mode == "wood_stove":
            rooms = [self.values.get(key) for key in self.room_keys]
            usable = [v for v in rooms if v is not None]
            room = mean(usable) if rooms and len(usable) == len(rooms) else None
            self.values["room_temperature"] = room
            self.values["ceiling_temperature"] = value
            self.values["temperature_delta"] = (
                value - room if value is not None and room is not None else None
            )
            if self.room_keys:
                self.available = self.available and room is not None
            if self.stats["enabled"]:
                override = self._stove_override()
            self.missing_stove_inputs = [
                self.sources.get(key, key)
                for key in ("source", *self.room_keys)
                if self.values.get(key) is None
            ]
            if override in (
                (False, "outdoor_unavailable"),
                (False, "season_unavailable"),
            ):
                key = (
                    "outdoor_source"
                    if override[1] == "outdoor_unavailable"
                    else "season_source"
                )
                self.missing_stove_inputs.append(self.sources.get(key, key))
            if value is None:
                self.stove_trend = StoveTrend()
            elif sample and self.stats["enabled"] and override is None:
                self.stove_trend.report((reported_at or wall).timestamp(), value)
            waiting = not self.available or (
                self.stove_trend.rate is None and not self._below_off_difference()
            )
            if self._hold_stove_state(now, wall, waiting, override, delays):
                self.deadline.schedule(timedelta(seconds=min(delays)), self.evaluate)
                async_dispatcher_send(self.hass, self.signal)
                return
        if not self.available or override is not None:
            self.detector = Detector(self.mode, self.entry.options)
            if override is not None:
                self.available, self.reason = override
            else:
                self.reason = (
                    "source_unavailable"
                    if self.stats["enabled"]
                    else "detection_disabled"
                )
                if (
                    self.indirect_cooktop
                    and self.stats["enabled"]
                    and self.values.get("source") is not None
                ):
                    self.reason = "confirming_hood_level"
            if self.burn_began is not None:
                self._record_burn(now, wall, self.reason)
            self.started = self.energy_start = None
            self.observed_idle = False
            if self.mode == "wood_stove":
                self.stove_trend = StoveTrend()
                self.stove_cycle_open = False
                self.burning_seconds = None
        elif self.mode == "wood_stove":
            assert value is not None
            self._update_stove(now, wall)
        else:
            assert value is not None
            self._update_cycle(value, now, wall, sample)
            if self.detector.due is not None:
                delays.append(max(0, self.detector.due - now))
        # Convert once per candidate, rather than moving the wall-clock timestamp
        # by a few microseconds on every power report.
        if self.transition_due != self.detector.candidate_due:
            self.transition_due = self.detector.candidate_due
            self.transition_at = (
                wall + timedelta(seconds=self.transition_due - now)
                if self.transition_due is not None
                else None
            )
        if not self.detector.drying:
            self.drying_end = None
        elif self.drying_end is None and "drying_duration" in self.entry.options:
            self.drying_end = wall + timedelta(
                seconds=self.entry.options["drying_duration"]
            )
        if "window" in self.entry.data or "fan" in self.entry.data:
            self._update_ventilation(now)
        if (
            self.started is not None
            or self.burn_began is not None
            or (self.mode == "shower" and self.stats.get("last_end"))
        ):
            delays.append(60)
        if delays:
            self.deadline.schedule(timedelta(seconds=min(delays)), self.evaluate)
        async_dispatcher_send(self.hass, self.signal)

    def _below_off_difference(self) -> bool:
        delta = self.values.get("temperature_delta")
        return delta is not None and delta < self.entry.options.get(
            "off_delta", STOVE_THRESHOLDS["off_delta"]
        )

    def _hold_stove_state(
        self,
        now: float,
        wall: datetime,
        waiting: bool,
        override: tuple[bool, str] | None,
        delays: list[float],
    ) -> bool:
        """Freeze only a confirmed thermal state; never charge time without inputs."""
        can_hold = self.stats["enabled"] and override is None
        if self.stove_gap_since is None:
            if not (
                waiting and can_hold and (self.stove_cycle_open or self.observed_idle)
            ):
                return False
            self.stove_gap_since = now
            if self.started is not None:
                assert self.burning_seconds is not None
                self.burning_seconds += now - self.started
                self.started = None
            if self.burn_began is not None:
                self._record_burn(now, wall, None)
        elapsed = now - self.stove_gap_since
        if can_hold and elapsed < STOVE_GRACE_SECONDS:
            if waiting:
                self.available = True
                self.reason = "holding_stove_state"
                delays.append(STOVE_GRACE_SECONDS - elapsed)
                return True
            if self.burn_began is not None:
                self.burn_began += elapsed
        else:
            if self.burn_began is not None:
                self._archive_burn("interrupted")
            self.burn_began = self.burning_seconds = None
            self.observed_idle = self.stove_cycle_open = False
            self.detector.state = "unknown"
        self.stove_gap_since = None
        return False

    def _stove_override(self) -> tuple[bool, str] | None:
        """Return availability and reason when a gate overrides thermal detection."""
        if "outdoor_source" in self.entry.data:
            outdoor = self.values.get("outdoor_source")
            if outdoor is None:
                return False, "outdoor_unavailable"
            if outdoor >= self.entry.options["outdoor_cutoff"]:
                return True, "outdoor_cutoff"
        if "season_source" in self.entry.data and not self.stove_cycle_open:
            season = self.states.get(self.sources.get("season_source", ""))
            if (
                not season
                or season.attributes.get("restored")
                or season.state not in SEASONS
            ):
                return False, "season_unavailable"
            if season.state not in self.entry.options["allowed_seasons"]:
                return True, "season_excluded"
        return None

    def _update_stove(self, now: float, wall: datetime) -> None:
        rate = self.stove_trend.rate
        delta = self.values["temperature_delta"]
        if self._below_off_difference():
            state, self.reason = "off", "below_off_difference"
        elif rate is None:
            self.detector.state = "unknown"
            self.reason = "waiting_for_trend"
            return
        elif self.room_keys:
            assert delta is not None
            state, self.reason = stove_decision(delta, rate, self.entry.options)
        else:
            temperature = self.values["ceiling_temperature"]
            assert temperature is not None
            state, self.reason = single_sensor_decision(
                temperature, rate, self.detector.state, self.entry.options
            )
        self.detector.state = state
        if state == "active":
            self.stove_cycle_open = True
        if state == "active" and self.started is None and self.observed_idle:
            if self.burning_seconds is None:
                self.burning_seconds = 0.0
                self.burn_began = now
                self.stats["last_start"] = wall.isoformat()
                self.save()
            self.started = now
        elif state != "active" and self.started is not None:
            assert self.burning_seconds is not None
            self.burning_seconds += now - self.started
            self.started = None
        if self.burn_began is not None:
            self._record_burn(now, wall, "completed" if state == "off" else None)
        if state == "off":
            self.stove_cycle_open = False
            self.observed_idle = True
            if self.burning_seconds is not None:
                self.stats["last_runtime"] = self.burning_seconds
                self.stats["total_runtime"] += self.burning_seconds
                self.stats["total_cycles"] += 1
                self.stats["last_end"] = wall.isoformat()
                self.burning_seconds = None
                self.save()

    def _record_burn(self, now: float, wall: datetime, outcome: str | None) -> None:
        """Checkpoint observed intervals; close the record without changing totals."""
        assert self.burn_began is not None and self.burning_seconds is not None
        burning = self.burning_seconds
        if self.started is not None:
            burning += now - self.started
        self.stats["open_burn"] = {
            "start": self.stats["last_start"],
            "end": wall.isoformat(),
            "burning_seconds": round(burning, 2),
            "cooldown_seconds": round(max(0, now - self.burn_began - burning), 2),
        }
        if outcome is not None:
            self._archive_burn(outcome)
            self.burn_began = None
        else:
            self.save()

    def _archive_burn(self, outcome: str) -> None:
        record = self.stats.pop("open_burn")
        record["outcome"] = outcome
        self.stats["burn_history"] = [record, *self.stats.get("burn_history", ())][:20]
        self.save()

    def _update_cycle(
        self, value: float, now: float, wall: datetime, sample: bool
    ) -> None:
        # Resume drying against the actual pre-shower baseline, rather than
        # learning the still-humid room as idle after restart or source loss.
        if (
            self.mode == "shower"
            and self.detector.baseline is None
            and "post_shower_baseline" in self.stats
        ):
            self.detector.baseline = self.stats["post_shower_baseline"]
            self.detector.state = "drying"
        previous = self.detector.state
        candidate_since = (
            self.detector.since if self.detector.pending == "active" else now
        )
        was_confirming = self.detector.pending == "active"
        activity_on = self.values.get("activity_source") == 1
        if self.indirect_cooktop:
            assert self.hood is not None and self.hood.level is not None
            running = self.hood.level in LEVELS[2:]
            self.detector.update_from_hood(running, self.hood.fan_since, now)
            if running and self.hood.fan_since is not None:
                candidate_since = self.hood.fan_since
            if not running:
                self.observed_idle = True
        else:
            self.detector.update(value, now, sample=sample, activity_on=activity_on)
        if (
            self.mode == "shower"
            and self.detector.state == "drying"
            and previous == "active"
        ):
            baseline = self.detector.baseline
            if (
                baseline is not None
                and value > baseline + self.entry.options["dry_margin"]
            ):
                self.stats["post_shower_baseline"] = baseline
                self.save()
        if self.detector.state == "off" and "post_shower_baseline" in self.stats:
            del self.stats["post_shower_baseline"]
            self.save()
        if (
            self.mode in LAUNDRY
            and previous != "active"
            and self.detector.state == "active"
        ):
            self.acknowledge_unload()
        if (
            sample
            and not self.indirect_cooktop
            and self.detector.state in ("off", "finished")
            and self.detector.idle_input(value, activity_on)
        ):
            self.observed_idle = True
        energy = self.values.get("energy")
        if self.previous_energy is not None and (
            energy is None or energy < self.previous_energy
        ):
            self.energy_start = None
        self.previous_energy = energy
        if (
            self.mode == "cooktop"
            and self.detector.pending == "active"
            and not was_confirming
        ):
            self.energy_start = energy
        if (
            self.detector.state == "active"
            and previous != "active"
            and self.observed_idle
        ):
            self.started = candidate_since if self.mode == "cooktop" else now
            if self.mode != "cooktop" or not was_confirming:
                self.energy_start = energy
            self.stats["last_start"] = (
                wall - timedelta(seconds=now - self.started)
            ).isoformat()
            self.save()
        if previous != "active" or self.detector.state == "active":
            return
        if self.started is None:
            # First seen while active: never report a completed cycle across a gap.
            if self.mode != "shower":
                self.detector.state = "off"
                self.detector.finished_until = None
                self.observed_idle = True
            return
        duration = max(0, now - self.started)
        self.stats["last_runtime"] = duration
        self.stats["total_runtime"] += duration
        self.stats["total_cycles"] += 1
        if self.mode in LAUNDRY:
            self.stats["needs_unloading"] = True
        self.stats["last_end"] = wall.isoformat()
        self.stats["last_energy"] = (
            energy - self.energy_start
            if energy is not None and self.energy_start is not None
            else None
        )
        self.started = self.energy_start = None
        if self.mode == "shower":
            self.ventilated = self.ventilation_active
            self.stats["ventilated"] = self.ventilated
        self.save()

    @property
    def ventilation_active(self) -> bool | None:
        readings = [
            self.values.get(k) for k in ("window", "fan") if k in self.entry.data
        ]
        if 1 in readings:
            return True
        return False if readings and None not in readings else None

    def _update_ventilation(self, now: float) -> None:
        active = self.ventilation_active
        if active:
            if self.ventilation_since is None and self.ventilation_was_off:
                self.ventilation_since = now
            if self.stats.get("last_end") and not self.ventilated:
                self.ventilated = True
                self.stats["ventilated"] = True
                self.save()
        else:
            if active is False and self.ventilation_since is not None:
                self.stats["last_ventilation_duration"] = now - self.ventilation_since
                self.save()
            self.ventilation_since = None
        self.ventilation_was_off = active is False

    def sensor_value(self, key: str) -> Any:
        if key == "added_at":
            return self.added_at
        if key == "hood_status":
            return self.hood.level if self.hood is not None else None
        if key == "drying_estimated_end":
            return self.drying_end
        if key == "transition_at":
            return self.transition_at
        if key == "burn_history":
            history = self.stats.get("burn_history")
            if not history:
                return "empty"
            return (
                "completed" if history[0]["outcome"] == "completed" else "interrupted"
            )
        if key == "baseline_humidity":
            return self.detector.baseline
        if key == "humidity_excess":
            humidity = self.values.get("source")
            if humidity is None or self.detector.baseline is None:
                return None
            return humidity - self.detector.baseline
        if key in ("status", "detection_reason"):
            if "co_alarm" in self.entry.data:
                alarm = self.values.get("co_alarm")
                if alarm is None:
                    return "alarm_unavailable" if key == "detection_reason" else None
                if alarm == 1:
                    return "co_alarm"
            if key == "detection_reason":
                if self.mode == "wood_stove" or not self.available:
                    return self.reason
                return self.detector.activity_reason()
            if self.mode == "dishwasher" and self.detector.drying and self.available:
                return "drying"
            return (
                self.detector.state
                if self.available and self.detector.state != "unknown"
                else None
            )
        if key in ("temperature_rate", "humidity_rate"):
            if not self.stats["enabled"] or self.values.get("source") is None:
                return None
            rate = (
                self.stove_trend.rate
                if key == "temperature_rate"
                else self.detector.rate
            )
            return rate if rate is not None else 0.0
        if key == "current_runtime":
            if self.burning_seconds is not None:
                return self.burning_seconds + (
                    self.hass.loop.time() - self.started
                    if self.started is not None
                    else 0
                )
            if self.detector.state == "unknown":
                return None
            return (
                self.hass.loop.time() - self.started
                if self.started is not None
                else (0 if self.available and self.detector.state != "active" else None)
            )
        if key in ("last_start", "last_end"):
            return (
                dt_util.parse_datetime(self.stats[key]) if self.stats.get(key) else None
            )
        if key == "since_shower":
            end: datetime | None = self.sensor_value("last_end")
            return (dt_util.utcnow() - end).total_seconds() if end else None
        if key in self.values:
            return self.values[key]
        return self.stats.get(key)
