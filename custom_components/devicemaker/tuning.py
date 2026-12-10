"""Defaults, editable limits and validation for device-page controls."""

from collections.abc import Mapping
from itertools import pairwise
from math import isfinite
from typing import Any

from .hood import DEFAULTS as HOOD_DEFAULTS
from .hood import LIMITS
from .stove import STOVE_THRESHOLDS

PROFILE_DEFAULTS = {
    "shower": {
        "rise_rate": 2,
        "trend_seconds": 180,
        "start_delay": 30,
        "end_rate": 0,
        "stop_delay": 60,
        "dry_margin": 3,
    },
    "dryer": {
        "start_watts": 20,
        "start_delay": 30,
        "stop_watts": 5,
        "stop_delay": 300,
        "finished_hold": 300,
    },
    "washing_machine": {
        "start_watts": 10,
        "start_delay": 0,
        "stop_watts": 5,
        "stop_delay": 120,
        "finished_hold": 300,
    },
    "cooktop": {
        "start_watts": 20,
        "start_delay": 0,
        "stop_watts": 5,
        "stop_delay": 10,
    },
    "dishwasher": {
        "eco_final_watts": 16,
        "start_watts": 10,
        "start_delay": 30,
        "stop_watts": 1,
        "stop_delay": 120,
        "finished_hold": 300,
    },
}

# Optional limits stay unset until edited. Resetting a pair removes both
# sides, so an incomplete range can never reach the detector.
OPTIONAL_GROUPS = {
    "minimum_temperature": ("minimum_temperature",),
    "baseline_seconds": ("baseline_seconds",),
    "drying_phase": ("drying_watts", "drying_start_delay", "drying_duration"),
    "drying_duration": ("drying_duration",),
    "hood_light": ("light_min_watts", "light_max_watts"),
}


def initial_options(data: Mapping, saved: Mapping | None) -> dict[str, Any]:
    mode = data.get("mode", data["profile"])
    options = dict(PROFILE_DEFAULTS.get(mode, {}))
    if mode == "cooktop":
        options.update(HOOD_DEFAULTS, hood_settle=5, hood_run_delay=120)
    if mode == "wood_stove":
        options.update(STOVE_THRESHOLDS)
    if mode == "washing_machine_binary":
        options["finished_hold"] = PROFILE_DEFAULTS["washing_machine"]["finished_hold"]
    if mode == "dishwasher":
        options.update(wait_for_drying=saved is None, drying_delay=600)
        if saved is None:
            options.update(eco_pattern=True, drying_watts=3, drying_start_delay=300)
    options.update(saved or {})
    options.pop("max_age", None)
    if mode == "pc":
        if "socket" in data:
            options.setdefault("socket_cutoff", 1)
        else:
            options.pop("socket_cutoff", None)
            options.pop("auto_socket_off", None)
    if mode == "cooktop" and saved is not None and "hood_run_delay" not in saved:
        # Older entries used their sole power input and start delay for the hood.
        old_start = options["start_watts"]
        options["hood_speed_1"] = old_start
        options["hood_light_watts"] = min(options["hood_light_watts"], old_start / 2)
        options["hood_speed_2"] = max(options["hood_speed_2"], old_start + 1)
        options["hood_speed_3"] = max(
            options["hood_speed_3"], options["hood_speed_2"] + 1
        )
        if saved.get("start_delay", 300) != 300:
            options["hood_run_delay"] = saved["start_delay"]
        for key in ("start_watts", "stop_watts", "start_delay"):
            options[key] = PROFILE_DEFAULTS[mode][key]
    if mode == "washing_machine_binary":
        for key in ("start_watts", "stop_watts", "start_delay", "stop_delay"):
            options.pop(key, None)
    if "outdoor_source" in data:
        options.setdefault("outdoor_cutoff", 18)
    else:
        options.pop("outdoor_cutoff", None)
    if "season_source" in data:
        options.setdefault("allowed_seasons", ["autumn", "winter"])
    else:
        options.pop("allowed_seasons", None)
    return options


def reset_groups(mode: str, data: Mapping, options: Mapping) -> list[str]:
    groups: list[str] = []
    if mode == "wood_stove" and not data.get("room_sources"):
        groups.append("minimum_temperature")
    elif mode == "dishwasher":
        groups.extend(("drying_phase", "drying_duration"))
    elif mode == "shower":
        groups.append("baseline_seconds")
    elif mode == "cooktop" and "source" in data and "light_min_watts" in options:
        groups.append("hood_light")
    return groups


def number_keys(data: Mapping, options: Mapping) -> list[str]:
    mode = data.get("mode", data["profile"])
    keys = list(initial_options(data, None))
    if mode == "cooktop":
        if "direct_power" not in data:
            keys = [
                k for k in keys if k not in ("start_watts", "stop_watts", "start_delay")
            ]
        else:
            keys.remove("hood_run_delay")
        if "source" not in data:
            keys = [k for k in keys if k not in (*LIMITS, "hood_settle")]
    if mode == "wood_stove" and not data.get("room_sources"):
        keys.remove("off_delta")
        keys.remove("burn_delta")
    for group in reset_groups(mode, data, options):
        keys.extend(OPTIONAL_GROUPS[group])
    return list(
        dict.fromkeys(
            k
            for k in keys
            if k not in ("wait_for_drying", "eco_pattern", "allowed_seasons")
        )
    )


def updated_limits(options: Mapping, key: str, value: float) -> dict:
    """Build and validate a full replacement before changing persisted state."""
    updated = {**options, key: value}
    if key in LIMITS and any(updated[a] >= updated[b] for a, b in pairwise(LIMITS)):
        raise ValueError("hood_order")
    if not isfinite(value):
        raise ValueError("invalid_setting")
    if key in ("drying_watts", "drying_start_delay", "drying_duration"):
        updated.setdefault("drying_watts", updated["stop_watts"])
        updated.setdefault("drying_start_delay", 60)
    if key in ("light_min_watts", "light_max_watts"):
        updated.setdefault("light_min_watts", value)
        updated.setdefault("light_max_watts", value)
    if "start_watts" in updated and updated["start_watts"] <= updated["stop_watts"]:
        raise ValueError("threshold_order")
    if (
        "drying_watts" in updated
        and not updated["stop_watts"]
        <= updated["drying_watts"]
        < updated["start_watts"]
    ):
        raise ValueError("drying_range")
    if (
        "light_min_watts" in updated
        and updated["light_min_watts"] > updated["light_max_watts"]
    ):
        raise ValueError("light_range")
    return updated
