"""Simulated board for minihil-gui --demo: a Discovery with the loopback wires of docs/LOOPBACK.md.

It answers the protocol like the firmware as far as the application needs it. It is no reference for
the firmware: it checks no pins and no timers.
"""

from collections import deque
from random import gauss
from struct import pack, unpack
from time import monotonic, sleep
from types import SimpleNamespace

from minihil.cli import DEFAULT_BAUDRATE
from minihil.protocol import ADC_IN, ANALOG_MAX, CHANNEL_ENTRIES_MAX, CHANNEL_ENTRY_SIZE, CHANNEL_TYPE_NAMES
from minihil.protocol import CONFIG_BEGIN, CONFIG_CHANNEL, CONFIG_COMMIT, DAC_OUT, ENABLE_OUTPUTS, ERROR, FREQ_IN
from minihil.protocol import GET_CONFIG, GET_INFO, GPIO_OUT, HEARTBEAT, PING, PWM_OUT, READ, RESET_TO_SAFE
from minihil.protocol import RESPONSE, SET, SET_PWM, VERSION, Channel, FrameReceiver, Packet, parse_pin

PORT_NAME = "DEMO"
_WIRES = {parse_pin(to): parse_pin(source)
          for source, to in (("PA4", "PA1"), ("PA5", "PC1"), ("PE7", "PE8"), ("PE9", "PB11"))}
_CLOCK_HZ = 84_000_000
_DAC_FLOOR, _DAC_CEILING = 76, 4025  # the DAC's buffer saturates near both supplies, also in the safe state
_POWER_ON, _HEARTBEAT_TIMEOUT, _HOST_REQUEST, _CONFIGURED = 1, 2, 3, 5
_UNKNOWN_CMD, _INVALID_ARG, _SAFE_STATE = b"\x03", b"\x05", b"\x08"


