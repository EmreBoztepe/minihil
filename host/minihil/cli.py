"""Command-line access to miniHIL device diagnostics."""

import argparse
import sys

import serial

from .device import Device, DeviceError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hilctl")
    commands = parser.add_subparsers(required=True)
    ping = commands.add_parser("ping", help="Verify the protocol link to a device")
    ping.add_argument("port", help="USB CDC serial port, for example COM5")
    args = parser.parse_args(argv)

    try:
        with serial.Serial(args.port, 115200, write_timeout=1.0) as port:
            reply = Device(port).ping(b"hi")
    except (DeviceError, OSError) as error:
        print(f"hilctl: {error}", file=sys.stderr)
        return 1

    print(f"PING OK ({len(reply)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
