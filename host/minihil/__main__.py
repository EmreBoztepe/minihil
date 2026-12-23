"""minihil: work with ECU profiles. hilctl has the raw channel commands."""

import argparse
from pathlib import Path
import sys

import serial

from .apply import ApplyError, apply_plan
from .cli import DEFAULT_BAUDRATE
from .config import ConfigError, Plan, load_plan
from .device import Device, DeviceError


def format_plan(plan: Plan) -> str:
    width = max(len(bound.name) for bound in plan.signals)
    return "\n".join(f"{bound.name:<{width}}  {bound.channel.describe()}" for bound in plan.signals)


def _load(args: argparse.Namespace) -> Plan:
    plan = load_plan(args.profile, args.hardware_dir)
    for note in plan.notes:
        print(note, file=sys.stderr)
    return plan


def _check(args: argparse.Namespace) -> None:
    plan = _load(args)
    print(format_plan(plan))
    print(f"{plan.profile.profile.id}: valid, {len(plan.signals)} channels on {plan.hardware.board.id}")


def _apply(args: argparse.Namespace) -> None:
    plan = _load(args)  # an invalid profile never reaches the device
    with serial.Serial(args.port, args.baud, write_timeout=1.0) as port:
        apply_plan(Device(port), plan)
    print(format_plan(plan))
    print(f"{plan.profile.profile.id}: applied, {len(plan.signals)} channels read back identical. "
          "Outputs are passive (safe state CONFIGURED).")


def main(argv: list[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("profile", type=Path, help="Profile file, for example profiles/loopback.yaml")
    common.add_argument("--hardware-dir", type=Path,
                        help="Folder of the hardware files (default: hardware/ next to the profile's folder)")

    parser = argparse.ArgumentParser(prog="minihil", description="Work with ECU profiles.")
    commands = parser.add_subparsers(required=True)
    commands.add_parser("check", parents=[common], help="Validate a profile without a device").set_defaults(run=_check)
    apply = commands.add_parser("apply", parents=[common], help="Validate a profile, send it and verify it",
                                description="Outputs stay passive until 'hilctl enable'.")
    apply.add_argument("port", help="Serial port of the board's host link, for example COM5")
    apply.add_argument("--baud", type=int, default=DEFAULT_BAUDRATE,
                       help=f"UART baud rate (default {DEFAULT_BAUDRATE})")
    apply.set_defaults(run=_apply)
    args = parser.parse_args(argv)

    try:
        args.run(args)
    except ConfigError as error:
        for issue in error.issues:
            print(issue, file=sys.stderr)
        print(f"minihil: {args.profile} is not usable", file=sys.stderr)
        return 1
    except (ApplyError, DeviceError, OSError, ValueError) as error:
        print(f"minihil: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
