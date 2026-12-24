"""Runs test cases on the device: steps, criteria, watchdog, safe state."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from time import monotonic, sleep

from .apply import ApplyError, apply_plan
from .config import Case
from .config.testcase import EXPECT, MEASURE, NO_SIGNAL, PHASES, SET, Criterion, Step, Target
from .device import Device, DeviceError
from .protocol import ADC_IN, FREQ_IN, PWM_OUT, DeviceInfo, HeartbeatStatus

# The board makes its outputs safe on its own if the runner stops for this long.
_WATCHDOG_MS = 1000
_HEARTBEAT_S = 0.25
_POLL_S = 0.01  # pause between the readings of an expect with a timeout
_STOP_POLL_S = 0.05  # longest pause before a stop request is noticed
# TimeoutError and serial.SerialException are OSErrors.
_DEVICE_ERRORS = (ApplyError, DeviceError, OSError)


class _Stopped(Exception):
    """The stop function asked to end the test."""


class Outcome(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"  # measured, and not as expected
    ERROR = "ERROR"  # the device did not answer or refused a command: no verdict possible
    DONE = "DONE"  # a step without a criterion
    NOT_RUN = "NOT RUN"


@dataclass(frozen=True)
class Reading:
    target: Target
    value: float | str
    criterion: Criterion | None = None  # None for a measure step

    @property
    def ok(self) -> bool:
        return self.criterion is None or self.criterion.met(self.value)

    @property
    def text(self) -> str:
        return self.value if isinstance(self.value, str) else f"{self.value:.6g} {self.target.unit}"


@dataclass(frozen=True)
class StepResult:
    phase: str
    number: int  # from 1 in each phase
    step: Step
    outcome: Outcome
    readings: tuple[Reading, ...] = ()
    message: str = ""
    start_s: float = 0.0  # since the start of the test case
    duration_s: float = 0.0


@dataclass
class CaseResult:
    case: Case
    started: datetime
    duration_s: float = 0.0
    steps: list[StepResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # device problems outside the steps, or that it was stopped
    stopped: bool = False  # ended early on request: ERROR, because there is no verdict

    @property
    def outcome(self) -> Outcome:
        outcomes = {step.outcome for step in self.steps}
        if self.errors or Outcome.ERROR in outcomes:
            return Outcome.ERROR
        return Outcome.FAIL if Outcome.FAIL in outcomes else Outcome.PASS

    @property
    def problems(self) -> list[str]:
        """One line per failed reading or device error."""
        lines = list(self.errors)
        for step in self.steps:
            where = f"{step.phase}[{step.number}]"
            lines += [f"{where} {reading.target.name}: expected {reading.criterion.expected}, measured {reading.text}"
                      for reading in step.readings if not reading.ok]
            if step.outcome is Outcome.ERROR:
                lines.append(f"{where} {step.step.text}: {step.message}")
        return lines


class Runner:
    """Runs one case at a time. Each starts from the initial values of its profile and ends in the safe state.

    on_step gets every step as soon as it is over, on_status every heartbeat answer. If stop returns
    True, the test ends within a moment: the teardown is left out and the outputs are made safe.
    """

    def __init__(self, device: Device, clock: Callable[[], float] = monotonic,
                 pause: Callable[[float], None] = sleep, on_step: Callable[[StepResult], None] | None = None,
                 on_status: Callable[[HeartbeatStatus], None] | None = None,
                 stop: Callable[[], bool] | None = None) -> None:
        self.info: DeviceInfo | None = None  # of the last case that reached the device
        self._device = device
        self._clock = clock
        self._pause = pause
        self._on_step = on_step
        self._on_status = on_status
        self._stop = stop
        self._next_beat = 0.0
        self._pwm: dict[str, tuple[float, float]] = {}  # frequency in Hz (0: stopped) and duty in %

    def run(self, case: Case) -> CaseResult:
        result = CaseResult(case, datetime.now().astimezone())
        start = self._clock()
        ready = False
        try:
            try:
                self._check_stop()
                self._prepare(case)
                ready = True
            except _Stopped:
                self._note_stop(result)
            except _DEVICE_ERRORS as error:
                result.errors.append(f"The test could not start: {error}")
            # A failed expect does not stop the case, a device error does. The teardown runs after both.
            going = ready
            for phase in PHASES:
                going = self._run_phase(result, phase, ready and not result.stopped if phase == "teardown" else going,
                                        start)
        finally:  # also on Ctrl+C
            try:
                self._device.reset_to_safe()
                self._device.heartbeat(0)
            except _DEVICE_ERRORS as error:
                result.errors.append(f"The safe state is not confirmed: {error}")
            result.duration_s = self._clock() - start
        return result

    def _prepare(self, case: Case) -> None:
        self.info = apply_plan(self._device, case.plan)
        self._pwm = {bound.name: (bound.scale.hertz(bound.signal.initial), bound.signal.duty)
                     for bound in case.plan.signals if bound.channel.type == PWM_OUT}
        self._device.heartbeat(_WATCHDOG_MS)
        self._next_beat = self._clock() + _HEARTBEAT_S
        self._device.enable_outputs()

    def _run_phase(self, result: CaseResult, phase: str, going: bool, start: float) -> bool:
        for number, step in enumerate(getattr(result.case, phase), 1):
            if not going:
                self._add(result, StepResult(phase, number, step, Outcome.NOT_RUN))
                continue
            begin = self._clock()
            readings, message = (), ""
            try:
                readings = self._execute(step)
                outcome = Outcome.DONE
                if step.kind == EXPECT:
                    outcome = Outcome.PASS if all(reading.ok for reading in readings) else Outcome.FAIL
            except _Stopped:
                self._note_stop(result)
                outcome, message, going = Outcome.NOT_RUN, "stopped", False
            except _DEVICE_ERRORS as error:
                outcome, message, going = Outcome.ERROR, str(error), False
            self._add(result, StepResult(phase, number, step, outcome, readings, message,
                                         begin - start, self._clock() - begin))
        return going

    def _add(self, result: CaseResult, step: StepResult) -> None:
        result.steps.append(step)
        if self._on_step:
            self._on_step(step)

    def _check_stop(self) -> None:
        if self._stop and self._stop():
            raise _Stopped

    @staticmethod
    def _note_stop(result: CaseResult) -> None:
        result.stopped = True
        result.errors.append("Stopped by the user before the end")

    # ---- Steps ----

    def _execute(self, step: Step) -> tuple[Reading, ...]:
        self._check_stop()
        self._feed()
        if step.kind == SET:
            self._set(step)
        elif step.kind == EXPECT:
            return self._expect(step)
        elif step.kind == MEASURE:
            values = self._read(step.targets)
            return tuple(Reading(target, values[target.name]) for target in step.targets)
        else:
            self._wait(step.seconds)
        return ()

    def _set(self, step: Step) -> None:
        pwm = {}  # frequency and duty of one signal go out together
        for write in step.writes:
            bound = write.target.bound
            if bound.channel.type != PWM_OUT:
                self._device.set(bound.channel.index, int(write.raw))
                continue
            hertz, duty = self._pwm[bound.name]
            self._pwm[bound.name] = (hertz, write.raw) if write.target.duty else (write.raw, duty)
            pwm[bound.name] = bound.channel.index
        for name, index in pwm.items():
            hertz, duty = self._pwm[name]
            if hertz:
                self._device.set_pwm(index, hertz, duty)
            else:
                self._device.set(index, 0)  # duty 0: no edges, and the timer keeps its frequency

    def _expect(self, step: Step) -> tuple[Reading, ...]:
        deadline = self._clock() + step.seconds
        while True:
            values = self._read(criterion.target for criterion in step.criteria)
            readings = tuple(Reading(criterion.target, values[criterion.target.name], criterion)
                             for criterion in step.criteria)
            remaining = deadline - self._clock()
            if remaining <= 0 or all(reading.ok for reading in readings):
                return readings
            self._wait(min(_POLL_S, remaining))

    def _read(self, targets: Iterable[Target]) -> dict[str, float | str]:
        """Values by target name. A signal and its duty come from the same reading."""
        raw = {}
        values = {}
        for target in targets:
            channel = target.bound.channel
            if channel.index not in raw:
                raw[channel.index] = self._device.read(channel)
            values[target.name] = _value(target, raw[channel.index])
        return values

    # ---- Time ----

    def _wait(self, seconds: float) -> None:
        end = self._clock() + seconds
        while True:
            self._check_stop()
            self._feed()
            remaining = end - self._clock()
            if remaining <= 0:
                return
            if self._stop:
                remaining = min(remaining, _STOP_POLL_S)
            self._pause(min(remaining, max(self._next_beat - self._clock(), 0.0)))

    def _feed(self) -> None:
        """Keep the board's watchdog quiet, and notice a board that made its outputs safe on its own."""
        if self._clock() < self._next_beat:
            return
        status = self._device.heartbeat(_WATCHDOG_MS)
        self._next_beat = self._clock() + _HEARTBEAT_S
        if self._on_status:
            self._on_status(status)
        if status.is_safe:
            raise DeviceError(f"The board left the test, its outputs are off (safe state {status.safe_state_name})")


def _value(target: Target, reading) -> float | str:
    channel, scale = target.bound.channel, target.bound.scale
    if channel.type == ADC_IN:
        return scale.value(reading.mean)
    if channel.type == FREQ_IN:
        if not reading.has_signal:
            return NO_SIGNAL
        return reading.duty_percent if target.duty else scale.value(reading.frequency_hz)
    return "high" if reading else "low"
