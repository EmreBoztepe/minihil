"""Test cases (testcases/**/*.yaml): schema, and checks against the profile they use.

Loading resolves every signal name, unit and limit, so a mistake in a file never reaches the device.
"""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
from struct import unpack_from
from typing import Annotated, Any, Literal, Self

from pydantic import BeforeValidator, Field, model_validator

from .issues import ERROR, WARNING, ConfigError, Issue
from .loader import Model, Number, load_model, parse_model
from .plan import BoundSignal, Plan, hardware_file, load_plan
from .profile import DacOut, FreqIn, GpioIn, GpioOut, PwmOut
from .scaling import EPSILON

SET, WAIT, EXPECT, MEASURE = "set", "wait", "expect", "measure"
PHASES = ("setup", "steps", "teardown")
NO_SIGNAL = "no_signal"
_KINDS = (SET, WAIT, EXPECT, MEASURE)
_DUTY = "duty"
_DURATION = re.compile(r"(\d+(?:\.\d+)?) ?(ms|s)")


def parse_duration(value: Any) -> float:
    """Seconds of a text such as 50 ms or 2 s. Raises ValueError."""
    match = _DURATION.fullmatch(value) if isinstance(value, str) else None
    seconds = float(match[1]) / (1000 if match[2] == "ms" else 1) if match else 0.0
    if seconds <= 0:
        raise ValueError("expected a duration such as 50 ms or 2 s")
    return seconds


Duration = Annotated[float, BeforeValidator(parse_duration)]


# ---- Schema ----

class _Range(Model):
    """Accepted values: value with a tolerance, or min and/or max."""

    value: Number | None = None
    tolerance: Annotated[Number, Field(gt=0)] | None = None  # in the signal's unit
    tolerance_pct: Annotated[Number, Field(gt=0)] | None = None  # % of value
    min: Number | None = None
    max: Number | None = None

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        tolerances = (self.tolerance is not None) + (self.tolerance_pct is not None)
        if self.value is None:
            if tolerances or (self.min is None and self.max is None):
                raise ValueError("expected value with a tolerance, or min and/or max")
            if self.min is not None and self.max is not None and self.min > self.max:
                raise ValueError("min is greater than max")
            return self
        if self.min is not None or self.max is not None:
            raise ValueError("expected either value or min / max")
        if tolerances != 1:
            raise ValueError("value needs either tolerance or tolerance_pct")
        if self.tolerance_pct is not None and self.value == 0:
            raise ValueError("a percentage of 0 is 0: use tolerance")
        return self


class _Step(Model):
    name: str | None = None
    set: Annotated[dict[str, Any], Field(min_length=1)] | None = None
    wait: Duration | None = None
    expect: Annotated[dict[str, Any], Field(min_length=1)] | None = None
    measure: Annotated[list[str], Field(min_length=1)] | None = None
    timeout: Duration | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        kinds = [kind for kind in _KINDS if getattr(self, kind) is not None]
        if len(kinds) != 1:
            raise ValueError(f"expected exactly one of {', '.join(_KINDS)}" + (f", got {', '.join(kinds)}" * bool(kinds)))
        if self.timeout is not None and self.expect is None:
            raise ValueError("timeout belongs to expect")
        return self


class _CaseInfo(Model):
    id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]
    name: str
    profile: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]  # profiles/<this>.yaml


class _CaseFile(Model):
    format: Literal[0]
    test: _CaseInfo
    setup: list[_Step] = []
    steps: Annotated[list[_Step], Field(min_length=1)]
    teardown: list[_Step] = []


# ---- Resolved test case ----

@dataclass(frozen=True)
class Target:
    """What a step reads or writes: a signal, or the duty of a PWM or frequency signal."""

    bound: BoundSignal
    duty: bool = False

    @property
    def name(self) -> str:
        return f"{self.bound.name}.{_DUTY}" if self.duty else self.bound.name

    @property
    def unit(self) -> str:
        return "%" if self.duty else getattr(self.bound.signal, "unit", "")

    @property
    def words(self) -> tuple[str, ...]:
        """The values of a digital signal; empty for a number."""
        signal = self.bound.signal
        if isinstance(signal, GpioOut):
            return ("open", "closed") if signal.front_end else ("low", "high")
        return ("low", "high") if isinstance(signal, GpioIn) else ()

    @property
    def can_stop(self) -> bool:
        """no_signal may be expected."""
        return isinstance(self.bound.signal, FreqIn) and not self.duty


