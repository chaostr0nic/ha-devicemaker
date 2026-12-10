"""Activity detection using supplied measurements and monotonic time only."""

from collections import deque
from collections.abc import Mapping
from math import exp

from .profiles import APPLIANCES, profile_for


class Detector:
    """Track one confirmed state and at most one sustained candidate."""

    def __init__(self, mode: str, settings: Mapping[str, float]) -> None:
        self.mode = mode
        self.settings = settings
        self.state = "off"
        self.pending: str | None = None
        self.since = 0.0
        self.candidate_due: float | None = None
        self.finished_until: float | None = None
        self.samples: deque[tuple[float, float]] = deque()
        self.baseline: float | None = None
        self.last_humidity_sample: float | None = None
        self.rate: float | None = None
        self.drying = False
        self.drying_start_due: float | None = None
        self.eco_heat_groups = 0
        self.eco_heat_gap: float | None = None
        self.eco_final_pulse = False

    def reset_eco(self) -> None:
        self.eco_heat_groups = 0
        self.eco_heat_gap = None
        self.eco_final_pulse = False
        self.drying = False
        self.drying_start_due = None

    def _eco_can_finish(self, watts: float, now: float) -> bool:
        """Recognize the two separated heater groups before the low-power tail."""
        if watts >= 1000:
            if not self.eco_heat_groups or (
                self.eco_heat_gap is not None and now - self.eco_heat_gap >= 600
            ):
                self.eco_heat_groups = min(2, self.eco_heat_groups + 1)
            self.eco_heat_gap = None
        elif self.eco_heat_groups and self.eco_heat_gap is None:
            self.eco_heat_gap = now

        if self.eco_heat_groups < 2 or watts > 20:
            self.drying_start_due = None
            self.drying = self.eco_final_pulse = False
            return False
        if not self.settings.get("wait_for_drying"):
            return True
        if self.drying_start_due is None and not self.drying:
            self.drying_start_due = now + 300
        if self.drying_start_due is not None and now < self.drying_start_due:
            return False
        self.drying_start_due = None
        self.drying = True
        if watts >= self.settings.get("eco_final_watts", 16):
            self.eco_final_pulse = True
            return False
        return self.eco_final_pulse

    def clear_candidate(self) -> None:
        self.pending = self.candidate_due = None

    def activity_reason(self) -> str:
        """Explain the confirmed state or the condition still awaiting confirmation."""
        if self.pending == "active":
            return "confirming_start"
        if self.pending is not None:
            if (
                self.mode == "dishwasher"
                and self.settings.get("wait_for_drying")
                and not self.settings.get("eco_pattern")
            ):
                return "drying_quiet_time"
            return "confirming_stop"
        if (
            self.drying
            and self.settings.get("eco_pattern")
            and not self.eco_final_pulse
        ):
            return "waiting_for_final_pulse"
        if self.state == "finished":
            return "finished_hold"
        if self.mode == "shower":
            if self.state == "drying":
                return "waiting_for_baseline"
            if self.rate is None:
                return "waiting_for_trend"
            return "shower_confirmed" if self.state == "active" else "no_sustained_rise"
        if self.mode == "washing_machine_binary":
            return (
                "activity_input_on" if self.state == "active" else "activity_input_off"
            )
        return "power_cycle_active" if self.state == "active" else "no_confirmed_start"

    @property
    def due(self) -> float | None:
        # A sample exactly one window old is still usable. Re-evaluate just
        # after it leaves the window, even if the source sends nothing else.
        trend_expiry = None
        if self.samples:
            trend_expiry = self.samples[0][0] + self.settings["trend_seconds"] + 1e-6
        return min(
            (
                t
                for t in (
                    self.candidate_due,
                    self.finished_until,
                    trend_expiry,
                    self.drying_start_due,
                )
                if t is not None
            ),
            default=None,
        )

    def idle_input(self, value: float, activity_on: bool = False) -> bool:
        if activity_on:
            return False
        if self.mode == "shower":
            return self.rate is not None and abs(self.rate) < self.settings["rise_rate"]
        return value <= self.settings.get("stop_watts", 0)

    def _confirm(
        self, target: str, delay: float, now: float, since: float | None = None
    ) -> None:
        if self.pending != target:
            self.pending = target
            self.since = now if since is None else since
            self.candidate_due = self.since + delay
        if self.candidate_due is not None and now >= self.candidate_due:
            self.state = target
            self.clear_candidate()
            self.finished_until = None
            if target == "finished":
                self.finished_until = now + self.settings["finished_hold"]

    def update_from_hood(self, running: bool, since: float | None, now: float) -> None:
        if running and self.state != "active":
            self._confirm("active", self.settings["hood_run_delay"], now, since)
        elif not running and self.state == "active":
            self._confirm("off", self.settings["stop_delay"], now)
        else:
            self.clear_candidate()

    def update(
        self,
        value: float,
        now: float,
        *,
        sample: bool = True,
        activity_on: bool = False,
    ) -> None:
        if self.mode == "shower":
            self._shower(value, now, sample)
            return
        binary = self.mode == "washing_machine_binary"
        if self.mode == "pc":
            self.state = "active" if value > 0 else "off"
            return
        start = activity_on or value >= (1 if binary else self.settings["start_watts"])
        stop = self.idle_input(value, activity_on)
        if stop:
            start = False
        eco = self.mode == "dishwasher" and self.settings.get("eco_pattern")
        if eco and value <= 20:
            start = False
        if eco and self.state == "active":
            stop = self._eco_can_finish(value, now) and stop
        if self.state != "active" and start:
            delay = self.settings.get("start_delay", 0)
            self._confirm("active", delay, now)
            if eco and self.state == "active":
                self._eco_can_finish(value, now)
        elif self.state == "active" and stop:
            target = "finished" if profile_for(self.mode) in APPLIANCES else "off"
            delay = self.settings.get("stop_delay", 0)
            if (
                not eco
                and self.mode == "dishwasher"
                and self.settings.get("wait_for_drying")
            ):
                delay = self.settings["drying_delay"]
            if eco and not self.settings.get("wait_for_drying"):
                delay = max(300, delay)
            self._confirm(target, delay, now)
        else:
            self.clear_candidate()
        if self.finished_until is not None and now >= self.finished_until:
            self.finished_until = None
            self.state = "off"
        if eco:
            if self.state != "active":
                self.reset_eco()
        elif (
            self.mode == "dishwasher"
            and "drying_watts" in self.settings
            and self.settings.get("wait_for_drying")
        ):
            if self.state != "active" or value > self.settings["drying_watts"]:
                self.drying = False
                self.drying_start_due = None
            elif not self.drying:
                if self.drying_start_due is None:
                    self.drying_start_due = now + self.settings["drying_start_delay"]
                if now >= self.drying_start_due:
                    self.drying = True
                    self.drying_start_due = None

    def _shower(self, humidity: float, now: float, sample: bool) -> None:
        window = self.settings["trend_seconds"]
        elapsed_sample = (
            max(0, now - self.last_humidity_sample)
            if self.last_humidity_sample is not None
            else 0
        )
        if sample:
            self.samples.append((now, humidity))
            self.last_humidity_sample = now
        while self.samples and self.samples[0][0] < now - window:
            self.samples.popleft()
        self.rate = None
        if self.samples:
            # Compare actual measurements, never manufacture a flat sample on timer expiry.
            first, last = self.samples[0], self.samples[-1]
            elapsed = last[0] - first[0]
            self.rate = (
                (last[1] - first[1]) * 60 / elapsed
                if elapsed > 0 and now - last[0] <= window
                else None
            )
        if self.baseline is None:
            self.baseline = humidity
        if self.state == "drying":
            if humidity <= self.baseline + self.settings["dry_margin"]:
                self.state = "off"
            return
        if self.state == "off":
            if self.rate is not None and self.rate >= self.settings["rise_rate"]:
                self._confirm("active", self.settings["start_delay"], now)
            else:
                self.clear_candidate()
                if sample:
                    adaptation = self.settings.get("baseline_seconds", window)
                    self.baseline += (1 - exp(-elapsed_sample / adaptation)) * (
                        humidity - self.baseline
                    )
        elif self.rate is not None and self.rate <= self.settings["end_rate"]:
            self._confirm("drying", self.settings["stop_delay"], now)
        else:
            self.clear_candidate()
