#!/usr/bin/env python3
"""Read telemetry from supported Suplet power supplies over CAN.

Supported models:
- SR4875G1
- SR4850
- CR4830

Local implementation source:
~/WORK/CANBUS_PSU_ADAPTER/CAN_CONTROL/CAN_CONTROL.ino
"""

from __future__ import annotations

import argparse
import select
import signal
import socket
import struct
import sys
import time
from dataclasses import dataclass, field


CAN_EFF_FLAG = 0x80000000
CAN_RTR_FLAG = 0x40000000
CAN_EFF_MASK = 0x1FFFFFFF
CAN_FRAME_FORMAT = "=IB3x8s"
CAN_FRAME_SIZE = struct.calcsize(CAN_FRAME_FORMAT)

SUPLET_QUERY_ID = 0x08BBFC00
SUPLET_QUERY_REQUEST = 0x02
SUPLET_QUERY_RESPONSE = 0x03
SUPLET_SET_OUTPUT_VOLTAGE = 0x08
SUPLET_SET_STORED_VOLTAGE = 0x35

QUERY_OUTPUT_VOLTAGE = 0x00
QUERY_OUTPUT_CURRENT = 0x01
QUERY_AC_INPUT_VOLTAGE = 0x02
QUERY_OUTPUT_TEMPERATURE = 0x04
QUERY_STORED_VOLTAGE = 0x35

QUERY_ORDER = (
    QUERY_OUTPUT_VOLTAGE,
    QUERY_OUTPUT_CURRENT,
    QUERY_OUTPUT_TEMPERATURE,
    QUERY_AC_INPUT_VOLTAGE,
    QUERY_STORED_VOLTAGE,
)

SUPPORTED_MODELS = ("SR4875G1", "SR4850", "CR4830")
SUPPORTED_MODELS_TEXT = ", ".join(SUPPORTED_MODELS)

MAX_OUTPUT_CURRENT_A = 75.0
STORED_VOLTAGE_MIN_V = 42.0
STORED_VOLTAGE_MAX_V = 63.0

RESPONSE_FIELDS = {
    QUERY_OUTPUT_VOLTAGE: ("output_voltage_v", "Output Voltage", "V", 1000.0),
    QUERY_OUTPUT_CURRENT: ("output_current_a", "Output Current", "A", 1000.0),
    QUERY_AC_INPUT_VOLTAGE: ("ac_input_voltage_v", "AC Input Voltage", "V", 1000.0),
    QUERY_OUTPUT_TEMPERATURE: (
        "output_temperature_c",
        "Output Temperature",
        "C",
        1000.0,
    ),
    # The Suplet controller stores the queried saved voltage in `saved_u_uv`,
    # so this response is reported in microvolts rather than millivolts.
    QUERY_STORED_VOLTAGE: ("stored_voltage_v", "Stored Voltage", "V", 1_000_000.0),
}


@dataclass
class PowerSupplyState:
    ac_input_voltage_v: float | None = None
    output_voltage_v: float | None = None
    output_current_a: float | None = None
    output_temperature_c: float | None = None
    stored_voltage_v: float | None = None
    cycle_pending: set[int] = field(default_factory=set)
    cycle_has_data: bool = False
    unknown_frames: dict[int, bytes] = field(default_factory=dict)


@dataclass(frozen=True)
class WriteRequest:
    description: str
    can_id: int
    payload: bytes