@dataclass(frozen=True)
class Write:
    target: Target
    raw: float  # GPIO level, DAC counts, Hz or duty in %


@dataclass(frozen=True)
class Criterion:
    """A measured value passes if it equals word, or lies within low..high."""

    target: Target
    expected: str  # for the report
    word: str | None = None
    low: float = float("-inf")
    high: float = float("inf")

    def met(self, value: float | str) -> bool:
        if self.word is not None or isinstance(value, str):
            return value == self.word
        return self.low - EPSILON <= value <= self.high + EPSILON


@dataclass(frozen=True)
class Step:
    kind: str
    name: str | None
    text: str  # for the report
    seconds: float = 0.0  # duration of a wait, timeout of an expect
    writes: tuple[Write, ...] = ()
    criteria: tuple[Criterion, ...] = ()
    targets: tuple[Target, ...] = ()


@dataclass(frozen=True)
class SourceFile:
    """A file the result depends on, with the SHA-256 of its content."""

    role: str
    path: Path
    sha256: str

    @classmethod
    def of(cls, role: str, path: Path) -> "SourceFile":
        return cls(role, path, sha256(path.read_bytes()).hexdigest())


@dataclass(frozen=True)
class Case:
    """A valid test case, ready to run. notes holds its own warnings; the profile's are in plan.notes."""

    id: str
    name: str
    plan: Plan
    setup: tuple[Step, ...]
    steps: tuple[Step, ...]
    teardown: tuple[Step, ...]
    files: tuple[SourceFile, ...]
    notes: tuple[Issue, ...] = ()


def load_cases(path: Path, profiles_dir: Path | None = None, hardware_dir: Path | None = None) -> list[Case]:
    """Load one test file, or every *.yaml of a folder in name order.

    Profiles come from the nearest profiles/ folder above the test file unless profiles_dir is given.
    Raises ConfigError with the problems of all files.
    """
    files = sorted(path.glob("*.yaml")) if path.is_dir() else [path]
    if not files:
        raise ConfigError([Issue(ERROR, str(path), "no *.yaml test files in this folder")])
    profiles = _Profiles(profiles_dir, hardware_dir)
    issues: list[Issue] = []
    cases: list[Case] = []
    first: dict[str, str] = {}
    for file in files:
        try:
            case = _load_case(file, profiles)
        except ConfigError as error:
            issues += error.issues
            continue
        other = first.setdefault(case.id, file.name)
        if other != file.name:
            issues.append(Issue(ERROR, f"{file.name}: test.id", f"{case.id} is already used by {other}"))
        cases.append(case)
    if issues:
        raise ConfigError(issues)
    return cases


def check_case(path: Path, text: str) -> Case:
    """Check text as the content of the test file path, which need not exist. Raises ConfigError."""
    return _load_case(path, _Profiles(None, None), text)


def case_plan(path: Path, profile_id: str) -> Plan:
    """The profile a test file at path would use. Raises ConfigError."""
    return _Profiles(None, None).get(path, profile_id)[0]


def profile_names(path: Path) -> list[str]:
    """Profiles a test file at path can use, from the nearest profiles/ folder above it."""
    for folder in path.resolve().parents:
        if (folder / "profiles").is_dir():
            return sorted(file.stem for file in (folder / "profiles").glob("*.yaml"))
    return []


def targets(plan: Plan, writing: bool) -> list[Target]:
    """Everything a set (writing) or an expect or measure step can name."""
    found = []
    for bound in plan.signals:
        if bound.channel.is_output == writing:
            found.append(Target(bound))
            if isinstance(bound.signal, (PwmOut, FreqIn)):
                found.append(Target(bound, duty=True))
    return found


