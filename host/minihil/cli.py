"""Command-line access to miniHIL device diagnostics."""

import argparse
from math import ceil
from statistics import fmean
import sys
from time import perf_counter, sleep

import serial

from .device import Device, DeviceError
from .protocol import DeviceInfo, HeartbeatStatus

# Must match BOARD_HOST_UART_BAUD in the firmware's board.h. A USB CDC link ignores it.
DEFAULT_BAUDRATE = 921600


def format_info(info: DeviceInfo) -> str:
    board = info.board_name or "unknown board"
    types = ", ".join(f"0x{t:02X}" for t in info.channel_types) or "none"
    return "\n".join((
        f"Board          {board} (0x{info.board_id:04X})",
        f"Firmware       {'.'.join(map(str, info.firmware_version))}",
        f"Protocol       v{info.protocol_version}",
        f"Max payload    {info.max_payload} bytes",
        f"UID            {info.uid.hex().upper()}",
        f"Channel types  {types}",
    ))


def format_status(status: HeartbeatStatus) -> str:
    return (
        f"uptime {status.uptime_ms / 1000:10.3f} s  safe_state {status.safe_state_name:<17}"
        f"  crc_errors {status.rx_crc_errors}  frame_errors {status.rx_frame_errors}"
    )


def percentile(sorted_values: list[float], fraction: float) -> float:
    """Nearest-rank percentile of an ascending, non-empty list."""
    return sorted_values[max(ceil(fraction * len(sorted_values)) - 1, 0)]


def format_ping_stats(sent: int, size: int, latencies: list[float], failed: int, retries: int) -> str:
    lines = [f"{sent} PING x {size} bytes: {len(latencies)} OK, {failed} failed, {retries} retries"]
    if latencies:
        ordered = sorted(latencies)
        lines.append(
            f"latency ms: min {ordered[0] * 1e3:.3f}  mean {fmean(ordered) * 1e3:.3f}"
            f"  p99 {percentile(ordered, 0.99) * 1e3:.3f}  max {ordered[-1] * 1e3:.3f}"
        )
    return "\n".join(lines)


def _ping(device: Device, args: argparse.Namespace) -> int:
    if args.count is None:
        reply = device.ping(b"hi")
        print(f"PING OK ({len(reply)} bytes)")
        return 0

    latencies: list[float] = []
    failed = 0
    sent = 0
    try:
        while sent < args.count:
            # A payload that changes with every request also catches a stale response.
            payload = bytes((sent + i) & 0xFF for i in range(args.size))
            sent += 1
            start = perf_counter()
            try:
                device.ping(payload)
            except (DeviceError, TimeoutError) as error:
                failed += 1
                print(f"PING {sent}: {error}", file=sys.stderr)
                continue
            latencies.append(perf_counter() - start)
    except KeyboardInterrupt:
        print("Interrupted.")
    print(format_ping_stats(sent, args.size, latencies, failed, device.retries))
    # A retry means a frame was lost even though the request finally succeeded.
    return 0 if failed == 0 and device.retries == 0 else 1


def _info(device: Device, args: argparse.Namespace) -> None:
    print(format_info(device.get_info()))


def _heartbeat(device: Device, args: argparse.Namespace) -> None:
    sent = 0
    try:
        while args.count is None or sent < args.count:
            if sent:
                sleep(args.period)
            print(format_status(device.heartbeat(args.timeout_ms)), flush=True)
            sent += 1
    except KeyboardInterrupt:
        if args.timeout_ms:
            print(f"Stopped. The device enters the safe state {args.timeout_ms} ms after the last heartbeat.")


def _safe(device: Device, args: argparse.Namespace) -> None:
    device.reset_to_safe()
    print("Outputs are in the safe state (HOST_REQUEST)")


def main(argv: list[str] | None = None) -> int:
    link = argparse.ArgumentParser(add_help=False)
    link.add_argument("port", help="Serial port of the board's host link, for example COM5")
    link.add_argument("--baud", type=int, default=DEFAULT_BAUDRATE,
                      help=f"UART baud rate (default {DEFAULT_BAUDRATE})")

    parser = argparse.ArgumentParser(prog="hilctl")
    commands = parser.add_subparsers(required=True)
    ping = commands.add_parser(
        "ping", parents=[link], help="Verify the protocol link to a device",
        description="Send one PING, or with --count a series of PINGs and report losses and latency. "
                    "Exits with status 1 if any request failed or needed a retry.")
    ping.add_argument("--count", type=int, help="Send this many PINGs and print statistics")
    ping.add_argument("--size", type=int, default=32, choices=range(256), metavar="0..255",
                      help="Payload bytes per PING with --count (default 32)")
    ping.set_defaults(run=_ping)
    commands.add_parser("info", parents=[link], help="Show board, firmware and protocol version").set_defaults(run=_info)
    beat = commands.add_parser(
        "heartbeat", parents=[link], help="Keep the device watchdog fed and print its status",
        description="Send HEARTBEAT until Ctrl+C (or --count) and print uptime, safe state and link errors. "
                    "Once it stops, the device enters the safe state after --timeout-ms.")
    beat.add_argument("--timeout-ms", type=int, default=1000,
                      help="Watchdog timeout: 0 (off, status only) or 100..10000 (default 1000)")
    beat.add_argument("--period", type=float, default=0.25, help="Seconds between heartbeats (default 0.25)")
    beat.add_argument("--count", type=int, help="Stop after this many heartbeats")
    beat.set_defaults(run=_heartbeat)
    commands.add_parser("safe", parents=[link], help="Make all device outputs safe now (RESET_TO_SAFE)").set_defaults(
        run=_safe)
    args = parser.parse_args(argv)

    try:
        with serial.Serial(args.port, args.baud, write_timeout=1.0) as port:
            return args.run(Device(port), args) or 0
    except (DeviceError, OSError, ValueError) as error:
        print(f"hilctl: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
