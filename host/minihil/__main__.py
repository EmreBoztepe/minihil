"""minihil: work with ECU profiles and run tests. hilctl has the raw channel commands."""

import argparse
from collections import Counter
from datetime import datetime
from io import TextIOWrapper
from pathlib import Path
import sys

import serial

from .apply import ApplyError, apply_plan
from .cli import DEFAULT_BAUDRATE
from .config import ConfigError, Plan, load_cases, load_plan
from .device import Device, DeviceError
from .report import RunInfo, write_reports
from .runner import CaseResult, Outcome, Runner


def format_plan(plan: Plan) -> str:
    width = max(len(bound.name) for bound in plan.signals)
    return "\n".join(f"{bound.name:<{width}}  {bound.channel.describe()}" for bound in plan.signals)


def _load(args: argparse.Namespace) -> Plan:
    plan = load_plan(args.profile, args.hardware_dir)
    for note in plan.notes:
        print(note, file=sys.stderr)
    return plan


def _check(args: argparse.Namespace) -> int:
    plan = _load(args)
    print(format_plan(plan))
    print(f"{plan.profile.profile.id}: valid, {len(plan.signals)} channels on {plan.hardware.board.id}")
    return 0


def _apply(args: argparse.Namespace) -> int:
    plan = _load(args)  # an invalid profile never reaches the device
    with serial.Serial(args.port, args.baud, write_timeout=1.0) as port:
        apply_plan(Device(port), plan)
    print(format_plan(plan))
    print(f"{plan.profile.profile.id}: applied, {len(plan.signals)} channels read back identical. "
          "Outputs are passive (safe state CONFIGURED).")
    return 0


def _run(args: argparse.Namespace) -> int:
    cases = load_cases(args.path, args.profiles_dir, args.hardware_dir)  # all files, before the port is opened
    plans = {id(case.plan): case.plan for case in cases}
    for source in (*plans.values(), *cases):
        for note in source.notes:
            print(note, file=sys.stderr)
    started = datetime.now().astimezone()
    with serial.Serial(args.port, args.baud, write_timeout=1.0) as port:
        device = Device(port)
        runner = Runner(device)
        results = []
        for case in cases:
            results.append(runner.run(case))
            _print_result(results[-1])
    folder = write_reports(args.report_dir, RunInfo(args.path, args.port, started, runner.info, device.retries), results)
    counts = Counter(result.outcome for result in results)
    print(f"{len(results)} tests: " + ", ".join(f"{counts[o]} {o}" for o in (Outcome.PASS, Outcome.FAIL, Outcome.ERROR)))
    print(f"Report: {folder / 'report.html'}")
    return 2 if counts[Outcome.ERROR] else 1 if counts[Outcome.FAIL] else 0


def _print_result(result: CaseResult) -> None:
    print(f"{result.outcome:<5}  {result.case.id}  ({result.duration_s:.2f} s)", flush=True)
    for problem in result.problems:
        print(f"       {problem}", flush=True)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):  # a unit or name the console cannot show must not stop a run
            stream.reconfigure(errors="replace")

    hardware = argparse.ArgumentParser(add_help=False)
    hardware.add_argument("--hardware-dir", type=Path,
                          help="Folder of the hardware files (default: hardware/ next to the profile's folder)")
    common = argparse.ArgumentParser(add_help=False, parents=[hardware])
    common.add_argument("profile", type=Path, help="Profile file, for example profiles/loopback.yaml")
    link = argparse.ArgumentParser(add_help=False)
    link.add_argument("port", help="Serial port of the board's host link, for example COM5")
    link.add_argument("--baud", type=int, default=DEFAULT_BAUDRATE, help=f"UART baud rate (default {DEFAULT_BAUDRATE})")

    parser = argparse.ArgumentParser(prog="minihil", description="Work with ECU profiles and run tests.")
    commands = parser.add_subparsers(required=True)
    commands.add_parser("check", parents=[common], help="Validate a profile without a device").set_defaults(run=_check)
    apply = commands.add_parser("apply", parents=[common, link], help="Validate a profile, send it and verify it",
                                description="Outputs stay passive until 'hilctl enable'.")
    apply.set_defaults(run=_apply)
    target = argparse.ArgumentParser(add_help=False)
    target.add_argument("path", type=Path, help="Test file or folder, for example testcases/loopback")
    run = commands.add_parser("run", parents=[target, link, hardware],
                              help="Run a test file, or every test of a folder, and write a report",
                              description="Exit status: 0 all passed, 1 a test failed, 2 device error or unusable files.")
    run.add_argument("--profiles-dir", type=Path,
                     help="Folder of the profiles (default: the nearest profiles/ above the test file)")
    run.add_argument("--report-dir", type=Path, default=Path("reports"),
                     help="Reports go to a new folder in here (default: reports)")
    run.set_defaults(run=_run)
    args = parser.parse_args(argv)

    try:
        return args.run(args)
    except ConfigError as error:
        for issue in error.issues:
            print(issue, file=sys.stderr)
        print(f"minihil: {args.path if args.run is _run else args.profile} is not usable", file=sys.stderr)
    except (ApplyError, DeviceError, OSError, ValueError) as error:
        print(f"minihil: {error}", file=sys.stderr)
    return 2 if args.run is _run else 1  # 1 is a failed test there


if __name__ == "__main__":
    raise SystemExit(main())
