"""Checks a profile against its hardware file and turns it into device channels."""

from dataclasses import dataclass
from pathlib import Path

from ..protocol import PULL_NAMES, Channel, parse_pin
from .hardware import Hardware, Pin
from .issues import ERROR, INFO, WARNING, ConfigError, Issue
from .loader import load_model
from .profile import AdcIn, DacOut, FreqIn, FrontEnd, GpioIn, GpioOut, Profile, PwmOut
from .scaling import EPSILON, AnalogScale, Curve, FrequencyScale

CAPABILITY = {"gpio_out": "gpio", "gpio_in": "gpio", "dac_out": "dac", "adc_in": "adc",
              "pwm_out": "pwm", "freq_in": "freq"}
# Outputs of these types can sit behind a switch; all other signals only behind a gain.
SWITCHABLE = ("gpio_out", "pwm_out")
# Timer setting of a stopped pwm_out: duty 0, so no edge leaves the pin. The device needs a frequency.
_STOPPED_HZ = 1000.0

AnySignal = GpioOut | GpioIn | DacOut | AdcIn | PwmOut | FreqIn
Scale = AnalogScale | FrequencyScale | None


@dataclass(frozen=True)
class BoundSignal:
    """An ECU signal, its device channel and its unit conversion (None for GPIO)."""

    name: str
    signal: AnySignal
    channel: Channel
    scale: Scale


@dataclass(frozen=True)
class Plan:
    """A valid profile, ready to send. notes holds its warnings and remarks."""

    profile: Profile
    hardware: Hardware
    signals: tuple[BoundSignal, ...]  # in channel order
    notes: tuple[Issue, ...]

    @property
    def channels(self) -> list[Channel]:
        return [bound.channel for bound in self.signals]


def load_plan(profile_path: Path, hardware_dir: Path | None = None, text: str | None = None) -> Plan:
    """Load a profile and its hardware file, by default from ../hardware next to the profile's folder.

    text replaces the content of the profile, for example while it is being edited.
    """
    profile = load_model(profile_path, Profile, text)
    return build_plan(profile, load_model(hardware_file(profile_path, profile, hardware_dir), Hardware))


def hardware_file(profile_path: Path, profile: Profile, hardware_dir: Path | None = None) -> Path:
    directory = hardware_dir or profile_path.resolve().parent.parent / "hardware"
    return directory / f"{profile.profile.hardware}.yaml"


def build_plan(profile: Profile, hardware: Hardware) -> Plan:
    """Raises ConfigError with every problem found, not only the first."""
    builder = _Builder(profile, hardware)
    signals = builder.build()
    if any(issue.severity == ERROR for issue in builder.issues):
        raise ConfigError(builder.issues)
    return Plan(profile, hardware, signals, tuple(builder.issues))


