"""Which pins a signal of a profile can use, while the profile may still have errors."""

from dataclasses import dataclass
from typing import Any

from minihil.config.hardware import Hardware, Pin
from minihil.config.plan import CAPABILITY

from .issue_text import onboard_text


@dataclass(frozen=True)
class PinChoice:
    name: str
    text: str  # function, header pin and what to know
    free: bool
    warning: bool = False


def function_text(pin: Pin, kind: str) -> str:
    """What the pin does for a signal of this type."""
    return {"gpio": "GPIO", "adc": f"ADC {pin.adc}", "dac": f"DAC{pin.dac}", "pwm": pin.pwm or "",
            "freq": pin.freq or ""}[CAPABILITY[kind]]


def pin_choices(name: str, kind: str, signals: dict[str, Any], hardware: Hardware) -> list[PinChoice]:
    """The free pins first, then those that other signals use. Pins that cannot do it are left out."""
    capability = CAPABILITY[kind]
    users: dict[str, str] = {}
    timers: dict[str, tuple[str, str]] = {}  # name and type of the first user
    for other, fields in signals.items():
        if other == name or not isinstance(fields, dict) or fields.get("type") not in CAPABILITY:
            continue
        pin = hardware.pins.get(str(fields.get("pin")))
        if pin is None:
            continue
        users.setdefault(fields["pin"], other)
        if timer := pin.timer(CAPABILITY[fields["type"]]):
            timers.setdefault(timer, (other, fields["type"]))
    choices = []
    for number, pin in hardware.pins.items():
        if capability not in pin.caps or pin.reserved == "always" or pin.level == "avoid":
            continue
        base = "    ".join(filter(None, (function_text(pin, kind), pin.header)))
        user, sharer = users.get(number), timers.get(pin.timer(capability) or "")
        if user:
            choices.append(PinChoice(number, f"{base}    {user} kullanıyor", False))
        elif sharer and not kind == sharer[1] == "pwm_out":
            choices.append(PinChoice(number, f"{base}    sayacını {sharer[0]} kullanıyor", False))
        else:
            notes = [f"{sharer[0]} ile aynı frekans"] if sharer else []
            if pin.reserved:
                notes.append(f"{pin.reserved.upper()} bağlantısının pini")
            elif pin.level == "warn":
                notes.append(onboard_text(pin.onboard).removeprefix("kartta "))
            choices.append(PinChoice(number, base + (f"    ⚠ {', '.join(notes)}" if notes else ""), True, bool(notes)))
    return sorted(choices, key=lambda choice: not choice.free)


def best_pin(choices: list[PinChoice], hardware: Hardware) -> str | None:
    """For a new signal: a pin without a warning that can do little else."""
    def rank(choice: PinChoice) -> tuple:
        pin = hardware.pins[choice.name]
        return pin.reserved is not None, choice.warning, len(pin.caps)  # the firmware may refuse a reserved pin

    free = [choice for choice in choices if choice.free]
    return min(free, key=rank).name if free else None