class _Profiles:
    """Loads each profile once, and reports the problems of a broken one once."""

    def __init__(self, profiles_dir: Path | None, hardware_dir: Path | None) -> None:
        self._profiles_dir = profiles_dir
        self._hardware_dir = hardware_dir
        self._loaded: dict[Path, tuple[Plan, tuple[SourceFile, ...]] | None] = {}

    def get(self, case_file: Path, profile_id: str) -> tuple[Plan, tuple[SourceFile, ...]]:
        path = self._find(case_file, profile_id)
        if path in self._loaded:
            loaded = self._loaded[path]
            if loaded is None:
                raise ConfigError([Issue(ERROR, f"{case_file.name}: test.profile", f"{path.name} has errors")])
            return loaded
        self._loaded[path] = None
        try:
            plan = load_plan(path, self._hardware_dir)
        except ConfigError as error:
            raise ConfigError(_prefixed(path.name, error)) from None
        hardware = hardware_file(path, plan.profile, self._hardware_dir)
        self._loaded[path] = plan, (SourceFile.of("profile", path), SourceFile.of("hardware", hardware))
        return self._loaded[path]

    def _find(self, case_file: Path, profile_id: str) -> Path:
        name = f"{profile_id}.yaml"
        folders = [self._profiles_dir] if self._profiles_dir else [p / "profiles" for p in case_file.resolve().parents]
        for folder in folders:
            if (folder / name).is_file():
                return folder / name
        where = f"in {self._profiles_dir}" if self._profiles_dir else "in a profiles folder above the test file"
        raise ConfigError([Issue(ERROR, f"{case_file.name}: test.profile", f"no {name} {where}")])


def _prefixed(file_name: str, error: ConfigError) -> list[Issue]:
    return [Issue(issue.severity, f"{file_name}: {_one_based(issue.where)}", issue.message) for issue in error.issues]


def _one_based(where: str) -> str:
    """steps.0.wait -> steps[1].wait: steps are counted from 1, as in the report."""
    return re.sub(rf"^({'|'.join(PHASES)})\.(\d+)", lambda m: f"{m[1]}[{int(m[2]) + 1}]", where)


def _load_case(path: Path, profiles: _Profiles, text: str | None = None) -> Case:
    try:
        file = load_model(path, _CaseFile, text)
    except ConfigError as error:
        raise ConfigError(_prefixed(path.name, error)) from None
    plan, sources = profiles.get(path, file.test.profile)
    builder = _Builder(path.name, plan)
    phases = [builder.steps(phase, getattr(file, phase)) for phase in PHASES]
    if builder.issues:
        raise ConfigError(builder.issues)
    notes = ()
    if not any(step.kind == EXPECT for steps in phases for step in steps):
        notes = (Issue(WARNING, f"{path.name}: steps", "no expect: this test cannot fail"),)
    source = SourceFile.of("test case", path) if text is None else SourceFile("test case", path,
                                                                              sha256(text.encode()).hexdigest())
    return Case(file.test.id, file.test.name, plan, *phases, (source, *sources), notes)


