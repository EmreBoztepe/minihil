"""Command-line access to miniHIL device diagnostics."""

import argparse
import sys

import serial

from .device import Device, DeviceError

# Must match BOARD_HOST_UART_BAUD in the firmware's board.h. A USB CDC link ignores it.
DEFAULT_BAUDRATE = 921600


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hilctl")
    commands = parser.add_subparsers(required=True)
    ping = commands.add_parser("ping", help="Verify the protocol link to a device")
    ping.add_argument("port", help="Serial port of the board's host link, for example COM5")
    ping.add_argument("--baud", type=int, default=DEFAULT_BAUDRATE,
                      help=f"UART baud rate (default {DEFAULT_BAUDRATE})")
    args = parser.parse_args(argv)

    try:
        with serial.Serial(args.port, args.baud, write_timeout=1.0) as port:
            reply = Device(port).ping(b"hi")
    except (DeviceError, OSError) as error:
        print(f"hilctl: {error}", file=sys.stderr)
        return 1

    print(f"PING OK ({len(reply)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
