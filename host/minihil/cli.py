"""Command-line access to miniHIL device diagnostics."""

import argparse
import sys

import serial

from .device import Device, DeviceError
from .protocol import DeviceInfo

# Must match BOARD_HOST_UART_BAUD in the firmware's board.h. A USB CDC link ignores it.
DEFAULT_BAUDRATE = 921600


def _ping(device: Device) -> str:
    reply = device.ping(b"hi")
    return f"PING OK ({len(reply)} bytes)"


def _info(device: Device) -> str:
    return format_info(device.get_info())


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


def main(argv: list[str] | None = None) -> int:
    link = argparse.ArgumentParser(add_help=False)
    link.add_argument("port", help="Serial port of the board's host link, for example COM5")
    link.add_argument("--baud", type=int, default=DEFAULT_BAUDRATE,
                      help=f"UART baud rate (default {DEFAULT_BAUDRATE})")

    parser = argparse.ArgumentParser(prog="hilctl")
    commands = parser.add_subparsers(required=True)
    commands.add_parser("ping", parents=[link], help="Verify the protocol link to a device").set_defaults(run=_ping)
    commands.add_parser("info", parents=[link], help="Show board, firmware and protocol version").set_defaults(run=_info)
    args = parser.parse_args(argv)

    try:
        with serial.Serial(args.port, args.baud, write_timeout=1.0) as port:
            output = args.run(Device(port))
    except (DeviceError, OSError) as error:
        print(f"hilctl: {error}", file=sys.stderr)
        return 1

    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
