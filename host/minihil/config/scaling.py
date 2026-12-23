"""Conversion between engineering units, volts or Hz at the ECU, and raw counts."""

from dataclasses import dataclass

# Rounding slack when a converted value is compared with a limit.
EPSILON = 1e-9


def _interpolate(x: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[1] + (x - a[0]) * (b[1] - a[1]) / (b[0] - a[0])


@dataclass(frozen=True)
class Curve:
    """Straight lines between points (value, physical): two for a linear sensor, more for an NTC."""

    points: tuple[tuple[float, float], ...]

    def __post_init__(self) -> None:
        if len(self.points) < 2:
            raise ValueError("expected at least two points")
        pairs = list(zip(self.points, self.points[1:]))
        if any(a[0] >= b[0] for a, b in pairs):
            raise ValueError("the first column must increase from point to point")
        # Otherwise a measured voltage would not have a single value.
        if not (all(a[1] < b[1] for a, b in pairs) or all(a[1] > b[1] for a, b in pairs)):
            raise ValueError("the second column must always increase or always decrease")

    def physical(self, value: float) -> float:
        """Volts or Hz for a value to drive. Values outside the points are refused."""
        low, high = self.points[0][0], self.points[-1][0]
        if not low <= value <= high:
            raise ValueError(f"{value:g} is outside the points ({low:g}..{high:g})")
        return _along(self.points, value)

    def value(self, physical: float) -> float:
        """Value for a measurement. The end lines continue, so an overshoot stays visible."""
        swapped = tuple((p, v) for v, p in self.points)
        return _along(swapped if swapped[0][0] < swapped[-1][0] else swapped[::-1], physical)


def _along(points: tuple[tuple[float, float], ...], x: float) -> float:
    for a, b in zip(points, points[1:]):
        if x <= b[0]:
            break
    return _interpolate(x, a, b)


@dataclass(frozen=True)
class AnalogScale:
    """dac_out and adc_in. Volts are at the ECU pin, counts at the HIL pin."""

    unit: str
    curve: Curve | None
    gain: float  # ECU volts / HIL volts
    vref_v: float
    max_count: int
    limits_v: tuple[float, float] | None = None  # what may be driven; None for an input

    @property
    def full_scale_v(self) -> float:
        return self.vref_v * self.gain

    def volts(self, value: float) -> float:
        return self.curve.physical(value) if self.curve else value

    def counts_from_volts(self, volts: float) -> int:
        """DAC counts for a voltage at the ECU, refused outside limits_v."""
        low, high = self.limits_v or (0.0, self.full_scale_v)
        if not low - EPSILON <= volts <= high + EPSILON:
            raise ValueError(f"{volts:g} V is outside the limits ({low:g}..{high:g} V)")
        return min(max(round(volts / self.full_scale_v * self.max_count), 0), self.max_count)

    def counts(self, value: float) -> int:
        return self.counts_from_volts(self.volts(value))

    def value(self, counts: float) -> float:
        volts = counts / self.max_count * self.full_scale_v
        return self.curve.value(volts) if self.curve else volts


@dataclass(frozen=True)
class FrequencyScale:
    """pwm_out and freq_in."""

    unit: str
    curve: Curve | None
    limits_hz: tuple[float, float] | None = None  # what may be driven; None for an input

    def hertz(self, value: float) -> float:
        """Frequency for a value to drive. 0 means no signal and is always allowed."""
        hertz = self.curve.physical(value) if self.curve else value
        if self.limits_hz and hertz != 0:
            low, high = self.limits_hz
            if not low - EPSILON <= hertz <= high + EPSILON:
                raise ValueError(f"{hertz:g} Hz is outside the limits ({low:g}..{high:g} Hz, or 0 for no signal)")
        return hertz

    def value(self, hertz: float) -> float:
        return self.curve.value(hertz) if self.curve else hertz
