"""The six types of signals: names, defaults and what follows from their fields. Works on fields with errors too."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from minihil.config.hardware import Hardware
from minihil.config.loader import Model
from minihil.config.plan import SWITCHABLE
from minihil.config.profile import AdcIn, DacOut, FreqIn, GpioIn, GpioOut, PwmOut
from minihil.config.scaling import Curve

from .expectation import is_number, plain

OUTPUTS, INPUTS, BROKEN = "output", "input", "broken"
_FREQUENCY_TOP = 1000  # Hz: end of the first conversion of a frequency without limits


@dataclass(frozen=True)
class Kind:
    model: type[Model]
    group: str
    text: str
    icon: str
    hint: str
    new_name: str
    base_unit: str = ""  # what the board drives or measures; other units need points
    limits: str = ""  # field with the limits


KINDS = {
    "gpio_out": Kind(GpioOut, OUTPUTS, "Dijital", "digital_out", "Dijital çıkış: iki seviye veya anahtar",
                     "DIGITAL_OUT"),
    "dac_out": Kind(DacOut, OUTPUTS, "Analog", "analog_out", "Analog çıkış: voltaj", "ANALOG_OUT", "V", "limits_v"),
    "pwm_out": Kind(PwmOut, OUTPUTS, "PWM", "pwm_out", "PWM çıkışı: frekans ve duty", "PWM_OUT", "Hz", "limits_hz"),
    "gpio_in": Kind(GpioIn, INPUTS, "Dijital", "digital_in", "Dijital giriş: seviye okur", "DIGITAL_IN"),
    "adc_in": Kind(AdcIn, INPUTS, "Analog", "analog_in", "Analog giriş: voltaj ölçer", "ANALOG_IN", "V"),
    "freq_in": Kind(FreqIn, INPUTS, "Frekans", "pwm_in", "Frekans girişi: frekans ve duty ölçer", "FREQ_IN", "Hz"),
}
_Fields = dict[str, Any]


def kind_of(fields: Any) -> str:
    """Key of KINDS, empty if the signal has no known type."""
    kind = fields.get("type") if isinstance(fields, dict) else None
    return kind if isinstance(kind, str) and kind in KINDS else ""


def default(kind: str, key: str) -> Any:
    """What a field means that is not in the file. For a field that must be there, a value nothing equals."""
    return KINDS[kind].model.model_fields[key].default


def unit_of(fields: _Fields) -> str:
    return str(fields.get("unit") or KINDS[fields["type"]].base_unit)


def with_fields(fields: _Fields, changes: _Fields) -> _Fields:
    """Change fields; one with its default value leaves the file."""
    result = dict(fields)
    for key, value in changes.items():
        if value is None or value == default(fields["type"], key):
            result.pop(key, None)
        else:
            result[key] = value
    return result


# ---- Front ends ----

def fits(kind: str, front_end: Any) -> bool:
    return isinstance(front_end, dict) and ("switch" if kind in SWITCHABLE else "gain") in front_end


def gain_of(fields: _Fields, front_ends: dict[str, Any]) -> float:
    front_end = front_ends.get(fields.get("front_end"))
    gain = front_end.get("gain") if isinstance(front_end, dict) else None
    return gain if is_number(gain) and gain > 0 else 1.0


def words(fields: _Fields) -> list[tuple[str, str]]:
    """States of a digital output as shown, and as written in the file."""
    return [("açık", "open"), ("kapalı", "closed")] if fields.get("front_end") else [("low", "low"), ("high", "high")]


def with_front_end(fields: _Fields, name: str | None) -> _Fields:
    """The states have other words behind a switch: open is low, closed is high."""
    result = with_fields(fields, {"front_end": name})
    if fields["type"] == "gpio_out":
        old, new = ([word for _, word in words(f)] for f in (fields, result))
        if fields.get("initial") in old:
            result["initial"] = new[old.index(fields["initial"])]
    return result


# ---- Limits and units ----

def limits_of(fields: _Fields, front_ends: dict[str, Any], hardware: Hardware | None) -> tuple[float, float] | None:
    """What may be driven or can be measured, in V at the ECU or in Hz. None if it is unknown."""
    kind = fields["type"]
    own = fields.get(KINDS[kind].limits) if KINDS[kind].limits else None
    if isinstance(own, list) and len(own) == 2 and all(map(is_number, own)):
        return own[0], own[1]
    return None if own is not None else default_limits(fields, front_ends, hardware)


def default_limits(fields: _Fields, front_ends: dict[str, Any],
                   hardware: Hardware | None) -> tuple[float, float] | None:
    kind = fields["type"]
    if hardware is None or not KINDS[kind].base_unit:
        return None
    if kind == "pwm_out":
        return hardware.timers.pwm_range_hz
    if kind == "freq_in":
        return None
    gain = gain_of(fields, front_ends)
    low, high = hardware.analog.dac.buffered_range_v if kind == "dac_out" else (0.0, hardware.analog.vref_v)
    return round(low * gain, 6), round(high * gain, 6)


def with_unit(fields: _Fields, unit: str, front_ends: dict[str, Any], hardware: Hardware | None) -> _Fields:
    """Another unit. One that the board does not know gets points to convert it, which the user then corrects."""
    kind = fields["type"]
    base, old = KINDS[kind].base_unit, unit_of(fields)
    unit = unit or base
    if unit == old:
        return fields
    if base not in (unit, old):
        return with_fields(fields, {"unit": unit})
    if unit == base:
        initial = _converted(fields.get("initial"), fields.get("points"), back=False)
        result = with_fields(fields, {"unit": None, "points": None})
    else:
        low, high = limits_of(fields, front_ends, hardware) or (0, _FREQUENCY_TOP)
        if base == "Hz":
            low, high = 0, high if fields.get("limits_hz") else _FREQUENCY_TOP
        points = [[0, plain(low)], [100, plain(high)]]
        initial = _converted(fields.get("initial"), points, back=True)
        result = with_fields(fields, {"unit": unit, "points": points})
    if "initial" in fields:
        result["initial"] = initial
    return result


def _converted(initial: Any, points: Any, back: bool) -> int | float:
    """The same start in the other unit. back: from V or Hz to the unit of the points."""
    try:
        curve = Curve(tuple((x, y) for x, y in points))
        if not back:
            return plain(round(curve.physical(initial), 6))
        return plain(round(min(max(curve.value(initial), points[0][0]), points[-1][0]), 6))
    except (TypeError, ValueError):
        return 0


# ---- New signals ----

def new_name(kind: str, used: Iterable[str]) -> str:
    return numbered(KINDS[kind].new_name, used)


def numbered(base: str, used: Iterable[str]) -> str:
    names, number = set(used), 1
    while f"{base}_{number}" in names:
        number += 1
    return f"{base}_{number}"


def new_fields(kind: str, pin: str, hardware: Hardware) -> _Fields:
    """Starts with the least an output can do."""
    initial = {"gpio_out": "low", "dac_out": plain(hardware.analog.dac.buffered_range_v[0]), "pwm_out": 0}
    return {"type": kind, "pin": pin} | ({"initial": initial[kind]} if kind in initial else {})
