"""Command-line access to miniHIL device diagnostics."""

import argparse
from math import ceil
from statistics import fmean
import sys
from time import perf_counter, sleep

import serial

from .device import Device, DeviceError
from .protocol import ANALOG_MAX, FREQ_MAX_PERIODS, FREQ_MAX_TIMEOUT_MS, FREQ_MIN_TIMEOUT_MS, PULL_NAMES
from .protocol import AdcReading, Channel, FreqReading, PwmReading
from .protocol import CHANNEL_TYPE_NAMES, DeviceInfo, HeartbeatStatus, parse_pin, pin_name

# Must match BOARD_HOST_UART_BAUD in the firmware's board.h. A USB CDC link ignores it.
DEFAULT_BAUDRATE = 921600
SAFE_STATE_ERROR = 0x08


def format_info(info: DeviceInfo) -> str:
    board = info.board_name or "unknown board"
    types = ", ".join(CHANNEL_TYPE_NAMES.get(t, f"0x{t:02X}") for t in info.channel_types) or "none"
    return "\n".join((
        f"Board          {board} (0x{info.board_id:04X})",
        f"Firmware       {'.'.join(map(str, info.firmware_version))}",
        f"Protocol       v{info.protocol_version}",
        f"Max payload    {info.max_payload} bytes",
        f"UID            {info.uid.hex().upper()}",
        f"Channel types  {types}",
        f"Max channels   {'unknown' if info.max_channels is None else info.max_channels}",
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


CHANNEL_SPEC_HELP = (
    "Channels in order, numbered from 0: gpio_out:PIN[:0|1][:od]  gpio_in:PIN[:none|up|down]  "
    "dac_out:PIN[:COUNTS]  adc_in:PIN[:SAMPLES]  pwm_out:PIN:HZ[:DUTY_PERCENT][:od]  "
    "freq_in:PIN[:none|up|down][:PERIODS[:TIMEOUT_MS]]. Example: gpio_out:PD0:1 pwm_out:PE9:1000:25"
)


def _number(text: str, low: int, high: int, what: str) -> int:
    if not text.isdigit() or not low <= int(text) <= high:
        raise ValueError(f"{what} must be {low}..{high}, got {text!r}")
    return int(text)


def _decimal(text: str, what: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"{what} must be a number, got {text!r}") from None


def parse_channel(index: int, spec: str) -> Channel:
    """Channel from a command-line spec such as "dac_out:PA4:2048" (values are raw counts)."""
    type_name, _, rest = spec.partition(":")
    fields = rest.split(":") if rest else []
    if not fields:
        raise ValueError(f"Channel {index} {spec!r}: missing pin")
    pin, options = parse_pin(fields[0]), [f.lower() for f in fields[1:]]
    try:
        if type_name == "gpio_out" and len(options) <= 2:
            initial = [o for o in options if o in ("0", "1")]
            if len(initial) + options.count("od") + options.count("pp") != len(options) or len(initial) > 1:
                raise ValueError("options are 0, 1 (initial level) and od (open-drain)")
            return Channel.gpio_out(index, pin, int(initial[0]) if initial else 0, "od" in options)
        if type_name == "gpio_in" and len(options) <= 1:
            pull = options[0] if options else "none"
            if pull not in PULL_NAMES:
                raise ValueError(f"pull must be one of {', '.join(PULL_NAMES)}")
            return Channel.gpio_in(index, pin, PULL_NAMES.index(pull))
        if type_name == "dac_out" and len(options) <= 1:
            initial = _number(options[0], 0, ANALOG_MAX, "initial value") if options else 0
            return Channel.dac_out(index, pin, initial)
        if type_name == "adc_in" and len(options) <= 1:
            return Channel.adc_in(index, pin, _number(options[0], 1, 255, "samples") if options else 16)
        if type_name == "pwm_out" and len(options) <= 3:
            open_drain = options[-1:] == ["od"]
            numbers = options[:-1] if open_drain else options
            if not numbers:
                raise ValueError("missing frequency in Hz")
            if len(numbers) <= 2:
                duty = _decimal(numbers[1], "duty") if len(numbers) == 2 else 0.0
                return Channel.pwm_out(index, pin, _decimal(numbers[0], "frequency"), duty, open_drain)
        if type_name == "freq_in" and len(options) <= 3:
            pull = options.pop(0) if options and options[0] in PULL_NAMES else "none"
            if len(options) <= 2:
                periods = _number(options[0], 1, FREQ_MAX_PERIODS, "periods") if options else 16
                timeout_ms = (_number(options[1], FREQ_MIN_TIMEOUT_MS, FREQ_MAX_TIMEOUT_MS, "timeout_ms")
                              if len(options) == 2 else 1000)
                return Channel.freq_in(index, pin, PULL_NAMES.index(pull), periods, timeout_ms)
    except ValueError as error:
        raise ValueError(f"Channel {index} {spec!r}: {error}") from None
    if type_name not in CHANNEL_TYPE_NAMES.values():
        raise ValueError(f"Channel {index} {spec!r}: unknown type {type_name!r}")
    raise ValueError(f"Channel {index} {spec!r}: too many options")


def format_reading(channel: Channel, value: int | AdcReading | PwmReading | FreqReading) -> str:
    head = f"ch {channel.index} {channel.type_name} {pin_name(channel.pin)}:"
    if isinstance(value, AdcReading):
        return f"{head} mean {value.mean:.2f}  min {value.min}  max {value.max}"
    if isinstance(value, PwmReading):
        if not value.running:
            return f"{head} stopped"
        return f"{head} {value.frequency_hz:.10g} Hz  duty {value.duty_percent:.3f} %"
    if isinstance(value, FreqReading):
        measured = (f"{value.frequency_hz:.10g} Hz  duty {value.duty_percent:.3f} %  ({value.periods} periods)"
                    if value.has_signal else f"no signal, level {value.level}")
        return f"{head} {measured}  pulses {value.pulses}"
    return f"{head} {value}"


def _configure(device: Device, args: argparse.Namespace) -> None:
    if args.channels or args.clear:
        device.configure([parse_channel(i, spec) for i, spec in enumerate(args.channels)])
    channels = device.get_config()
    if not channels:
        print("No channels configured")
        return
    for channel in channels:
        print(channel.describe())
    if args.channels and any(channel.is_output for channel in channels):
        print("Outputs are passive (safe state CONFIGURED). 'hilctl enable' drives them.")


def _channel(device: Device, index: int) -> Channel:
    channels = device.get_config()
    if not 0 <= index < len(channels):
        raise ValueError(f"No channel {index}: the device has {len(channels)} channels")
    return channels[index]


def _set(device: Device, args: argparse.Namespace) -> None:
    device.set(args.index, args.value)
    print(f"ch {args.index} = {args.value}")


def _pwm(device: Device, args: argparse.Namespace) -> None:
    device.set_pwm(args.index, args.frequency, args.duty)
    channel = _channel(device, args.index)
    print(format_reading(channel, device.read(channel)))


def _read(device: Device, args: argparse.Namespace) -> None:
    channel = _channel(device, args.index)
    done = 0
    try:
        while args.count == 0 or done < args.count:
            if done:
                sleep(args.period)
            print(format_reading(channel, device.read(channel)), flush=True)
            done += 1
    except KeyboardInterrupt:
        pass


def _enable(device: Device, args: argparse.Namespace) -> None:
    device.enable_outputs()
    print("Outputs enabled: driven with their initial values")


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
    configure = commands.add_parser(
        "configure", parents=[link], help="Set up the device's channels, or show them",
        description="Without channels, show the applied configuration. With channels, replace it atomically. "
                    "Outputs then stay passive until 'hilctl enable'. " + CHANNEL_SPEC_HELP,
        epilog="Pins are MCU pins (PA0..PH15). DAC and ADC values are raw 12-bit counts.")
    configure.add_argument("channels", nargs="*", metavar="TYPE:PIN[:OPTION]", help="Channel specs, in index order")
    configure.add_argument("--clear", action="store_true", help="Remove every channel")
    configure.set_defaults(run=_configure)
    set_ = commands.add_parser("set", parents=[link], help="Drive an output channel (raw value)",
                               description="gpio_out: 0 or 1. dac_out: 0..4095 counts. pwm_out: duty 0..10000 (0.01 %%).")
    set_.add_argument("index", type=int, help="Channel number")
    set_.add_argument("value", type=int, help="Value: 0/1 for gpio_out, 0..4095 for dac_out, 0..10000 for pwm_out")
    set_.set_defaults(run=_set)
    pwm = commands.add_parser("pwm", parents=[link], help="Change frequency and duty of a pwm_out channel",
                              description="Both values take effect at the next PWM period. Prints what the timer reached.")
    pwm.add_argument("index", type=int, help="Channel number")
    pwm.add_argument("frequency", type=float, help="Frequency in Hz, 1..100000")
    pwm.add_argument("duty", type=float, help="Duty in percent, 0..100 (share of the period the pin is high)")
    pwm.set_defaults(run=_pwm)
    read = commands.add_parser("read", parents=[link], help="Read a channel (raw value)")
    read.add_argument("index", type=int, help="Channel number")
    read.add_argument("--count", type=int, default=1, help="Read this many times (default 1, 0 = until Ctrl+C)")
    read.add_argument("--period", type=float, default=0.25, help="Seconds between reads (default 0.25)")
    read.set_defaults(run=_read)
    commands.add_parser("enable", parents=[link], help="Leave the safe state: drive outputs (ENABLE_OUTPUTS)").set_defaults(
        run=_enable)
    args = parser.parse_args(argv)
    if args.run is _configure and args.clear and args.channels:
        parser.error("configure: --clear takes no channels")

    try:
        with serial.Serial(args.port, args.baud, write_timeout=1.0) as port:
            return args.run(Device(port), args) or 0
    except DeviceError as error:
        print(f"hilctl: {error}", file=sys.stderr)
        if error.code == SAFE_STATE_ERROR:
            print("hilctl: outputs are in the safe state; 'hilctl enable' drives them", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"hilctl: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
