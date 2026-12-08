"""Inputs and settings shared by configuration and the runtime."""

PROFILES = ("wood_stove", "shower", "washing_machine", "dryer", "dishwasher", "cooktop")
APPLIANCES = ("washing_machine", "dryer", "dishwasher")
LAUNDRY = ("washing_machine", "washing_machine_binary", "dryer")


def profile_for(mode: str) -> str:
    return "washing_machine" if mode == "washing_machine_binary" else mode


def inputs(mode: str) -> dict[str, tuple[str, str | None]]:
    if mode == "wood_stove":
        return {
            "source": ("sensor", "temperature"),
            "season_source": ("sensor", None),
            "outdoor_source": ("sensor", "temperature"),
            "co_alarm": ("binary_sensor", "carbon_monoxide"),
        }
    if mode == "shower":
        return {
            "source": ("sensor", "humidity"),
            "window": ("binary_sensor", None),
            "fan": ("fan", None),
            "temperature": ("sensor", "temperature"),
        }
    source = (
        ("binary_sensor", None)
        if mode == "washing_machine_binary"
        else ("sensor", "power")
    )
    bindings = {"source": source}
    if mode == "washing_machine":
        bindings["activity_source"] = ("binary_sensor", None)
    bindings["energy"] = ("sensor", "energy")
    if mode in LAUNDRY:
        bindings["unload_source"] = ("binary_sensor", None)
    return bindings


def settings(mode: str) -> tuple[str, ...]:
    if mode == "wood_stove":
        return ()
    if mode == "shower":
        return (
            "rise_rate",
            "trend_seconds",
            "start_delay",
            "end_rate",
            "stop_delay",
            "dry_margin",
        )
    if mode == "washing_machine_binary":
        return ("finished_hold",)
    common = ("start_watts", "stop_watts", "start_delay", "stop_delay")
    return common if mode == "cooktop" else (*common, "finished_hold")
