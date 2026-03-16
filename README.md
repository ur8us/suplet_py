# suplet_py

This repository contains `suplet_py.py`, a small Python program for reading live telemetry from supported Suplet power supplies over CAN bus and, when explicitly requested, writing stored voltage settings.

Supported Suplet models:

- `SR4875G1`
- `SR4850`
- `CR4830`

## Telemetry

The script polls the PSU and prints:

- AC input voltage
- Output voltage
- Output current
- Output temperature
- Stored voltage

The summary uses a fixed maximum output current of `75.0` A.

The current implementation assumes the shared Suplet CAN behavior used by `SR4875G1`, `SR4850`, and `CR4830`.

## Write Support

The script supports:

- `--set-stored-voltage VOLTS`

When used, the script sends the live output-voltage write first and then the stored-voltage write, matching the Suplet reference controller logic.

Stored voltage is validated to the range `42.0` to `63.0` V.

Output on/off commands are not implemented. If you run `--set-output on` or `--set-output off`, the script prints a not-implemented message and exits.

If you are a GitHub user and know the exact Suplet CAN on/off commands for these power supplies, please contact me and I will implement them in this script.

## Files

- `suplet_py.py`: main telemetry reader script
- `read.sh`: run the default CANalyst-II telemetry read command
- `on.sh`: placeholder output-on helper that prints a not-implemented message
- `off.sh`: placeholder output-off helper that prints a not-implemented message
- `set-48v.sh`: set live and stored voltage to `48.0` V
- `set-50v.sh`: set live and stored voltage to `50.0` V
- `set-53.5v.sh`: set live and stored voltage to `53.5` V
- `set-58v.sh`: set live and stored voltage to `58.0` V
- `requirements.txt`: Python dependencies
- `99-canalystii.rules`: udev rule for USB access to CANalyst-II adapters on Linux
- `AGENTS.md`: instructions for coding agents working on this repository

## Supported CAN Backends

- `socketcan`: for Linux CAN interfaces such as `can0`
- `canalystii`: for USB adapters like `04d8:0053 Microchip Technology, Inc. Chuangxin Tech USBCAN/CANalyst-II`

## Requirements

- Linux
- Python 3.10 or newer
- CAN bus bitrate set to `125000`
- A supported Suplet power supply connected to the CAN bus:
  - `SR4875G1`
  - `SR4850`
  - `CR4830`
- One of:
  - a working SocketCAN interface
  - a CANalyst-II compatible USB adapter

## Setup

### 1. Install Python dependencies

```bash
python3 -m pip install -r requirements.txt
```

### 2. If you use a CANalyst-II USB adapter

Install the provided udev rule so the adapter can be accessed without running the script as root:

```bash
sudo cp 99-canalystii.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

After that, unplug and reconnect the adapter.

### 3. If you use SocketCAN

Bring the interface up at the correct bitrate:

```bash
sudo ip link set can0 up type can bitrate 125000
```

## Usage

### CANalyst-II

Run on channel 0:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --bitrate 125000
```

If channel 0 is quiet, try channel 1:

```bash
python3 suplet_py.py --backend canalystii --channel 1 --bitrate 125000
```

For a quick probe, run with a timeout:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --bitrate 125000 --timeout 10
```

### SocketCAN

Run with `can0`:

```bash
python3 suplet_py.py can0
```

## Commands

These commands change PSU behavior. Use them carefully.

Output off is not implemented:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --bitrate 125000 --set-output off --timeout 3
```

Output on is not implemented:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --bitrate 125000 --set-output on --timeout 3
```

Set the live and stored voltage to the same value:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --bitrate 125000 --set-stored-voltage 53.5
```

With a short receive window for raw debugging:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --bitrate 125000 --set-stored-voltage 53.5 --timeout 1 --raw
```

## Helper Scripts

Run the default telemetry reader:

```bash
./read.sh
```

Set the live and stored voltage to `58.0` V:

```bash
./set-58v.sh
```

Set the live and stored voltage to `50.0` V:

```bash
./set-50v.sh
```

Set the live and stored voltage to `53.5` V:

```bash
./set-53.5v.sh
```

Set the live and stored voltage to `48.0` V:

```bash
./set-48v.sh
```

`on.sh` and `off.sh` now print the same not-implemented message as `--set-output`.

## Useful Options

Show help:

```bash
python3 suplet_py.py --help
```

Poll once per second:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --interval 1.0
```

Stop after 10 seconds:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --timeout 10
```

Print every raw CAN frame:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --raw
```

Record undecoded frames:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --unknown
```

## Example Output

```text
AC Input: 230.10 V
Output:   53.40 V  45.80 A of 75.00 A
Temp:     24.00 C  Stored: 53.50 V
```

## Troubleshooting

### `Cannot find device "can0"`

Your adapter is not exposed as a SocketCAN interface. Use:

```bash
python3 suplet_py.py --backend canalystii --channel 0 --bitrate 125000
```

### `Access denied (insufficient permissions)`

The USB device permissions are too restrictive. Install `99-canalystii.rules`, reload udev, and reconnect the adapter.

### No frames received

- Confirm the PSU is powered
- Confirm CAN H and CAN L are wired correctly
- Confirm the bitrate is `125000`
- Try the other CANalyst-II channel
- Use `--raw --unknown` to inspect bus traffic
