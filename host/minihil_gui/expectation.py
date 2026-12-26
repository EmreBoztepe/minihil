"""The expected value of a signal as one line of text: 1.0 ± 0.03 V, 1000 ± 1 %, ≥ 2.5 V, 0.5 … 1.2 V.

parse() and text_of() translate between that line and what a test file holds.
"""

import re
from typing import Any

from minihil.config.testcase import NO_SIGNAL, Target

NO_SIGNAL_TEXT = "sinyal yok"
# Forms of an expected number, by the keys that the file uses for them.
FORMS = {("value", "tolerance"): "Değer ± tolerans", ("value", "tolerance_pct"): "Değer ± yüzde",
         ("min", "max"): "En az – en çok", ("min",): "En az", ("max",): "En çok"}
_POINTS, _RELATIVE = "puan", "% bağıl"  # 40 % ± 1 puan is 39 to 41 %, 40 % ± 1 % bağıl is 39.6 to 40.4 %

_NUMBER = r"([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)"
_PLUS_MINUS = r"\s*(?:±|\+/-|\+-)\s*"
_TO = r"(?:\s*(?:…|–|\.{2,3})\s*|\s+-\s+)"


def text_of(value: Any, target: Target) -> str:
    """Empty if the value has errors."""
    form, unit = form_of(value), f" {target.unit}" if target.unit else ""
    if form == (NO_SIGNAL,):
        return NO_SIGNAL_TEXT
    if form == ("value", "tolerance"):
        if target.unit == "%":
            return f"{value['value']} % ± {value['tolerance']} {_POINTS}"
        return f"{value['value']} ± {value['tolerance']}{unit}"
    if form == ("value", "tolerance_pct"):
        return f"{value['value']}{unit} ± {value['tolerance_pct']} {_RELATIVE if target.unit == '%' else '%'}"
    if form == ("min", "max"):
        return f"{value['min']} … {value['max']}{unit}"
    return f"{'≥' if form == ('min',) else '≤'} {value[form[0]]}{unit}" if form else ""


def parse(text: str, target: Target, old: Any = None) -> Any:
    """Expected value for the file. A number alone keeps the tolerance of old. Raises ValueError."""
    text = text.strip().replace("−", "-")
    if text.casefold() in (NO_SIGNAL_TEXT, NO_SIGNAL):
        if not target.can_stop:
            raise ValueError(f"'{NO_SIGNAL_TEXT}' yalnız frekans girişinde beklenebilir")
        return NO_SIGNAL
    unit = rf"(?:\s*{re.escape(target.unit)})?" if target.unit else ""
    if match := re.fullmatch(_NUMBER + unit, text):
        number, form = _number(match[1]), form_of(old) or ()
        value = {**old, "value": number} if "value" in form else {"value": number, "tolerance": tolerance(target)}
    elif match := re.fullmatch(rf"{_NUMBER}{unit}{_PLUS_MINUS}(%?)\s*{_NUMBER}\s*(.*)", text):
        value = {"value": _number(match[1]),
                 _tolerance_key(match[2] + match[4].casefold(), target): _number(match[3])}
    elif match := re.fullmatch(rf"(>=|>|≥|<=|<|≤)\s*{_NUMBER}{unit}", text):
        value = {"min" if match[1] in (">=", ">", "≥") else "max": _number(match[2])}
    elif match := re.fullmatch(_NUMBER + unit + _TO + _NUMBER + unit, text):
        value = {"min": _number(match[1]), "max": _number(match[2])}
    else:
        raise ValueError(f"beklenti anlaşılmadı. {hint(target)}")
    if min(value.get("tolerance", 1), value.get("tolerance_pct", 1)) <= 0:
        raise ValueError("tolerans 0'dan büyük olmalı")
    if "tolerance_pct" in value and value["value"] == 0:
        raise ValueError("0'ın yüzdesi 0'dır, toleransı birimiyle yaz")
    if "min" in value and "max" in value and value["min"] > value["max"]:
        raise ValueError("en az değeri en çok değerinden büyük")
    return value


def hint(target: Target) -> str:
    unit = f" {_POINTS if target.unit == '%' else target.unit}" if target.unit else ""
    examples = [f"1.0 ± 0.03{unit}", f"100 ± 1 {_RELATIVE if target.unit == '%' else '%'}", "> 2.5", "0.5 … 1.2"]
    return "Örnekler: " + ", ".join(examples + [NO_SIGNAL_TEXT] * target.can_stop)


def range_of(text: str, unit: str) -> list[int | float] | None:
    """Two limits, such as 0.4 … 5 V."""
    end = rf"(?:\s*{re.escape(unit)})?"
    match = re.fullmatch(_NUMBER + end + _TO + _NUMBER + end, text.strip().replace("−", "-"))
    return [_number(match[1]), _number(match[2])] if match else None


def _tolerance_key(suffix: str, target: Target) -> str:
    if suffix == _RELATIVE or suffix == "%" and target.unit != "%":
        return "tolerance_pct"
    if suffix == "%":  # both readings are common, and a wrong guess would change the verdict
        raise ValueError(f"yüzde ölçen kanalda tolerans '{_POINTS}' veya '{_RELATIVE}' ile yazılır")
    if suffix in ("", _POINTS if target.unit == "%" else target.unit.casefold()):
        return "tolerance"
    raise ValueError(f"tolerans birimi '{suffix}' olamaz. {hint(target)}")


def _number(text: str) -> int | float:
    return plain(float(text.replace(",", ".")))


def form_of(value: Any) -> tuple[str, ...] | None:
    """Key of FORMS, or no_signal; None if the value has errors."""
    if value == NO_SIGNAL:
        return (NO_SIGNAL,)
    if isinstance(value, dict) and all(map(is_number, value.values())):
        return next((form for form in FORMS if set(form) == set(value)), None)
    return None


def tolerance(target: Target) -> float:
    """A starting point."""
    return 0.05 if target.unit == "V" else 1


def converted(value: Any, form: tuple[str, ...], target: Target) -> Any:
    """The same expectation in another form, as far as possible."""
    if form == (NO_SIGNAL,):
        return NO_SIGNAL
    old = {key: number for key, number in value.items() if is_number(number)} if isinstance(value, dict) else {}
    low, high = old.get("min"), old.get("max")
    middle = old.get("value", (low + high) / 2 if None not in (low, high) else low if high is None else high) or 0
    margin = old.get("tolerance", abs(middle) * old.get("tolerance_pct", 0) / 100) or (
        (high - low) / 2 if None not in (low, high) else 0) or tolerance(target)
    if form == ("value", "tolerance_pct"):
        middle = middle or 1  # a percentage of 0 is refused
    numbers = {"value": middle, "tolerance": margin, "min": low if low is not None else middle - margin,
               "max": high if high is not None else middle + margin,
               "tolerance_pct": margin / abs(middle) * 100 if middle else 1}
    return {key: plain(round(numbers[key], 6)) for key in form}


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def plain(number: float) -> int | float:
    """5 rather than 5.0 in the file."""
    return int(number) if float(number).is_integer() else number
