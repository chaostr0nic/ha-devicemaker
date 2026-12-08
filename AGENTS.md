# DeviceMaker — Agent instructions

The repository documentation is the single source of truth for DeviceMaker. Read SPECIFICATION.md and ROADMAP.md before changing code. Keep these files and AGENTS.md current throughout development:

- Record approved architectural decisions and new or changed requirements in SPECIFICATION.md. Keep proposals separate from agreed requirements.
- Update ROADMAP.md when a milestone is completed. Mark only work that meets its acceptance criteria as complete.
- Record changes to engineering rules and contributor workflow in AGENTS.md. Update the relevant documentation alongside the change it describes; a chat decision alone is not a project record.

## Engineering rules
- Use English for source code, comments, documentation and identifiers; provide English and German UI translations.
- Build a native Home Assistant custom integration with domain `devicemaker`, under `custom_components/devicemaker/`.
- Use supported Home Assistant APIs and verify compatibility with the target Core version before implementation. Do not modify Home Assistant Core.
- Use one config entry per virtual device, stable unique IDs and shared DeviceInfo per device. Support UI setup, reconfiguration and clean unload/reload.
- Separate pure detection logic from HA entity adapters, event subscriptions and persistence. Reuse detectors and profiles where useful; avoid speculative abstractions.
- Use asynchronous, event-driven processing and cancellable timers for deadlines. Do not block the event loop. Clean up listeners and timers on unload.
- Handle unavailable, unknown, stale and invalid source values without inventing measurements or counting false cycles.
- No MQTT, cloud services or external runtime dependencies unless explicitly approved.
- Use typed Python, clear naming, Ruff and pytest. Cover state transitions, timers, restart behavior and unavailable sources. Run tests only when the user explicitly requests them. Never claim tests passed unless executed.
- Never commit credentials, private entity IDs, hostnames or production configuration. Do not deploy to production, push changes or create releases without approval.
- Keep changes small. Explain assumptions and unresolved issues. Ask before changing agreed requirements.

## Work sequence
Roadmap phases group related work; they are not approval gates. Implement independent requirements as their inputs become available. Keep calibration, installation validation and release approval distinct from implementation, and mark milestones complete only when their acceptance criteria are met.
