# DeviceMaker

Know when the laundry is finished, whether the bathroom still needs airing, or when the wood stove is cooling down. DeviceMaker reads sensors you already have in Home Assistant and creates a virtual device with its own status, runtime and cycle history. Detection runs locally. Use the resulting entities in dashboards or as triggers for your own notifications.

## What can I monitor?

| Device | What you need | What Home Assistant can tell you |
| --- | --- | --- |
| PC | A power sensor; optionally the plug switch and an energy meter | On/off, current and completed sessions, total runtime, and metered energy per session. With an energy meter, **Total energy consumption** shows the plug’s cumulative reading in kWh. |
| Washing machine | A power sensor, a binary running signal, or both | When a wash starts and finishes, and whether the load still needs unloading. |
| Dryer | A power sensor | When the dryer finishes and when clothes are waiting to be unloaded. |
| Dishwasher | A power sensor | Whether a program is running or finished. Configure drying detection to see a separate drying phase. |
| Shower | A bathroom humidity sensor | When a shower is in use and whether to keep airing afterwards. A window contact or fan is optional. |
| Wood stove | A temperature sensor near the stove; room reference sensors are optional | Whether the stove is burning, cooling down or off, and how long observed burns lasted. |
| Cooktop | A cooktop power meter, an extractor smart plug, or both | Direct cooking activity or an estimate from sustained fan use, plus the hood level when measured. |

## Install and add your first device

Requires **Home Assistant Core 2026.12.0 or later**.

1. In HACS, open **Custom repositories**, add `https://github.com/chaostr0nic/ha-devicemaker` and select **Integration**. Download DeviceMaker and restart Home Assistant.
2. Go to **Settings → Devices & services → Add integration → DeviceMaker**. Choose a profile, give the device a name, and select its sensors. Repeat for each device you want to monitor.
3. Open the device page to see its status. Under **Configuration**, drag the sliders to adjust thresholds and delays. Use the switches to turn detection or profile-specific options on or off. Use **Reconfigure** if you want to change the source sensors instead.

**Example: a laundry notification.** Add a washing machine and select the smart plug’s **power** sensor (W). Create an automation that notifies you when the washer’s **Status** changes to `finished`. **Needs unloading** stays on after the finished status clears, so you can also use it for a dashboard reminder. An optional **energy** meter (kWh) tells you how much electricity the cycle used; it does not detect when the machine is running.

## Understanding readings and tuning detection

**Service info** shows DeviceMaker as the manufacturer, the profile as the model, and the installed integration version. **Diagnostics → Added on** shows when Home Assistant first registered this virtual device. Renaming, reconfiguring or updating it keeps that date.

**PC smart plug:** Select the plug's power sensor when adding the PC. Any positive reading means on; exactly 0 W means off. To disconnect the plug after shutdown, also select its switch and enable **Turn off socket after PC shutdown** under **Configuration** (off by default). A drop from at least 1 W to below 1 W switches the plug off if it is on. Set the threshold below the lowest normal running power. Enabling the option, restarting Home Assistant, switching the plug on at 0 W, or recovering from missing readings does not trigger it. Shut down the PC normally; to boot a PC configured for power-on after AC restore, turn on its plug as usual. Disable any duplicate Home Assistant automation when using this option.

**Related PC devices:** In setup or **Reconfigure**, enter the MAC address of the PC's network adapter (not the plug or router). Home Assistant can then show another device registered with that MAC, such as the FRITZ!Box PC client, under **Related**. Clear the field to remove the link.

Each device has a status, an active indicator, runtime measurements and a completed-cycle count. Cumulative runtime and time since the last shower use hours. Current runtime uses hours for the wood stove and PC, minutes otherwise. Last runtime uses hours for PCs, washers and dishwashers, minutes otherwise. If a status surprises you, check **Diagnostics → Detection reason** on the device page.

Optional numbers can be unset. Entering the first light-range bound initializes the other bound to the same value. Setting a drying-phase limit or estimate fills any missing drying ceiling from stop power and confirmation time with 60 seconds. Use the corresponding clear button to return to unconfigured behavior.

- **Washer and dryer:** `Needs unloading` stays on after an observed cycle completes, including across restart. Use `Mark as unloaded`, or select a binary sensor: its next off-to-on transition acknowledges the load. A door already open or a motion sensor already on at completion must switch off and on again. Room motion is a reminder acknowledgement, not proof someone emptied the machine. A new confirmed start clears an old reminder.
- **Dishwasher:** To infer drying, set the drying power ceiling high enough to include the drying pulses and the confirmation time longer than ordinary wash pauses in that range. Optionally enter the typical seconds *from confirmation to completion* to get an estimated end timestamp. A return above the ceiling cancels the phase and estimate. The diagnostic **Status confirmation due** timestamp shows the actual quiet-time finish decision: a pulse above stop power cancels that deadline until standby resumes.
- **Shower:** `Humidity above baseline` is the current relative humidity minus the learned idle value, in percentage points. The humidity trend displays zero when humidity is steady or there are too few samples to calculate a slope. The wood stove temperature trend uses the same display rule. A missing or invalid source reading still gives an unknown trend. The trend sensor exposes the number of samples in its window. The baseline follows gradual changes in idle readings, freezes during a detected shower and drying, and does not require weather data. The optional adaptation time controls how quickly it follows local changes; leaving it blank uses the trend window.
- **Wood stove:** `Burn history` distinguishes an empty history, a completed burn and an interrupted burn. Its `burns` attribute contains the most recent 20 observed cycles, newest first, including start/end, burning and cooldown seconds, and completion or interruption reason. Interrupted observations do not increase completed totals. Tracking starts after a confirmed idle state: a stove first seen burning does not get a fabricated start time. A brief thermal input gap holds the last confirmed state for up to five minutes without adding runtime. Detection reason lists missing inputs and whether a burn is tracked.

