"""Classify extractor power independently of the cooktop power source."""

from collections.abc import Mapping

LEVELS = ("off", "light", "speed_1", "speed_2", "speed_3")
LIMITS = ("hood_light_watts", "hood_speed_1", "hood_speed_2", "hood_speed_3")
DEFAULTS = dict(zip(LIMITS, (2, 70, 146, 153), strict=True))


class Hood:
    def __init__(self) -> None:
        self.level: str | None = None
        self.candidate: str | None = None
        self.due: float | None = None
        self.fan_since: float | None = None

    def update(self, watts: float, now: float, settings: Mapping) -> None:
        index = sum(watts >= settings[k] for k in LIMITS)
        if (
            "light_min_watts" in settings
            and settings["light_min_watts"] <= watts <= settings["light_max_watts"]
        ):
            index = 1  # Retain previously calibrated light-only bands.
        level = LEVELS[index]
        if index >= 2 and self.fan_since is None:
            self.fan_since = now
        if level == self.level:
            self.candidate = self.due = None
        elif level != self.candidate:
            self.candidate = level
            self.due = now + settings["hood_settle"]
        if self.due is not None and now >= self.due:
            self.level = level
            self.candidate = self.due = None
        if index < 2 and self.level not in LEVELS[2:]:
            self.fan_since = None
