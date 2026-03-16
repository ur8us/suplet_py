# AGENTS.md

## Project Purpose

This repository contains `suplet_py.py`, a small Python utility for reading telemetry from supported Suplet power supplies over CAN bus.

Supported models:

- `SR4875G1`
- `SR4850`
- `CR4830`

The implementation reads telemetry and supports stored-voltage writes when explicitly requested on the command line. Output on/off is not implemented; `--set-output` only prints a not-implemented message. Do not add further write or control commands unless explicitly requested by the user.

## Primary Files

- `suplet_py.py`: main program
- `read.sh`: helper script for the default read command
- `on.sh`: placeholder helper script for output on
- `off.sh`: placeholder helper script for output off
- `set-48v.sh`: one-shot helper script for stored voltage `48.0` V
- `set-58v.sh`: one-shot helper script for stored voltage `58.0` V
- `set-50v.sh`: one-shot helper script for stored voltage `50.0` V
- `set-53.5v.sh`: one-shot helper script for stored voltage `53.5` V
- `README.md`: GitHub-facing documentation and setup instructions
- `requirements.txt`: Python dependencies
- `99-canalystii.rules`: Linux udev rule for CANalyst-II USB adapter access

## Local Reference

Use the local Suplet controller source as the implementation reference:

- `~/WORK/CANBUS_PSU_ADAPTER/CAN_CONTROL/CAN_CONTROL.ino`

Do not invent frame IDs, payload layouts, scaling factors, or message meanings when the reference can be checked.

## Working Rules

- Keep the script Suplet-only. Do not reintroduce old vendor-specific protocol handling.
- Treat `SR4875G1`, `SR4850`, and `CR4830` as the supported model set unless the user explicitly expands that scope.
- Preserve the current limited-write behavior unless the user explicitly asks for additional CAN write support.
- Keep `--set-output` unimplemented unless the user explicitly asks for on/off support again and provides a source-backed Suplet command or asks for another round of protocol research.
- Prefer small, direct changes over large refactors.
- Keep the script dependency-light.
- Support both backends already implemented:
  - `socketcan`
  - `canalystii`
- Assume Linux as the target platform.
- Keep setup instructions in `README.md` current when behavior changes.
- If adapter-specific permissions are relevant, keep `99-canalystii.rules` in sync with the documentation.

## Code Style

- Use straightforward Python.
- Avoid unnecessary abstraction.
- Keep output human-readable for terminal use.
- Add comments only when they clarify protocol handling or a non-obvious implementation detail.

## Validation

After code changes, at minimum run:

```bash
python3 -m py_compile suplet_py.py
python3 suplet_py.py --help
```

If hardware access is available, also test against the actual CAN adapter and PSU.

## Safety

- Treat CAN write operations as potentially dangerous.
- Do not add commands beyond the current stored-voltage support and placeholder output on/off command without explicit user approval.
- If a requested change could alter PSU behavior, call that out clearly.
