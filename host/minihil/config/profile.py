"""Schema of profiles/*.yaml: ECU signals on HIL pins, in engineering units."""

from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, model_validator

from ..protocol import FREQ_MAX_PERIODS, FREQ_MAX_TIMEOUT_MS, FREQ_MIN_TIMEOUT_MS
from .hardware import PinName
from .loader import Integer, Model, Number
from .scaling import Curve

SignalName = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]*$")]


def _curve(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    Curve(tuple(points))
    return points


def _ordered(limits: tuple[float, float]) -> tuple[float, float]:
    if limits[0] >= limits[1]:
        raise ValueError("expected [low, high] with low < high")
    return limits


Points = Annotated[list[tuple[Number, Number]], AfterValidator(_curve)]
Limits = Annotated[tuple[Number, Number], AfterValidator(_ordered)]


class FrontEnd(Model):
    """Circuit between the HIL pin and the ECU pin: a gain or a switch."""

    gain: Annotated[Number, Field(gt=0)] | None = None  # ECU volts = HIL volts x gain
    switch: Literal["gnd", "vbat"] | None = None  # HIL pin high = contact closed

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        if (self.gain is None) == (self.switch is None):
            raise ValueError("expected either gain or switch")
        return self


class _Signal(Model):
    pin: PinName
    front_end: str | None = None
    force: Annotated[bool, Field(strict=True)] = False  # use a pin the hardware file says to avoid


class _Scaled(_Signal):
    """A signal in an engineering unit. points: [[value, volts at the ECU or Hz], ...]."""

    unit: str
    points: Points | None = None

    @model_validator(mode="after")
    def _unit_matches_points(self) -> Self:
        base = type(self).model_fields["unit"].default
        if self.unit != base and self.points is None:
            raise ValueError(f"unit {self.unit!r} needs points to convert it to {base}")
        if self.unit == base and self.points is not None:
            raise ValueError(f"points convert to {base}: give the unit of their first column")
        return self


class GpioOut(_Signal):
    type: Literal["gpio_out"]
    # open / closed behind a switch front end, low / high directly on the pin
    initial: Literal["open", "closed", "low", "high"]
    drive: Literal["push_pull", "open_drain"] = "push_pull"


class GpioIn(_Signal):
    type: Literal["gpio_in"]
    pull: Literal["none", "up", "down"] = "none"


class DacOut(_Scaled):
    type: Literal["dac_out"]
    unit: str = "V"
    limits_v: Limits | None = None  # at the ECU; default: the DAC's linear range
    initial: Number


class AdcIn(_Scaled):
    type: Literal["adc_in"]
    unit: str = "V"
    samples: Annotated[Integer, Field(ge=1, le=255)] = 16


class PwmOut(_Scaled):
    type: Literal["pwm_out"]
    unit: str = "Hz"
    limits_hz: Limits | None = None  # default: the board's PWM range
    duty: Annotated[Number, Field(ge=0, le=100)] = 50.0  # share of the period the pin is high
    initial: Number  # 0 Hz: no signal
    drive: Literal["push_pull", "open_drain"] = "push_pull"


class FreqIn(_Scaled):
    type: Literal["freq_in"]
    unit: str = "Hz"
    pull: Literal["none", "up", "down"] = "none"
    periods: Annotated[Integer, Field(ge=1, le=FREQ_MAX_PERIODS)] = 16
    timeout_ms: Annotated[Integer, Field(ge=FREQ_MIN_TIMEOUT_MS, le=FREQ_MAX_TIMEOUT_MS)] = 1000


Signal = Annotated[GpioOut | GpioIn | DacOut | AdcIn | PwmOut | FreqIn, Field(discriminator="type")]


class ProfileInfo(Model):
    id: str
    name: str
    hardware: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]  # hardware/<this>.yaml


class Unmapped(Model):
    """ECU pins left without a HIL channel, and why."""

    pins: list[str]
    reason: str


class Profile(Model):
    format: Literal[0]
    profile: ProfileInfo
    front_ends: dict[str, FrontEnd] = {}
    signals: Annotated[dict[SignalName, Signal], Field(min_length=1)]
    unmapped: list[Unmapped] = []

    @model_validator(mode="after")
    def _unmapped_is_not_a_signal(self) -> Self:
        both = [pin for entry in self.unmapped for pin in entry.pins if pin in self.signals]
        if both:
            raise ValueError(f"both in signals and unmapped: {', '.join(both)}")
        return self
