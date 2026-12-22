"""Packet and stream framing for the miniHIL v1 wire protocol."""

from binascii import crc_hqx
from dataclasses import dataclass
from struct import Struct, pack, unpack

VERSION = 1
REQUEST = 0x01
RESPONSE = 0x02
ERROR = 0x03
PING = 0x01
GET_INFO = 0x02
RESET_TO_SAFE = 0x03
HEARTBEAT = 0x04
CONFIG_BEGIN = 0x10
CONFIG_CHANNEL = 0x11
CONFIG_COMMIT = 0x12
GET_CONFIG = 0x13
SET = 0x14
READ = 0x15
ENABLE_OUTPUTS = 0x16
SET_PWM = 0x17

# HEARTBEAT timeout_ms: 0 switches the watchdog off, otherwise this range.
HEARTBEAT_MIN_TIMEOUT_MS = 100
HEARTBEAT_MAX_TIMEOUT_MS = 10000
DELIMITER = b"\x00"
MAX_PAYLOAD = 255
MAX_ENCODED = 265

# Error codes, docs/PROTOCOL.md section 7.
ERROR_NAMES = {
    0x01: "BAD_VERSION",
    0x02: "BAD_KIND",
    0x03: "UNKNOWN_CMD",
    0x04: "BAD_LEN",
    0x05: "INVALID_ARG",
    0x06: "BUSY",
    0x07: "INTERNAL",
    0x08: "SAFE_STATE",
}
INVALID_ARG = 0x05

# safe_state values, docs/PROTOCOL.md section 9.
SAFE_STATE_NAMES = {
    0x00: "NONE",
    0x01: "POWER_ON",
    0x02: "HEARTBEAT_TIMEOUT",
    0x03: "HOST_REQUEST",
    0x04: "LINK_DISCONNECT",
    0x05: "CONFIGURED",
}

# board_id values, docs/PROTOCOL.md section 10.
BOARD_NAMES = {0x0001: "stm32f407_disco"}

# Channel model, docs/PROTOCOL.md section 8.5.
GPIO_OUT = 0x01
GPIO_IN = 0x02
DAC_OUT = 0x03
ADC_IN = 0x04
PWM_OUT = 0x05
FREQ_IN = 0x06
CHANNEL_TYPE_NAMES = {GPIO_OUT: "gpio_out", GPIO_IN: "gpio_in", DAC_OUT: "dac_out", ADC_IN: "adc_in",
                      PWM_OUT: "pwm_out", FREQ_IN: "freq_in"}
PULL_NAMES = ("none", "up", "down")
ANALOG_MAX = 4095
# pwm_out: frequency in mHz and duty in 0.01 % steps on the wire.
PWM_MIN_HZ = 1.0
PWM_MAX_HZ = 100_000.0
DUTY_MAX = 10000
FREQ_MAX_PERIODS = 64
FREQ_MIN_TIMEOUT_MS = 10
FREQ_MAX_TIMEOUT_MS = 10000
CHANNEL_ENTRY_SIZE = 12
CHANNEL_PARAMS_SIZE = 8
# Most channel entries in one CONFIG_CHANNEL request or GET_CONFIG response.
CHANNEL_ENTRIES_MAX = 20

# INVALID_ARG detail reasons of channel commands.
CHANNEL_REASON_NAMES = {
    0x01: "BAD_INDEX",
    0x02: "BAD_TYPE",
    0x03: "BAD_PIN",
    0x04: "PIN_RESERVED",
    0x05: "PIN_NOT_CAPABLE",
    0x06: "PIN_IN_USE",
    0x07: "BAD_PARAM",
    0x08: "MISSING_CHANNEL",
    0x09: "WRONG_TYPE",
    0x0A: "BAD_VALUE",
    0x0B: "TIMER_CONFLICT",
}

_HEADER = Struct("<BBBHB")
_CRC = Struct("<H")
_MIN_PACKET = _HEADER.size + _CRC.size


def cobs_encode(data: bytes) -> bytes:
    encoded = bytearray(1)
    code_index = 0
    code = 1
    for index, byte in enumerate(data):
        if byte != 0:
            encoded.append(byte)
            code += 1
            if code < 0xFF:
                continue

        encoded[code_index] = code
        if code == 0xFF and index == len(data) - 1:
            return bytes(encoded)
        code_index = len(encoded)
        encoded.append(0)
        code = 1

    encoded[code_index] = code
    return bytes(encoded)


