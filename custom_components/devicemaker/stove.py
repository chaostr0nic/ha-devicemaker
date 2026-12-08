"""Wood stove classification from observed ceiling temperature and room offset."""

from collections import deque
from collections.abc import Mapping

SEASONS = ("spring", "summer", "autumn", "winter")

STOVE_THRESHOLDS = {
    "off_delta": 3,
    "burn_rate": 2,
    "cool_rate": -1,
    "burn_delta": 5,
}


class StoveTrend:
    """Time-weighted temperature derivative, as in HA's windowed helper."""

    def __init__(self) -> None:
        self.samples: deque[tuple[float, float]] = deque()
        self.rate: float | None = None

    def report(self, now: float, temperature: float) -> None:
        if self.samples and now <= self.samples[-1][0]:
            return
        self.samples.append((now, temperature))
        window = 1200
        cutoff = now - window
        while len(self.samples) >= 2 and self.samples[1][0] <= cutoff:
            self.samples.popleft()
        if len(self.samples) < 2:
            return
        start, first = self.samples[0]
        if start < cutoff:
            # Interpolate just the segment crossing the window boundary.
            end, second = self.samples[1]
            first += (second - first) * (cutoff - start) / (end - start)
        self.rate = round((temperature - first) * 3600 / window, 2)


def stove_decision(
    delta: float, rate: float, options: Mapping[str, float]
) -> tuple[str, str]:
    if delta < options.get("off_delta", STOVE_THRESHOLDS["off_delta"]):
        return "off", "below_off_difference"
    if rate > options.get("burn_rate", STOVE_THRESHOLDS["burn_rate"]):
        return "active", "temperature_rising"
    if rate < options.get("cool_rate", STOVE_THRESHOLDS["cool_rate"]):
        return "cooldown", "temperature_falling"
    if delta > options.get("burn_delta", STOVE_THRESHOLDS["burn_delta"]):
        return "active", "above_burn_difference"
    return "cooldown", "cooldown_range"


def stove_state(delta: float, rate: float, options: Mapping[str, float]) -> str:
    return stove_decision(delta, rate, options)[0]


def single_sensor_decision(
    temperature: float, rate: float, previous: str, options: Mapping[str, float]
) -> tuple[str, str]:
    minimum = options.get("minimum_temperature")
    if minimum is not None and temperature < minimum:
        return "off", "below_minimum_temperature"
    if rate > options.get("burn_rate", STOVE_THRESHOLDS["burn_rate"]):
        return "active", "temperature_rising"
    if previous in ("active", "cooldown") and rate < options.get(
        "cool_rate", STOVE_THRESHOLDS["cool_rate"]
    ):
        return "cooldown", "temperature_falling"
    if minimum is not None and previous in ("active", "cooldown"):
        return previous, "above_minimum_temperature"
    return "off", "no_heating_trend"