class DemoBoard:
    """Stands in for an open serial port. The board keeps its state when the port is closed."""

    def __init__(self) -> None:
        self.timeout: float | None = None
        self._baud = DEFAULT_BAUDRATE
        self._start = self._fed = monotonic()
        self._watchdog_s = 0.0
        self._safe = _POWER_ON
        self._channels: list[Channel] = []
        self._staged: dict[int, Channel] = {}
        self._levels: dict[int, int] = {}  # GPIO level or DAC counts by pin
        self._pwm: dict[int, tuple[int, int]] = {}  # mHz and duty in 0.01 % by pin
        self._receiver = FrameReceiver()
        self._answers: deque[int] = deque()

    # ---- Serial port ----

    def open(self, name: str, baud: int, **options) -> "DemoBoard":
        self._baud = baud
        self._receiver = FrameReceiver()
        self._answers.clear()
        return self

    def close(self) -> None:
        pass

    @property
    def in_waiting(self) -> int:
        return len(self._answers)

    def read(self, size: int) -> bytes:
        if not self._answers:
            sleep(self.timeout or 0)
        return bytes(self._answers.popleft() for _ in range(min(size, len(self._answers))))

    def write(self, data: bytes) -> int:
        if self._baud == DEFAULT_BAUDRATE:  # another rate reaches the board as noise
            self._check_watchdog()
            for request in self._receiver.feed(data):
                kind, payload = self._answer(request.msg_type, request.payload)
                self._answers.extend(Packet(kind, request.msg_type, request.seq, payload).encode_frame())
        return len(data)

    # ---- Board ----

    def _check_watchdog(self) -> None:
        if self._watchdog_s and monotonic() - self._fed > self._watchdog_s:
            self._watchdog_s = 0.0
            self._make_safe(_HEARTBEAT_TIMEOUT)

    def _make_safe(self, reason: int) -> None:
        self._safe = reason
        self._levels.clear()
        self._pwm.clear()

    def _answer(self, msg_type: int, payload: bytes) -> tuple[int, bytes]:
        if msg_type == PING:
            return RESPONSE, payload
        if msg_type == GET_INFO:
            types = bytes(CHANNEL_TYPE_NAMES)
            return RESPONSE, (pack("<BBBBHB", VERSION, 0, 1, 0, 1, 255) + bytes(12) + bytes([len(types)]) + types
                              + b"\x20")
        if msg_type == HEARTBEAT:
            self._watchdog_s, self._fed = unpack("<H", payload)[0] / 1000, monotonic()
            uptime = int((monotonic() - self._start) * 1000)
            return RESPONSE, pack("<IBHH", uptime, self._safe, 0, 0)
        if msg_type == RESET_TO_SAFE:
            self._make_safe(_HOST_REQUEST)
        elif msg_type == CONFIG_BEGIN:
            self._staged.clear()
        elif msg_type == CONFIG_CHANNEL:
            for start in range(0, len(payload), CHANNEL_ENTRY_SIZE):
                channel = Channel.decode(payload[start : start + CHANNEL_ENTRY_SIZE])
                self._staged[channel.index] = channel
        elif msg_type == CONFIG_COMMIT:
            self._channels = [self._staged[index] for index in range(payload[0])]
            self._make_safe(_CONFIGURED)
        elif msg_type == GET_CONFIG:
            entries = self._channels[payload[0] : payload[0] + CHANNEL_ENTRIES_MAX]
            return RESPONSE, bytes([len(self._channels)]) + b"".join(channel.encode() for channel in entries)
        elif msg_type == ENABLE_OUTPUTS:
            self._enable()
        elif msg_type in (SET, SET_PWM, READ):
            if payload[0] >= len(self._channels):
                return ERROR, _INVALID_ARG + bytes([payload[0], 1])  # BAD_INDEX
            channel = self._channels[payload[0]]
            if msg_type == READ:
                return RESPONSE, self._read(channel)
            if self._safe:
                return ERROR, _SAFE_STATE
            if msg_type == SET_PWM:
                self._pwm[channel.pin] = unpack("<IH", payload[1:])
            elif channel.type == PWM_OUT:
                self._pwm[channel.pin] = self._pwm[channel.pin][0], unpack("<H", payload[1:])[0]
            else:
                self._levels[channel.pin] = unpack("<H", payload[1:])[0]
        else:
            return ERROR, _UNKNOWN_CMD
        return RESPONSE, b""

    def _enable(self) -> None:
        self._safe = 0
        for channel in self._channels:
            if channel.type == GPIO_OUT:
                self._levels[channel.pin] = channel.params[1]
            elif channel.type == DAC_OUT:
                self._levels[channel.pin] = unpack("<H", channel.params[:2])[0]
            elif channel.type == PWM_OUT:
                self._pwm[channel.pin] = unpack("<IH", channel.params[:6])

    def _read(self, channel: Channel) -> bytes:
        source = _WIRES.get(channel.pin)
        if channel.type == ADC_IN:
            driven = any(c.pin == source and c.type == DAC_OUT for c in self._channels)
            level = min(max(self._levels.get(source, 0), _DAC_FLOOR), _DAC_CEILING) if driven else 2
            mean = min(max(level + gauss(0, 0.8), 0), ANALOG_MAX)
            return pack("<HHH", round(mean * 16), max(int(mean) - 3, 0), min(int(mean) + 4, ANALOG_MAX))
        if channel.type in (FREQ_IN, PWM_OUT):
            millihertz, duty = self._pwm.get(source if channel.type == FREQ_IN else channel.pin, (0, 0))
            ticks = round(_CLOCK_HZ * 1000 / millihertz) if millihertz else 0
            high = ticks * duty // 10000
            if channel.type == PWM_OUT:
                return pack("<III", _CLOCK_HZ, ticks, high)
            if not 0 < duty < 10000:  # a constant level has no edges
                return pack("<IBIIIB", _CLOCK_HZ, 0, 0, 0, 0, int(duty == 10000))
            return pack("<IBIIIB", _CLOCK_HZ, 1, ticks, high, 0, 1)
        pin = channel.pin if channel.is_output else source
        level = self._levels.get(pin, 0)
        return pack("<H", level) if channel.type == DAC_OUT else bytes([level])


def find_ports() -> list[SimpleNamespace]:
    """The demo board's port only: a demo never touches a real port."""
    return [SimpleNamespace(device=PORT_NAME, vid=0)]