class _Builder:
    """Resolves the steps of one file and collects every problem."""

    def __init__(self, file_name: str, plan: Plan) -> None:
        self.issues: list[Issue] = []
        self._file_name = file_name
        self._signals = {bound.name: bound for bound in plan.signals}
        self._fixed_mhz = _shared_timer_frequencies(plan)

    def steps(self, phase: str, steps: list[_Step]) -> tuple[Step, ...]:
        return tuple(self._step(f"{phase}[{number}]", step) for number, step in enumerate(steps, 1))

    def _add(self, where: str, message: str) -> None:
        self.issues.append(Issue(ERROR, f"{self._file_name}: {where}", message))

    def _step(self, where: str, step: _Step) -> Step:
        if step.wait is not None:
            return Step(WAIT, step.name, f"wait {duration_text(step.wait)}", step.wait)
        if step.set is not None:
            text = "set " + ", ".join(f"{key} = {_plain(value)}" for key, value in step.set.items())
            return Step(SET, step.name, text, writes=self._each(f"{where}.set", step.set, True, self._write))
        if step.expect is not None:
            criteria = self._each(f"{where}.expect", step.expect, False, self._criterion)
            limit = f" within {duration_text(step.timeout)}" if step.timeout else ""
            return Step(EXPECT, step.name, f"expect {', '.join(step.expect)}{limit}", step.timeout or 0.0,
                        criteria=criteria)
        targets = self._each(f"{where}.measure", dict.fromkeys(step.measure), False, lambda target, _: target)
        return Step(MEASURE, step.name, f"measure {', '.join(step.measure)}", targets=targets)

    def _each(self, where: str, entries: dict[str, Any], writing: bool, resolve: Callable) -> tuple:
        """Resolve every entry of a step. An entry with a problem is reported and left out."""
        resolved = []
        for key, value in entries.items():
            try:
                target = self._target(key, writing)
                resolved.append(resolve(target, value))
            except ConfigError as error:
                for issue in error.issues:
                    place = "" if issue.where == "file" else f".{issue.where}"
                    self._add(f"{where}.{key}{place}", issue.message)
            except ValueError as error:
                self._add(f"{where}.{key}", str(error))
        return tuple(resolved)

    def _target(self, key: str, writing: bool) -> Target:
        name, dot, field = key.partition(".")
        bound = self._signals.get(name)
        if bound is None:
            raise ValueError(f"the profile has no signal {name}")
        if bound.channel.is_output != writing:
            raise ValueError(f"{name} is {bound.signal.type}: " +
                             ("an input cannot be set" if writing else "only inputs can be measured"))
        if dot and (field != _DUTY or not isinstance(bound.signal, (PwmOut, FreqIn))):
            raise ValueError(f"{bound.signal.type} has no {field!r}" +
                             (", only duty" if isinstance(bound.signal, (PwmOut, FreqIn)) else ""))
        return Target(bound, bool(dot))

    def _write(self, target: Target, value: Any) -> Write:
        signal, scale = target.bound.signal, target.bound.scale
        if target.words:
            if value not in target.words:
                raise ValueError(f"expected {' or '.join(target.words)}, got {value!r}")
            return Write(target, target.words.index(value))
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"expected a number, got {value!r}")
        if target.duty:
            if not 0 <= value <= 100:
                raise ValueError(f"duty must be 0..100 %, got {value:g}")
            return Write(target, float(value))
        if isinstance(signal, DacOut):
            return Write(target, scale.counts(value))
        hertz = scale.hertz(value)
        fixed = self._fixed_mhz.get(target.bound.name)
        if fixed is not None and hertz and round(hertz * 1000) != fixed:
            raise ValueError(f"{hertz:g} Hz, but its timer is shared and stays at {fixed / 1000:g} Hz")
        return Write(target, hertz)

    def _criterion(self, target: Target, value: Any) -> Criterion:
        words = (NO_SIGNAL,) if target.can_stop else target.words
        if isinstance(value, str) and value in words:
            return Criterion(target, value, word=value)
        if target.words or not isinstance(value, dict):
            forms = list(words)
            if not target.words:
                forms += ["{value: ..., tolerance: ...}", "{min: ..., max: ...}"]
            raise ValueError(f"expected {' or '.join(forms)}, got {value!r}")
        accepted = parse_model(value, _Range)
        return Criterion(target, _range_text(accepted, target.unit), None, *_limits(accepted))


def _shared_timer_frequencies(plan: Plan) -> dict[str, int]:
    """Configured frequency in mHz of every pwm_out that shares its timer: the device refuses another one."""
    timers: dict[str, list[BoundSignal]] = {}
    for bound in plan.signals:
        if isinstance(bound.signal, PwmOut):
            timers.setdefault(plan.hardware.pins[bound.signal.pin].timer("pwm"), []).append(bound)
    return {bound.name: unpack_from("<I", bound.channel.params)[0]
            for users in timers.values() if len(users) > 1 for bound in users}


def _limits(accepted: _Range) -> tuple[float, float]:
    if accepted.value is None:
        return (float("-inf") if accepted.min is None else accepted.min,
                float("inf") if accepted.max is None else accepted.max)
    margin = accepted.tolerance or abs(accepted.value) * accepted.tolerance_pct / 100
    return accepted.value - margin, accepted.value + margin


def _range_text(accepted: _Range, unit: str) -> str:
    if accepted.value is not None:
        if accepted.tolerance is not None:
            return f"{accepted.value:.10g} +/- {accepted.tolerance:.10g} {unit}"
        return f"{accepted.value:.10g} {unit} +/- {accepted.tolerance_pct:.10g} %"
    if accepted.min is None:
        return f"at most {accepted.max:.10g} {unit}"
    if accepted.max is None:
        return f"at least {accepted.min:.10g} {unit}"
    return f"{accepted.min:.10g} .. {accepted.max:.10g} {unit}"


def duration_text(seconds: float) -> str:
    return f"{seconds * 1000:.10g} ms" if seconds < 1 else f"{seconds:.10g} s"


def _plain(value: Any) -> str:
    return f"{value:.10g}" if isinstance(value, float) else str(value)