def cobs_decode(encoded: bytes) -> bytes:
    if not encoded or 0 in encoded:
        raise ValueError("Invalid COBS data")

    data = bytearray()
    index = 0
    while index < len(encoded):
        code = encoded[index]
        end = index + code
        if end > len(encoded):
            raise ValueError("Truncated COBS block")
        data.extend(encoded[index + 1 : end])
        if code != 0xFF and end < len(encoded):
            data.append(0)
        index = end
    return bytes(data)


@dataclass(frozen=True)
class Packet:
    kind: int
    msg_type: int
    seq: int
    payload: bytes = b""
    version: int = VERSION

    def encode_frame(self) -> bytes:
        if len(self.payload) > MAX_PAYLOAD:
            raise ValueError(f"Payload exceeds {MAX_PAYLOAD} bytes")
        header = _HEADER.pack(self.version, self.kind, self.msg_type, self.seq, len(self.payload))
        body = header + self.payload
        return cobs_encode(body + _CRC.pack(crc_hqx(body, 0xFFFF))) + DELIMITER

    @classmethod
    def decode_frame(cls, encoded: bytes) -> "Packet":
        """Decode a frame without its final delimiter."""
        packet = cobs_decode(encoded)
        if not _MIN_PACKET <= len(packet) <= _MIN_PACKET + MAX_PAYLOAD:
            raise ValueError("Invalid packet size")
        body = packet[:-_CRC.size]
        (received_crc,) = _CRC.unpack(packet[-_CRC.size:])
        if crc_hqx(body, 0xFFFF) != received_crc:
            raise ValueError("Invalid packet CRC")
        version, kind, msg_type, seq, length = _HEADER.unpack_from(body)
        payload = body[_HEADER.size:]
        if length != len(payload):
            raise ValueError("Invalid payload length")
        return cls(kind, msg_type, seq, payload, version)


_INFO = Struct("<BBBBHB")
_UID_SIZE = 12
_INFO_SIZE = _INFO.size + _UID_SIZE + 1


_PORTS = "ABCDEFGH"


def parse_pin(name: str) -> int:
    """Pin code of an MCU pin name such as "PA4": port * 16 + pin number."""
    text = name.strip().upper()
    if len(text) >= 3 and text[0] == "P" and text[1] in _PORTS and text[2:].isdigit():
        number = int(text[2:])
        if number < 16:
            return _PORTS.index(text[1]) * 16 + number
    raise ValueError(f"Invalid pin name {name!r}: expected P<port A-H><0-15>, for example PA4")


def pin_name(code: int) -> str:
    port, number = divmod(code, 16)
    return f"P{_PORTS[port]}{number}" if port < len(_PORTS) else f"0x{code:02X}"


def pwm_wire_values(frequency_hz: float, duty_percent: float) -> tuple[int, int]:
    """Wire form of a PWM setting: frequency in mHz, duty in 0.01 % steps."""
    if not PWM_MIN_HZ <= frequency_hz <= PWM_MAX_HZ:
        raise ValueError(f"frequency must be {PWM_MIN_HZ:g}..{PWM_MAX_HZ:g} Hz, got {frequency_hz:g}")
    if not 0 <= duty_percent <= 100:
        raise ValueError(f"duty must be 0..100 %, got {duty_percent:g}")
    return round(frequency_hz * 1000), round(duty_percent * 100)


