"""Schema of hardware/*.yaml: what the pins of a HIL board can do."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .loader import Integer, Model, Number

PinName = Annotated[str, Field(pattern=r"^P[A-H]([0-9]|1[0-5])$")]
Capability = Literal["gpio", "adc", "dac", "pwm", "freq"]


class Board(Model):
    id: str
    board_id: Integer
    name: str
    mcu: str
    package: str


class Supply(Model):
    vdd_v: Annotated[Number, Field(gt=0)]


class Adc(Model):
    bits: Integer
    max_count: Annotated[Integer, Field(gt=0)]
    sample_cycles: Integer


class Dac(Model):
    bits: Integer
    max_count: Annotated[Integer, Field(gt=0)]
    buffered_range_v: tuple[Number, Number]


class Analog(Model):
    vref_v: Annotated[Number, Field(gt=0)]
    adc: Adc
    dac: Dac


class Timers(Model):
    clock_hz: dict[str, Integer]
    pwm_range_hz: tuple[Number, Number]


class UartLink(Model):
    usart: str
    tx: PinName
    rx: PinName
    baud: Integer


class UsbLink(Model):
    connector: str
    pins: list[PinName]


class HostLink(Model):
    uart: UartLink | None = None
    usb: UsbLink | None = None


class Pin(Model):
    caps: list[Capability]
    adc: str | None = None
    dac: Integer | None = None
    pwm: Annotated[str, Field(pattern=r"^TIM\d+_CH\d$")] | None = None
    freq: str | None = None
    header: str | None
    reserved: Literal["always", "uart", "usb"] | None = None
    onboard: str | None = None
    level: Literal["info", "warn", "avoid"] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for capability in ("adc", "dac", "pwm", "freq"):
            if (capability in self.caps) != (getattr(self, capability) is not None):
                raise ValueError(f"caps and the {capability} key do not agree")
        if self.level and not self.onboard:
            raise ValueError("level needs an onboard description")
        return self

    def timer(self, capability: str) -> str | None:
        """Timer the pin uses as "pwm" or "freq", None for any other capability."""
        if capability == "pwm" and self.pwm:
            return self.pwm.partition("_")[0]
        return self.freq if capability == "freq" else None


class Hardware(Model):
    format: Literal[0]
    board: Board
    supply: Supply
    analog: Analog
    timers: Timers
    host_link: HostLink
    headers: dict[str, str | list[str]]
    pins: dict[PinName, Pin]

    @model_validator(mode="after")
    def _known_timers(self) -> Self:
        for name, pin in self.pins.items():
            for capability in ("pwm", "freq"):
                timer = pin.timer(capability)
                if timer and timer not in self.timers.clock_hz:
                    raise ValueError(f"pin {name} uses {timer}, which timers.clock_hz does not list")
        return self
