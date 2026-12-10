# DeviceMaker — Roadmap

Checked items are complete; unchecked items are planned.

## Phase 1 — Foundation (v0.1.0)
- [x] Confirm target versions: Home Assistant Core 2026.12.0 and Python 3.14.10.
- [x] Set up repository, development tooling, Ruff and pytest.
- [x] Implement manifest, config entry lifecycle and UI config flow.
- [x] Register virtual devices and common entity infrastructure.
- [x] Implement source event subscriptions and verify listener cleanup on unload and reload.
- [x] Implement cancellable timers and verify deadline handling (expiry without a sensor event, replacement, cancellation, reload and unload).
- [x] Add foundation lifecycle tests (including restart from saved configuration) and EN/DE translations.
- [x] Verify the wood stove setup in the UI: create a device, change its temperature source, and retain the same device and status sensor without reporting activity.

The user verified setup and reconfiguration in English and German on the local Core 2026.12.0 Docker instance. After a source change and container restart, the new source remained selected, the device URL and status entity ID stayed the same, and no duplicate stove appeared.

## Phase 2 — Wood stove
- [x] Support a single temperature sensor with trend detection and an optional minimum burning temperature; retain optional room reference detection.
- [x] Review the user's working derivative and status helper rules.
- [x] Implement the internal temperature trend, multiple room references and stove state transitions.
- [x] Add area selection, editable stove thresholds with helper defaults, and optional CO detector alarm status.
- [x] Implement optional Season integration start gating and a configurable outdoor temperature cutoff using a weather entity or temperature sensor.
- [ ] Verify seasonal gating and warm-weather interruption on the test installation.
- [x] Test reheating, cooling, unavailable input and reload handling.
- [x] Test detector-backed stove statistics across restart from saved configuration.
- [ ] Validate against real sensor history.

## Phase 3 — Shower
- [x] Detect shower starts from a sustained humidity rise alone.
- [x] Add drying detection and dynamic baseline.
- [x] Track ventilation independently using an optional window contact, extractor fan or both.
- [ ] Calibrate against real shower and ventilation traces.

## Phase 4 — Appliances
- [x] Support a user-selected binary washing-machine activity entity.
- [x] Implement reusable power detector and configurable delays.
- [x] Default new dishwashers to the household two-heating-stage Eco pattern with drying and final-pulse confirmation.
- [x] Add washing machine, dryer and dishwasher power profiles.
- [ ] Calibrate appliance thresholds and finished-state behavior.

## Phase 5 — Cooktop
- [x] Record household hood readings (0/4/140/151/155 W; lighting integrated into fan levels).
- [x] Support direct cooktop metering and independently debounced extractor levels with adjustable two-minute indirect confirmation.
- [x] Validate extractor-only cooking detection in household use and document inference limitations.
- [ ] Validate direct cooktop metering on an installation with a direct meter.

## PC
- [x] Implement power-based PC sessions, optional energy measurement and opt-in socket shutdown on a falling power edge.
- [ ] Verify socket shutdown and BIOS power-on together on the household PC.

## Phase 6 — Statistics and release readiness
- [x] Implement persistent cycle counts, timestamps and runtimes for detector-backed devices.
- [x] Add optional metered energy per cycle for power and binary appliances, and restart/reload tests.
- [x] Add profile setup documentation, EN/DE UI strings and privacy-preserving config entry diagnostics.
- [x] Expose a translated detection reason for each detector-backed device.
- [x] Implement unloading acknowledgement, transition deadlines, configurable dishwasher drying-phase estimates, adaptive shower humidity diagnostics and bounded stove burn history.
- [ ] Validate unloading triggers, dishwasher drying signatures, humidity adaptation, extractor deadlines and burn history on the installation.
- [x] Review the new flows and entities on a test installation in both languages.
- [ ] Test on HAOS; avoid production deployment until approved.
- [x] Check the Core 2026.12.0 domain and the HACS default integration list: no built-in `sentio` manifest, but the listed [astrandb/sentio](https://github.com/astrandb/sentio) already uses `custom_components/sentio`.
- [x] Rename the integration to DeviceMaker (`devicemaker`) and document side-by-side transition for earlier test installations. No matching domain was found in the Core 2026.12.0 components or matching repository name in the HACS default integration list at rename time.
- [x] Adopt the MIT License and include it in the repository.
- [x] Document reproducible packaging of a committed integration and manual test installation.
- [ ] Validate public release packaging after the distribution domain and metadata are settled.

Frontend smoke test (Core 2026.12.0, disposable Docker instance): all seven setup modes created entries through the live config flow API. The frontend listed seven devices and 66 entities with the chosen optional inputs. The English shower setup form rendered the expected inputs; the German cooktop reconfiguration form preserved the configured thresholds and delays. Both languages returned translated selector and entity labels. A synthetic binary laundry cycle reported `finished`, inactive, and exactly one completed cycle.

The stove rules have been supplied; real calibration traces are still pending. Automated tests use synthetic signals. Test installation instructions are in README.md; HAOS validation is still pending.