@dataclass(frozen=True)
class Channel:
    """One channel entry, docs/PROTOCOL.md section 8.5. Values are raw counts."""

    index: int
    type: int
    pin: int
    params: bytes = bytes(CHANNEL_PARAMS_SIZE)

    @classmethod
    def gpio_out(cls, index: int, pin: int, initial: int = 0, open_drain: bool = False) -> "Channel":
        return cls(index, GPIO_OUT, pin, bytes([int(open_drain), initial]).ljust(CHANNEL_PARAMS_SIZE, b"\0"))

    @classmethod
    def gpio_in(cls, index: int, pin: int, pull: int = 0) -> "Channel":
        return cls(index, GPIO_IN, pin, bytes([pull]).ljust(CHANNEL_PARAMS_SIZE, b"\0"))

    @classmethod
    def dac_out(cls, index: int, pin: int, initial: int = 0) -> "Channel":
        return cls(index, DAC_OUT, pin, pack("<H", initial).ljust(CHANNEL_PARAMS_SIZE, b"\0"))

    @classmethod
    def adc_in(cls, index: int, pin: int, samples: int = 16) -> "Channel":
        return cls(index, ADC_IN, pin, bytes([samples]).ljust(CHANNEL_PARAMS_SIZE, b"\0"))

    @classmethod
    def pwm_out(cls, index: int, pin: int, frequency_hz: float, duty_percent: float = 0.0,
                open_drain: bool = False) -> "Channel":
        return cls(index, PWM_OUT, pin, pack("<IHBx", *pwm_wire_values(frequency_hz, duty_percent), int(open_drain)))

    @classmethod
    def freq_in(cls, index: int, pin: int, pull: int = 0, periods: int = 16, timeout_ms: int = 1000) -> "Channel":
        """periods: averaged at most. timeout_ms: without a rising edge for this long there is no signal."""
        return cls(index, FREQ_IN, pin, pack("<BBH4x", pull, periods, timeout_ms))

    @property
    def type_name(self) -> str:
        return CHANNEL_TYPE_NAMES.get(self.type, f"0x{self.type:02X}")

    @property
    def is_output(self) -> bool:
        return self.type in (GPIO_OUT, DAC_OUT, PWM_OUT)

    def describe(self) -> str:
        p = self.params
        if self.type == GPIO_OUT:
            detail = f"{'open-drain' if p[0] else 'push-pull'}, initial {p[1]}"
        elif self.type == GPIO_IN:
            detail = f"pull {PULL_NAMES[p[0]] if p[0] < len(PULL_NAMES) else p[0]}"
        elif self.type == DAC_OUT:
            detail = f"initial {p[0] | p[1] << 8}"
        elif self.type == ADC_IN:
            detail = f"{p[0]} samples"
        elif self.type == PWM_OUT:
            mhz, duty, drive = unpack("<IHB", p[:7])
            detail = f"{'open-drain' if drive else 'push-pull'}, initial {mhz / 1000:.10g} Hz, {duty / 100:g} %"
        elif self.type == FREQ_IN:
            pull, periods, timeout_ms = unpack("<BBH", p[:4])
            pull_name = PULL_NAMES[pull] if pull < len(PULL_NAMES) else pull
            detail = f"pull {pull_name}, {periods} periods, timeout {timeout_ms} ms"
        else:
            detail = f"params {p.hex()}"
        return f"{self.index:3}  {self.type_name:<9} {pin_name(self.pin):<5} {detail}"

    def encode(self) -> bytes:
        if len(self.params) != CHANNEL_PARAMS_SIZE:
            raise ValueError(f"Channel params must be {CHANNEL_PARAMS_SIZE} bytes")
        return bytes([self.index, self.type, self.pin, 0]) + self.params

    @classmethod
    def decode(cls, entry: bytes) -> "Channel":
        if len(entry) != CHANNEL_ENTRY_SIZE:
            raise ValueError(f"Channel entry has {len(entry)} bytes, expected {CHANNEL_ENTRY_SIZE}")
        return cls(entry[0], entry[1], entry[2], bytes(entry[4:]))


_ADC = Struct("<HHH")


@dataclass(frozen=True)
class AdcReading:
    """READ response of an adc_in channel: mean in 1/16 LSB, extremes in counts."""

    mean_x16: int
    min: int
    max: int

    @property
    def mean(self) -> float:
        return self.mean_x16 / 16

    @classmethod
    def parse(cls, payload: bytes) -> "AdcReading":
        if len(payload) < _ADC.size:
            raise ValueError(f"ADC READ response has {len(payload)} bytes, expected at least {_ADC.size}")
        return cls(*_ADC.unpack_from(payload))


_PWM = Struct("<III")
_FREQ = Struct("<IBIIIB")


@dataclass(frozen=True)
class PwmReading:
    """READ response of a pwm_out channel: the timer settings really in use."""

    clock_hz: int
    period_ticks: int
    high_ticks: int

    @property
    def running(self) -> bool:
        return self.period_ticks != 0

    @property
    def frequency_hz(self) -> float | None:
        """None while the output is stopped (safe state)."""
        return self.clock_hz / self.period_ticks if self.running else None

    @property
    def duty_percent(self) -> float | None:
        return 100 * self.high_ticks / self.period_ticks if self.running else None

    @classmethod
    def parse(cls, payload: bytes) -> "PwmReading":
        if len(payload) < _PWM.size:
            raise ValueError(f"PWM READ response has {len(payload)} bytes, expected at least {_PWM.size}")
        return cls(*_PWM.unpack_from(payload))