def open_can_socket(interface: str) -> socket.socket:
    sock = socket.socket(socket.PF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
    sock.bind((interface,))
    return sock


def pack_frame(can_id: int, data: bytes) -> bytes:
    payload = data.ljust(8, b"\x00")
    return struct.pack(CAN_FRAME_FORMAT, can_id | CAN_EFF_FLAG, len(data), payload)


def unpack_frame(frame: bytes) -> tuple[int, bool, bool, bytes]:
    raw_can_id, can_dlc, payload = struct.unpack(CAN_FRAME_FORMAT, frame)
    return (
        raw_can_id & CAN_EFF_MASK,
        bool(raw_can_id & CAN_EFF_FLAG),
        bool(raw_can_id & CAN_RTR_FLAG),
        payload[:can_dlc],
    )


def send_frame(sock: socket.socket, can_id: int, data: bytes) -> None:
    sock.send(pack_frame(can_id, data))


def open_python_can_bus(backend: str, channel: int, device: int, bitrate: int):
    try:
        import can
    except ImportError as exc:
        raise RuntimeError(
            "python-can is not installed. For this adapter use: "
            'python3 -m pip install "python-can[canalystii]"'
        ) from exc

    try:
        return can.Bus(
            interface=backend,
            channel=channel,
            device=device,
            bitrate=bitrate,
        )
    except Exception as exc:  # pragma: no cover - backend-specific
        raise RuntimeError(
            f"Failed to open {backend} channel {channel}: {exc}\n"
            "If this is a USB permission error, install the udev rule from "
            "`99-canalystii.rules` and reconnect the adapter."
        ) from exc


def send_frame_python_can(bus, can_id: int, data: bytes) -> None:
    import can

    bus.send(
        can.Message(
            arbitration_id=can_id,
            is_extended_id=True,
            data=data,
        )
    )


def close_python_can_bus(bus) -> None:
    shutdown = getattr(bus, "shutdown", None)
    if callable(shutdown):
        shutdown()
        return

    close = getattr(bus, "close", None)
    if callable(close):
        close()


def decode_s32_be(data: bytes) -> int:
    return struct.unpack(">i", data)[0]


def make_query_payload(query_code: int) -> bytes:
    return bytes((SUPLET_QUERY_REQUEST, 0x00, 0x00, query_code, 0x00, 0x00, 0x00, 0x00))


def make_voltage_write_payload(command_code: int, voltage: float) -> bytes:
    millivolts = int(round(voltage * 1000.0))
    return bytes((0x00, 0x00, 0x00, command_code)) + struct.pack(">I", millivolts)


def make_output_voltage_request(voltage: float) -> WriteRequest:
    return WriteRequest(
        description=f"output voltage -> {voltage:.2f} V",
        can_id=SUPLET_QUERY_ID,
        payload=make_voltage_write_payload(SUPLET_SET_OUTPUT_VOLTAGE, voltage),
    )


def make_stored_voltage_request(voltage: float) -> WriteRequest:
    return WriteRequest(
        description=f"stored voltage -> {voltage:.2f} V",
        can_id=SUPLET_QUERY_ID,
        payload=make_voltage_write_payload(SUPLET_SET_STORED_VOLTAGE, voltage),
    )


def validate_stored_voltage(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid voltage: {text!r}") from exc

    if not STORED_VOLTAGE_MIN_V <= value <= STORED_VOLTAGE_MAX_V:
        raise argparse.ArgumentTypeError(
            "stored voltage must be between "
            f"{STORED_VOLTAGE_MIN_V:.1f} V and {STORED_VOLTAGE_MAX_V:.1f} V"
        )
    return value


def build_write_requests(args: argparse.Namespace) -> list[WriteRequest]:
    requests: list[WriteRequest] = []
    if args.set_stored_voltage is not None:
        # The reference controller sends a live voltage write followed by a save write.
        requests.append(make_output_voltage_request(args.set_stored_voltage))
        requests.append(make_stored_voltage_request(args.set_stored_voltage))
    return requests


def start_poll_cycle(state: PowerSupplyState) -> None:
    state.cycle_pending = set(QUERY_ORDER)
    state.cycle_has_data = False


def handle_measurement(state: PowerSupplyState, query_code: int, raw_value: int) -> None:
    attribute, _label, _unit, divisor = RESPONSE_FIELDS[query_code]
    setattr(state, attribute, raw_value / divisor)


def handle_frame(
    state: PowerSupplyState,
    can_id: int,
    is_extended: bool,
    is_remote: bool,
    data: bytes,
    show_raw: bool,
    show_unknown: bool,
) -> bool:
    if show_raw:
        hex_data = " ".join(f"{byte:02X}" for byte in data)
        print(f"0x{can_id:08X} [{len(data)}] {hex_data}")

    if (
        not is_extended
        or is_remote
        or len(data) != 8
        or data[0] != SUPLET_QUERY_RESPONSE
    ):
        if show_unknown:
            state.unknown_frames[can_id] = data
        return False

    query_code = data[3]
    if query_code not in RESPONSE_FIELDS:
        if show_unknown:
            state.unknown_frames[can_id] = data
        return False

    handle_measurement(state, query_code, decode_s32_be(data[4:8]))

    if state.cycle_pending:
        state.cycle_pending.discard(query_code)
        state.cycle_has_data = True
        if state.cycle_has_data and not state.cycle_pending:
            return True

    return False


def format_value(value: float | None, unit: str) -> str:
    if value is None:
        return "n/a"
    return f"{value:.2f} {unit}"


def print_summary(state: PowerSupplyState) -> None:
    lines = [
        f"AC Input: {format_value(state.ac_input_voltage_v, 'V')}",
        f"Output:   {format_value(state.output_voltage_v, 'V')}  "
        f"{format_value(state.output_current_a, 'A')} of {MAX_OUTPUT_CURRENT_A:.2f} A",
        f"Temp:     {format_value(state.output_temperature_c, 'C')}  "
        f"Stored: {format_value(state.stored_voltage_v, 'V')}",
    ]
    print("\n".join(lines))
    print()


def print_unknown_frames(state: PowerSupplyState) -> None:
    if not state.unknown_frames:
        return

    print("Unknown frames seen:")
    for can_id in sorted(state.unknown_frames):
        data = state.unknown_frames[can_id]
        hex_data = " ".join(f"{byte:02X}" for byte in data)
        print(f"  0x{can_id:08X} [{len(data)}] {hex_data}")


def send_poll_cycle_socket(sock: socket.socket, state: PowerSupplyState) -> None:
    start_poll_cycle(state)
    for query_code in QUERY_ORDER:
        send_frame(sock, SUPLET_QUERY_ID, make_query_payload(query_code))


def send_poll_cycle_python_can(bus, state: PowerSupplyState) -> None:
    start_poll_cycle(state)
    for query_code in QUERY_ORDER:
        send_frame_python_can(bus, SUPLET_QUERY_ID, make_query_payload(query_code))


def wait_for_socketcan_frames(
    sock: socket.socket,
    state: PowerSupplyState,
    *,
    show_raw: bool,
    show_unknown: bool,
    duration: float,
) -> None:
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        timeout = max(0.0, deadline - time.monotonic())
        readable, _, _ = select.select([sock], [], [], min(0.2, timeout))
        if not readable:
            continue

        frame = sock.recv(CAN_FRAME_SIZE)
        can_id, is_extended, is_remote, data = unpack_frame(frame)
        handle_frame(state, can_id, is_extended, is_remote, data, show_raw, show_unknown)


def wait_for_python_can_frames(
    bus,
    state: PowerSupplyState,
    *,
    show_raw: bool,
    show_unknown: bool,
    duration: float,
) -> None:
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        timeout = min(0.2, max(0.0, deadline - time.monotonic()))
        msg = bus.recv(timeout=timeout)
        if msg is None:
            continue

        handle_frame(
            state,
            msg.arbitration_id,
            msg.is_extended_id,
            msg.is_remote_frame,
            bytes(msg.data),
            show_raw,
            show_unknown,
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read telemetry from supported Suplet models "
            f"({SUPPORTED_MODELS_TEXT}) and optionally set the live and stored "
            "output voltage. Output on/off commands are not implemented."
        )
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="can0",
        help="SocketCAN interface name when using socketcan, default: can0",
    )
    parser.add_argument(
        "--backend",
        choices=("socketcan", "canalystii"),
        default="socketcan",
        help="CAN backend, default: socketcan",
    )
    parser.add_argument(
        "--channel",
        type=int,
        default=0,
        help="CANalyst-II channel number, default: 0",
    )
    parser.add_argument(
        "--device",
        type=int,
        default=0,
        help="CANalyst-II USB device index, default: 0",
    )
    parser.add_argument(
        "--bitrate",
        type=int,
        default=125000,
        help="CAN bitrate in bit/s, default: 125000",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Polling interval in seconds, default: 1.0",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Stop after this many seconds",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Print every received CAN frame",
    )
    parser.add_argument(
        "--unknown",
        action="store_true",
        help="Remember and print non-decoded frame IDs on exit",
    )
    parser.add_argument(
        "--set-output",
        choices=("on", "off"),
        help="Not implemented: print a message and exit",
    )
    parser.add_argument(
        "--set-stored-voltage",
        type=validate_stored_voltage,
        metavar="VOLTS",
        help=(
            "Set the live output voltage and store it for restart recovery "
            f"({STORED_VOLTAGE_MIN_V:.1f}-{STORED_VOLTAGE_MAX_V:.1f} V)"
        ),
    )
    args = parser.parse_args()

    state = PowerSupplyState()
    if args.set_output is not None:
        print(
            f"Output {args.set_output} commands are not implemented for Suplet power supplies.",
            file=sys.stderr,
        )
        if args.set_stored_voltage is None:
            return 1

    write_requests = build_write_requests(args)
    write_only = bool(write_requests)
    deadline = time.monotonic() + args.timeout if args.timeout else None
    next_query = 0.0
    running = True

    def stop(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    if args.backend == "socketcan":
        try:
            sock = open_can_socket(args.target)
        except OSError as exc:
            print(
                f"Failed to open SocketCAN interface {args.target!r}: {exc}",
                file=sys.stderr,
            )
            print(
                "Either use a real SocketCAN interface, or install python-can and "
                f"run `python3 {sys.argv[0]} --backend canalystii --channel 0`.",
                file=sys.stderr,
            )
            return 1

        try:
            for request in write_requests:
                try:
                    send_frame(sock, request.can_id, request.payload)
                except OSError as exc:
                    print(
                        f"Failed to send {request.description}: {exc}",
                        file=sys.stderr,
                    )
                    return 1
                print(f"Sent {request.description}")

            if write_only:
                receive_window = args.timeout or (0.2 if (args.raw or args.unknown) else 0.0)
                if receive_window > 0.0:
                    wait_for_socketcan_frames(
                        sock,
                        state,
                        show_raw=args.raw,
                        show_unknown=args.unknown,
                        duration=receive_window,
                    )
                if args.unknown:
                    print_unknown_frames(state)
                return 0

            while running:
                now = time.monotonic()
                if now >= next_query:
                    try:
                        send_poll_cycle_socket(sock, state)
                    except OSError as exc:
                        print(f"Failed to send Suplet query cycle: {exc}", file=sys.stderr)
                        return 1
                    next_query = now + args.interval

                if deadline and now >= deadline:
                    break

                timeout = 0.2
                if deadline:
                    timeout = min(timeout, max(0.0, deadline - now))

                readable, _, _ = select.select([sock], [], [], timeout)
                if not readable:
                    continue

                frame = sock.recv(CAN_FRAME_SIZE)
                can_id, is_extended, is_remote, data = unpack_frame(frame)
                if handle_frame(
                    state,
                    can_id,
                    is_extended,
                    is_remote,
                    data,
                    args.raw,
                    args.unknown,
                ):
                    print_summary(state)
        finally:
            sock.close()
    else:
        try:
            bus = open_python_can_bus(
                args.backend,
                channel=args.channel,
                device=args.device,
                bitrate=args.bitrate,
            )
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            print(
                "This adapter is expected to work through `--backend canalystii`.",
                file=sys.stderr,
            )
            return 1

        try:
            for request in write_requests:
                try:
                    send_frame_python_can(bus, request.can_id, request.payload)
                except Exception as exc:  # pragma: no cover - backend-specific
                    print(
                        f"Failed to send {request.description}: {exc}",
                        file=sys.stderr,
                    )
                    return 1
                print(f"Sent {request.description}")

            if write_only:
                receive_window = args.timeout or (0.2 if (args.raw or args.unknown) else 0.0)
                if receive_window > 0.0:
                    wait_for_python_can_frames(
                        bus,
                        state,
                        show_raw=args.raw,
                        show_unknown=args.unknown,
                        duration=receive_window,
                    )
                if args.unknown:
                    print_unknown_frames(state)
                return 0

            while running:
                now = time.monotonic()
                if now >= next_query:
                    try:
                        send_poll_cycle_python_can(bus, state)
                    except Exception as exc:  # pragma: no cover - backend-specific
                        print(f"Failed to send Suplet query cycle: {exc}", file=sys.stderr)
                        return 1
                    next_query = now + args.interval

                if deadline and now >= deadline:
                    break

                timeout = 0.2
                if deadline:
                    timeout = min(timeout, max(0.0, deadline - now))

                msg = bus.recv(timeout=timeout)
                if msg is None:
                    continue

                if handle_frame(
                    state,
                    msg.arbitration_id,
                    msg.is_extended_id,
                    msg.is_remote_frame,
                    bytes(msg.data),
                    args.raw,
                    args.unknown,
                ):
                    print_summary(state)
        finally:
            close_python_can_bus(bus)

    if args.unknown:
        print_unknown_frames(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