class _Builder:
    def __init__(self, profile: Profile, hardware: Hardware) -> None:
        self.profile = profile
        self.hardware = hardware
        self.issues: list[Issue] = []
        self.scales: dict[str, Scale] = {}
        self.pwm_hz: dict[str, float] = {}

    def build(self) -> tuple[BoundSignal, ...]:
        signals = self.profile.signals
        self._check_unused_front_ends()
        for name, signal in signals.items():
            self._check_pin(name, signal)
            front_end = self._front_end(name, signal)
            self.scales[name] = self._scale(name, signal, front_end)
        self._check_shared_pins()
        self._check_timers()
        if any(issue.severity == ERROR for issue in self.issues):
            return ()
        return tuple(BoundSignal(name, signal, self._channel(index, name, signal), self.scales[name])
                     for index, (name, signal) in enumerate(signals.items()))

    def _add(self, severity: str, name: str, key: str, message: str) -> None:
        self.issues.append(Issue(severity, f"signals.{name}.{key}", message))

    # ---- Pins ----

    def _check_pin(self, name: str, signal: AnySignal) -> None:
        pin = self.hardware.pins.get(signal.pin)
        if pin is None:
            self._add(ERROR, name, "pin", f"{self.hardware.board.id} has no pin {signal.pin}")
            return
        if pin.reserved == "always":
            self._add(ERROR, name, "pin", f"{signal.pin} is reserved by the firmware: {pin.onboard}")
            return
        capability = CAPABILITY[signal.type]
        if capability not in pin.caps:
            able = [n for n, p in self.hardware.pins.items() if capability in p.caps and p.reserved != "always"]
            choice = f"; pins that can: {', '.join(able)}" if capability != "gpio" else ""
            self._add(ERROR, name, "pin", f"{signal.pin} cannot be {signal.type}{choice}")
        if pin.reserved:
            self._add(WARNING, name, "pin",
                      f"{signal.pin} is the host link in the {pin.reserved.upper()} firmware build, "
                      "which rejects this profile")
        self._check_onboard(name, signal, pin)

    def _check_onboard(self, name: str, signal: AnySignal, pin: Pin) -> None:
        if pin.level == "avoid" and not signal.force:
            self._add(ERROR, name, "pin", f"avoid {signal.pin}: {pin.onboard} (force: true overrides)")
        elif pin.level in ("avoid", "warn"):
            self._add(WARNING, name, "pin", f"{signal.pin} is shared on the board: {pin.onboard}")
        elif pin.level == "info":
            self._add(INFO, name, "pin", f"{signal.pin}: {pin.onboard}")

    def _check_shared_pins(self) -> None:
        users: dict[str, str] = {}
        for name, signal in self.profile.signals.items():
            first = users.setdefault(signal.pin, name)
            if first != name:
                self._add(ERROR, name, "pin", f"{signal.pin} is already used by {first}")

    # ---- Timers: the rules of PROTOCOL.md section 8.14 ----

    def _check_timers(self) -> None:
        first: dict[str, str] = {}
        for name, signal in self.profile.signals.items():
            pin = self.hardware.pins.get(signal.pin)
            timer = pin.timer(CAPABILITY[signal.type]) if pin else None
            if timer is None:
                continue
            other = first.setdefault(timer, name)
            if other == name:
                continue
            if not (isinstance(signal, PwmOut) and isinstance(self.profile.signals[other], PwmOut)):
                self._add(ERROR, name, "pin", f"{signal.pin} needs {timer}, which {other} already uses")
                continue
            self._add(WARNING, name, "pin",
                      f"shares {timer} with {other}: both always run at the same frequency")
            if name not in self.pwm_hz or other not in self.pwm_hz:
                continue
            mine, theirs = self.pwm_hz[name], self.pwm_hz[other]
            if mine and theirs and round(mine * 1000) != round(theirs * 1000):
                self._add(ERROR, name, "initial",
                          f"{mine:g} Hz, but {other} runs the same timer {timer} at {theirs:g} Hz")
            elif not theirs:
                first[timer] = name  # compare later signals with one that runs, if there is any

    def _stopped_hz(self, name: str) -> float:
        """A stopped output keeps its timer's frequency, or the device reports TIMER_CONFLICT."""
        pins, signals = self.hardware.pins, self.profile.signals
        timer = pins[signals[name].pin].timer("pwm")
        running = (hz for other, hz in self.pwm_hz.items() if hz and pins[signals[other].pin].timer("pwm") == timer)
        return next(running, _STOPPED_HZ)

    # ---- Front ends and scaling ----

    def _check_unused_front_ends(self) -> None:
        used = {signal.front_end for signal in self.profile.signals.values()}
        for name in self.profile.front_ends:
            if name not in used:
                self.issues.append(Issue(WARNING, f"front_ends.{name}", "not used by any signal"))

    def _front_end(self, name: str, signal: AnySignal) -> FrontEnd | None:
        if signal.front_end is None:
            return None
        front_end = self.profile.front_ends.get(signal.front_end)
        if front_end is None:
            self._add(ERROR, name, "front_end", f"front_ends has no {signal.front_end!r}")
        elif (front_end.switch is not None) != (signal.type in SWITCHABLE):
            kind = "switch" if signal.type in SWITCHABLE else "gain"
            self._add(ERROR, name, "front_end", f"{signal.type} needs a {kind} front end, {signal.front_end} is not one")
            return None
        return front_end

    def _scale(self, name: str, signal: AnySignal, front_end: FrontEnd | None) -> Scale:
        gain = front_end.gain if front_end and front_end.gain else 1.0
        if isinstance(signal, GpioOut):
            words = ("open", "closed") if signal.front_end else ("low", "high")
            if signal.initial not in words:
                place = "behind a front end" if signal.front_end else "without a front end"
                self._add(ERROR, name, "initial", f"{' or '.join(words)} expected {place}, got {signal.initial}")
            return None
        if isinstance(signal, GpioIn):
            return None
        curve = Curve(tuple(signal.points)) if signal.points else None
        if isinstance(signal, DacOut):
            return self._dac_scale(name, signal, curve, gain)
        if isinstance(signal, AdcIn):
            scale = AnalogScale(signal.unit, curve, gain, self.hardware.analog.vref_v,
                                self.hardware.analog.adc.max_count)
            if curve and max(volts for _, volts in curve.points) > scale.full_scale_v + EPSILON:
                self._add(WARNING, name, "points", f"the ADC saturates at {scale.full_scale_v:g} V")
            return scale
        if isinstance(signal, PwmOut):
            return self._pwm_scale(name, signal, curve)
        return FrequencyScale(signal.unit, curve)

    def _dac_scale(self, name: str, signal: DacOut, curve: Curve | None, gain: float) -> AnalogScale:
        analog = self.hardware.analog
        linear = tuple(volts * gain for volts in analog.dac.buffered_range_v)
        scale = AnalogScale(signal.unit, curve, gain, analog.vref_v, analog.dac.max_count, signal.limits_v or linear)
        low, high = scale.limits_v
        if low < -EPSILON or high > scale.full_scale_v + EPSILON:
            self._add(ERROR, name, "limits_v", f"the DAC reaches only 0..{scale.full_scale_v:g} V at the ECU")
        elif low < linear[0] - EPSILON or high > linear[1] + EPSILON:
            self._add(WARNING, name, "limits_v",
                      f"the DAC output is accurate only within {linear[0]:g}..{linear[1]:g} V at the ECU")
        for value, volts in curve.points if curve else ():
            if not low - EPSILON <= volts <= high + EPSILON:
                self._add(ERROR, name, "points", f"{value:g} {signal.unit} = {volts:g} V is outside the limits "
                                                 f"({low:g}..{high:g} V)")
        self._check_initial(name, lambda: scale.counts(signal.initial))
        return scale

    def _pwm_scale(self, name: str, signal: PwmOut, curve: Curve | None) -> FrequencyScale:
        board_low, board_high = self.hardware.timers.pwm_range_hz
        scale = FrequencyScale(signal.unit, curve, signal.limits_hz or (board_low, board_high))
        low, high = scale.limits_hz
        if low < board_low or high > board_high:
            self._add(ERROR, name, "limits_hz", f"the board generates {board_low:g}..{board_high:g} Hz")
        for value, hertz in curve.points if curve else ():
            if hertz != 0 and not low - EPSILON <= hertz <= high + EPSILON:
                self._add(ERROR, name, "points", f"{value:g} {signal.unit} = {hertz:g} Hz is outside the limits "
                                                 f"({low:g}..{high:g} Hz)")
        hertz = self._check_initial(name, lambda: scale.hertz(signal.initial))
        if hertz is not None:
            self.pwm_hz[name] = hertz
        return scale

    def _check_initial(self, name, convert):
        try:
            return convert()
        except ValueError as error:
            self._add(ERROR, name, "initial", str(error))
            return None

    # ---- Channels ----

    def _channel(self, index: int, name: str, signal: AnySignal) -> Channel:
        pin = parse_pin(signal.pin)
        if isinstance(signal, GpioOut):
            return Channel.gpio_out(index, pin, int(signal.initial in ("closed", "high")), signal.drive == "open_drain")
        if isinstance(signal, GpioIn):
            return Channel.gpio_in(index, pin, PULL_NAMES.index(signal.pull))
        if isinstance(signal, DacOut):
            return Channel.dac_out(index, pin, self.scales[name].counts(signal.initial))
        if isinstance(signal, AdcIn):
            return Channel.adc_in(index, pin, signal.samples)
        if isinstance(signal, PwmOut):
            hertz = self.pwm_hz[name]
            return Channel.pwm_out(index, pin, hertz or self._stopped_hz(name), signal.duty if hertz else 0.0,
                                   signal.drive == "open_drain")
        return Channel.freq_in(index, pin, PULL_NAMES.index(signal.pull), signal.periods, signal.timeout_ms)
