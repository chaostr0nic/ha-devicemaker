"""Inputs and settings shared by configuration and the runtime."""

PROFILES = (
    "wood_stove",
    "shower",
    "washing_machine",
    "dryer",
    "dishwasher",
    "cooktop",
    "pc",
)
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
            # The user selects the detector's alarm output. Some integrations
            # expose it as a generic safety or unclassified binary sensor.
            "co_alarm": ("binary_sensor", None),
        }
    if mode == "shower":
        return {
            "source": ("sensor", "humidity"),
            "window": ("binary_sensor", None),
            "fan": ("fan", None),
            "temperature": ("sensor", "temperature"),
        }
    if mode == "cooktop":
        # Existing entries use "source" for the extractor smart plug.
        return {
            "direct_power": ("sensor", "power"),
            "source": ("sensor", "power"),
            "energy": ("sensor", "energy"),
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
    if mode == "pc":
        bindings["socket"] = ("switch", None)
    if mode in LAUNDRY:
        bindings["unload_source"] = ("binary_sensor", None)
    return bindings