On a device with activity detection, open **Diagnostics → Detection reason** to see why its status is being reported. For example, a stove can be off because of the outdoor cutoff, and a dishwasher can remain active while waiting for uninterrupted standby after drying. The reason remains readable when a required source is unavailable. Automations can continue to use the existing status entity.

With room sensors, the stove device page exposes four thresholds: OFF difference (3 °C), burning rise (+2 °C/h), cooling slope (−1 °C/h) and burning difference (5 °C). To display a CO detector's own alarm in the stove status, select its optional carbon monoxide **binary sensor**, the entity showing **Clear** when no alarm is active. Generic binary alarm outputs are supported; do not select a battery, mute or problem indicator, temperature or ppm reading. While that alarm is on it takes priority over thermal status. An unavailable alarm makes status unavailable; neither condition changes burning-time statistics.

- **Wood stove:** A single temperature sensor is sufficient. Burning starts when its 20-minute trend exceeds the rise threshold and, if configured, the temperature reaches the minimum. A falling trend during a burn indicates cooldown. Without a minimum, a neutral trend means off; with a minimum the stove can stay active or cooling on a plateau until the reading falls below the limit. The initial trend requires two readings. Optionally add room temperature sensors to use the original ceiling-minus-room rules instead. All selected references must be available. Existing device and status IDs are preserved.
- **Tuning stove OFF:** the first rule checks whether the difference is *below* the configured OFF threshold (default 3 °C). Observe the difference with the stove completely cold. If it regularly settles at 4 °C, for example, try a threshold slightly above 4 °C and verify it against a real burn. A higher cutoff also delays burning detection until the difference reaches it. Cooldown and reheating are part of the same cycle until OFF; only burning time contributes to runtime.
- **Summer heat:** in stove setup or **Reconfigure**, select your local weather entity (current temperature) or an outdoor temperature sensor and adjust the cutoff on the device page (initially 18 °C), for example `15` °C. At 15 °C or warmer, thermal status is `off`, even mid-burn; an interrupted burn is not counted. Separately, select a Home Assistant **Season** sensor and use the device-page switches to select the seasons in which new burns may start. A season change alone lets a burn finish. Leave either pair blank if you do not want that restriction. The CO alarm can still be displayed.

- **Washer:** select a power sensor, an on/off activity sensor, or both on the same device. With both, either input can start a wash; completion requires both the activity sensor to be off and power to stay at or below the stop threshold for the full stop delay. Defaults: start at 10 W, stop at 5 W after 120 seconds. Binary-only operation follows the activity sensor directly. For a completion notification, trigger on `active` → `finished` and keep the finished hold positive (default 300 seconds).
- **Dishwasher:** select the smart plug's power sensor. New devices use the household Eco pattern below. For notifications, trigger on entering `finished` from either washing or drying; the default finished hold is five minutes.
- **Power-based appliances:** measure standby and active consumption. Enter a start threshold above the stop threshold, both in watts. Set the start delay to reject spikes and the stop delay longer than the low-power pauses you want to tolerate. An optional cumulative energy meter provides last-cycle energy in kWh. A missing or reset meter does not terminate activity.
- **Shower:** select a bathroom hygrometer. The initial settings use a 3-minute window, a rise of 2 percentage points/minute for 30 seconds, and a flat or falling trend for 60 seconds to confirm the end. Drying ends within 3 percentage points of the idle baseline. Adjust the window to the sensor's reporting interval. **Ventilation required** turns on after a detected shower if humidity is still above that margin. It clears when humidity returns within the margin, even without a window or fan sensor. Opening a window does not dismiss it. To track actual ventilation separately, select a window contact, an extractor fan or both. An open window or a running fan counts as ventilation; neither ends the shower.
- **Source availability:** unchanged readings do not expire. A missing or invalid required reading does not complete a cycle. Interrupted cycles are not counted after a restart.

### Dishwasher Eco program with two heating stages

New dishwashers have **Two-heating-stage Eco pattern** and **Wait for drying to finish** switched on. Existing entries keep their previous behavior.

The Eco pattern uses these rules instead of the generic drying ceiling and quiet-time finish timer:

- **Washing:** Two heater groups must reach 1,000 W with at least 10 minutes below that level between groups. The approximately 36 W circulation period and the first standby pause remain part of washing.
- **Drying:** After the second group, power must stay at or below 20 W for five minutes. The 15 W pulse and brief 2 W readings can occur during drying. Even a long interval at 0 W does not finish it.
- **Finished:** Set **Eco: minimum final pulse power** between the earlier and final pulses (default 16 W for observed pulses of about 15 and 17 W). After a qualifying pulse during drying, power must stay at or below stop power for the normal stop delay (default two minutes). The plug must actually report the final pulse; without it, completion cannot be confirmed by this pattern.

For a two-stage wash with passive drying, turn off **Wait for drying to finish**: after the second heater group, uninterrupted standby for at least five minutes (or the configured stop delay if longer) goes straight to Finished. Leave the Eco pattern off for programs or machines without the two heater groups. Washing is the dishwasher's display label for `active`; existing automations can continue to use that state.

### Cooktop and extractor setup (0.4.0)

Select **Cooktop power – direct measurement** if you meter the hob itself. Select **Extractor power – indirect detection** if you meter the hood. You can select both: the direct meter then determines whether the cooktop is active, and the hood reports its own level independently. A missing direct reading makes the cooktop unavailable; a running fan does not override it.

With just an extractor smart plug, use **Configuration** on the device page to match the power boundaries to your hood. These defaults distinguish the following example readings:

| Extractor status | Lower boundary | Example reading |
| --- | ---: | ---: |
| Off | 0 W | 0 W |
| Light only | 2 W | 4 W |
| Speed 1 | 70 W | 140 W |
| Speed 2 | 146 W | 151 W |
| Speed 3 | 153 W | 155 W |

A new level must hold for 5 seconds by default to filter out switching spikes. Fan speeds 1–3 count toward the adjustable 120-second start delay; light alone does not. For example, 80 seconds at speed 1 followed by 40 seconds at speed 2 confirms cooking. Without a direct meter, cooking with the fan off is not detected, and fan after-run can extend the inferred runtime.

**Upgrading:** Your existing cooktop smart plug remains an extractor input. Custom fan thresholds, light-only bands and start delays are retained; the former default delay of 300 seconds becomes 120 seconds.

## Manual installation and migration

Install DeviceMaker manually on a **Home Assistant Core 2026.12.0 test instance**. You need access to its configuration files and suitable source entities for the chosen profile. No HACS, Python package installation, or `configuration.yaml` changes are required.

**Upgrading from this project's Sentio test build:** Home Assistant treats `devicemaker` as a separate integration. Back up your test instance and record the old sources, settings and automation references. Install DeviceMaker alongside the old build, recreate your devices, verify their readings, and switch automations to the new devices and entities. New entries have new device IDs and start with fresh cycle statistics. Keep the old entries until you have verified the transition; removing them deletes their saved statistics. DeviceMaker does not modify entries belonging to the unrelated [astrandb/sentio](https://github.com/astrandb/sentio) integration.

1. Download and extract this repository from the `main` branch, or update your local clone with `git pull --ff-only`.
2. Open the Home Assistant configuration directory: the folder that contains `configuration.yaml`. On Home Assistant OS, you can open the `config` share from your computer using the [Samba share app](https://github.com/home-assistant/addons/tree/master/samba). For Home Assistant Container, open the host directory mounted at `/config`.
3. Create a `custom_components` folder there if it does not exist. From the downloaded repository's `custom_components` folder, copy the **entire `devicemaker` folder**, including `translations`, into the instance's `custom_components` folder. Check that `custom_components/devicemaker/manifest.json` exists relative to `configuration.yaml`; there should be no extra repository or `devicemaker` folder in that path.
4. Restart Home Assistant from **Settings → System → power menu → Restart Home Assistant**. Reloading YAML does not load a newly installed integration.
5. After the restart, go to **Settings → Devices & services → Add integration**, search for **DeviceMaker**, and select a profile. Name the device and select its inputs. To tune detection, open Configuration on the device page. Repeat for additional devices.

**Verify the installation:** For a configured wood stove, check the displayed room average, temperature difference and ceiling trend against your sensors. For a binary washing machine, start the source at `off`, switch it `on`, then `off`: the status should move through `active` to `finished` (if the hold is positive), and the completed-cycle count should increase once. Use **⋮ → Reconfigure** to change a source without replacing the device.

If DeviceMaker does not appear in **Add integration**, check the `manifest.json` path in step 3, confirm Home Assistant restarted, then refresh the browser. Check **Settings → System → Logs** for `devicemaker` if it still does not appear.

## Development

For development, use Python 3.14.10 in a virtual environment on Linux. Install `requirements-dev.txt` and run `python -m pytest` and `ruff check .` from the repository root.

To package a reviewed **committed** version for a test installation, run `git archive --format=zip --output=devicemaker-test.zip HEAD:custom_components/devicemaker`. Extract that archive into the test instance's `custom_components/devicemaker/` directory; `manifest.json` is at the archive root. The archive excludes uncommitted changes. This is a manual installation package, not a published release.

## Safety

Activity is inferred, not directly measured. DeviceMaker is not a fire, smoke, CO, appliance safety or security monitoring system. Do not use its estimates as safety interlocks.

## License

DeviceMaker is licensed under the [MIT License](LICENSE).