@dataclass(frozen=True)
class FreqReading:
    """READ response of a freq_in channel. periods 0: no signal, level tells where the pin rests."""

    clock_hz: int
    periods: int
    ticks: int
    high_ticks: int
    pulses: int  # rising edges since the configuration, wraps at 2^32
    level: int

    @property
    def has_signal(self) -> bool:
        return self.periods != 0

    @property
    def frequency_hz(self) -> float | None:
        return self.clock_hz * self.periods / self.ticks if self.has_signal else None

    @property
    def duty_percent(self) -> float | None:
        return 100 * self.high_ticks / self.ticks if self.has_signal else None

    @classmethod
    def parse(cls, payload: bytes) -> "FreqReading":
        if len(payload) < _FREQ.size:
            raise ValueError(f"Frequency READ response has {len(payload)} bytes, expected at least {_FREQ.size}")
        reading = cls(*_FREQ.unpack_from(payload))
        if reading.periods and not reading.ticks:
            raise ValueError("Frequency READ response has periods without a length")
        return reading


@dataclass(frozen=True)
class DeviceInfo:
    """GET_INFO response, docs/PROTOCOL.md section 8.2."""

    protocol_version: int
    firmware_version: tuple[int, int, int]
    board_id: int
    max_payload: int
    uid: bytes
    channel_types: tuple[int, ...]
    # Added in M2: None from M1 firmware.
    max_channels: int | None = None

    @property
    def board_name(self) -> str | None:
        return BOARD_NAMES.get(self.board_id)

    @classmethod
    def parse(cls, payload: bytes) -> "DeviceInfo":
        if len(payload) < _INFO_SIZE:
            raise ValueError(f"GET_INFO response has {len(payload)} bytes, expected at least {_INFO_SIZE}")
        protocol, major, minor, patch, board_id, max_payload = _INFO.unpack_from(payload)
        uid = payload[_INFO.size : _INFO.size + _UID_SIZE]
        count = payload[_INFO_SIZE - 1]
        if len(payload) < _INFO_SIZE + count:
            raise ValueError(f"GET_INFO lists {count} channel types but carries {len(payload) - _INFO_SIZE}")
        channel_types = tuple(payload[_INFO_SIZE : _INFO_SIZE + count])
        rest = payload[_INFO_SIZE + count :]
        max_channels = rest[0] if rest else None
        # Fields a newer firmware appends after these are ignored (PROTOCOL.md section 11).
        return cls(protocol, (major, minor, patch), board_id, max_payload, bytes(uid), channel_types, max_channels)


_HEARTBEAT = Struct("<IBHH")


@dataclass(frozen=True)
class HeartbeatStatus:
    """HEARTBEAT response, docs/PROTOCOL.md section 8.4."""

    uptime_ms: int
    safe_state: int
    rx_crc_errors: int
    rx_frame_errors: int

    @property
    def is_safe(self) -> bool:
        return self.safe_state != 0

    @property
    def safe_state_name(self) -> str:
        return SAFE_STATE_NAMES.get(self.safe_state, f"0x{self.safe_state:02X}")

    @classmethod
    def parse(cls, payload: bytes) -> "HeartbeatStatus":
        if len(payload) < _HEARTBEAT.size:
            raise ValueError(f"HEARTBEAT response has {len(payload)} bytes, expected at least {_HEARTBEAT.size}")
        # Fields a newer firmware appends are ignored (PROTOCOL.md section 11).
        return cls(*_HEARTBEAT.unpack_from(payload))


class FrameReceiver:
    """Collect partial frames, discarding invalid data through the next delimiter."""

    def __init__(self) -> None:
        self._encoded = bytearray()
        self._overflow = False

    def feed(self, chunk: bytes) -> list[Packet]:
        packets = []
        for byte in chunk:
            if byte != 0:
                if len(self._encoded) < MAX_ENCODED:
                    self._encoded.append(byte)
                else:
                    self._overflow = True
                continue

            if self._encoded and not self._overflow:
                try:
                    packets.append(Packet.decode_frame(bytes(self._encoded)))
                except ValueError:
                    pass
            self._encoded.clear()
            self._overflow = False
        return packets
