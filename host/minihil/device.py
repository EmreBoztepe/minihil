"""Synchronous miniHIL requests over an open serial port."""

from collections.abc import Sequence
from struct import pack
from time import monotonic

from serial import Serial

from .protocol import DELIMITER, ERROR, ERROR_NAMES, GET_INFO, HEARTBEAT, MAX_ENCODED, PING, REQUEST
from .protocol import HEARTBEAT_MAX_TIMEOUT_MS, HEARTBEAT_MIN_TIMEOUT_MS, RESET_TO_SAFE, RESPONSE, VERSION
from .protocol import ADC_IN, CHANNEL_ENTRIES_MAX, CHANNEL_ENTRY_SIZE, CHANNEL_REASON_NAMES, CONFIG_BEGIN
from .protocol import CONFIG_CHANNEL, CONFIG_COMMIT, DAC_OUT, ENABLE_OUTPUTS, GET_CONFIG, INVALID_ARG, READ, SET
from .protocol import FREQ_IN, PWM_OUT, SET_PWM, pwm_wire_values
from .protocol import AdcReading, Channel, DeviceInfo, FrameReceiver, FreqReading, HeartbeatStatus, Packet, PwmReading

_RESPONSE_TIMEOUT = 0.100
# Read timeout set once on the port. The response deadline is tracked here instead, because
# changing a Windows serial port's timeout reconfigures it: about 18 ms on a USB CDC port.
_READ_SLICE = 0.010
_RETRIES = 3
_COMMAND_NAMES = {
    PING: "PING", GET_INFO: "GET_INFO", RESET_TO_SAFE: "RESET_TO_SAFE", HEARTBEAT: "HEARTBEAT",
    CONFIG_BEGIN: "CONFIG_BEGIN", CONFIG_CHANNEL: "CONFIG_CHANNEL", CONFIG_COMMIT: "CONFIG_COMMIT",
    GET_CONFIG: "GET_CONFIG", SET: "SET", READ: "READ", ENABLE_OUTPUTS: "ENABLE_OUTPUTS",
    SET_PWM: "SET_PWM",
}


class DeviceError(RuntimeError):
    """The device returned an error or an invalid response.

    code is the device error code (None for an invalid response). Channel commands
    also report the channel index and a reason code (PROTOCOL.md section 8.5).
    """

    def __init__(self, message: str, code: int | None = None, index: int | None = None,
                 reason: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.index = index
        self.reason = reason


class Device:
    """Use a caller-owned serial port with one outstanding request at a time.

    The device takes over the port's read timeout: the caller must not change it.
    """

    def __init__(self, port: Serial) -> None:
        self._port = port
        port.timeout = _READ_SLICE
        self._receiver = FrameReceiver()
        self._next_seq = 1
        # Requests resent after a response timeout: each one means a lost request or response frame.
        self.retries = 0
        self._write(DELIMITER)

    def ping(self, payload: bytes = b"") -> bytes:
        reply = self._request(PING, payload)
        if reply != payload:
            raise DeviceError("PING response payload does not match the request")
        return reply

    def get_info(self) -> DeviceInfo:
        """Read the device identity and reject a firmware speaking another protocol version."""
        try:
            info = DeviceInfo.parse(self._request(GET_INFO))
        except ValueError as error:
            raise DeviceError(f"Malformed GET_INFO response: {error}") from None
        if info.protocol_version != VERSION:
            raise DeviceError(
                f"Device speaks protocol v{info.protocol_version}, this host supports v{VERSION}"
            )
        return info

    def heartbeat(self, timeout_ms: int = 1000) -> HeartbeatStatus:
        """Feed the device watchdog and read its status.

        The device makes its outputs safe if no HEARTBEAT follows within timeout_ms.
        timeout_ms 0 switches the watchdog off. Send at least every timeout_ms / 4.
        """
        if timeout_ms != 0 and not HEARTBEAT_MIN_TIMEOUT_MS <= timeout_ms <= HEARTBEAT_MAX_TIMEOUT_MS:
            raise ValueError(
                f"timeout_ms must be 0 or {HEARTBEAT_MIN_TIMEOUT_MS}..{HEARTBEAT_MAX_TIMEOUT_MS}, got {timeout_ms}"
            )
        try:
            return HeartbeatStatus.parse(self._request(HEARTBEAT, pack("<H", timeout_ms)))
        except ValueError as error:
            raise DeviceError(f"Malformed HEARTBEAT response: {error}") from None

    def reset_to_safe(self) -> None:
        """Make every device output passive now. The watchdog keeps its state."""
        # The v1 response is empty. Fields a newer firmware appends are ignored.
        self._request(RESET_TO_SAFE)

    # ---- Channels (PROTOCOL.md sections 8.5-8.13) ----

    def configure(self, channels: Sequence[Channel]) -> None:
        """Replace the device's channels with these, numbered 0..len-1, all at once.

        The device validates every entry and applies all or nothing. Afterwards its
        outputs are passive (safe state CONFIGURED) until enable_outputs().
        """
        if sorted(channel.index for channel in channels) != list(range(len(channels))):
            raise ValueError("Channel indexes must be 0..n-1, each once")
        self._request(CONFIG_BEGIN)
        entries = [channel.encode() for channel in channels]
        for start in range(0, len(entries), CHANNEL_ENTRIES_MAX):
            self._request(CONFIG_CHANNEL, b"".join(entries[start : start + CHANNEL_ENTRIES_MAX]))
        self._request(CONFIG_COMMIT, bytes([len(channels)]))

    def get_config(self) -> list[Channel]:
        """Read the applied channels."""
        channels: list[Channel] = []
        while True:
            payload = self._request(GET_CONFIG, bytes([len(channels)]))
            entries = payload[1:]
            if not payload or len(entries) % CHANNEL_ENTRY_SIZE:
                raise DeviceError("Malformed GET_CONFIG response")
            channels.extend(
                Channel.decode(entries[offset : offset + CHANNEL_ENTRY_SIZE])
                for offset in range(0, len(entries), CHANNEL_ENTRY_SIZE)
            )
            if len(channels) >= payload[0] or not entries:
                return channels[: payload[0]]

    def set(self, index: int, value: int) -> None:
        """Drive an output channel: gpio_out 0/1, dac_out 0..4095 counts, pwm_out duty 0..10000 (0.01 %)."""
        self._request(SET, pack("<BH", index, value))

    def set_pwm(self, index: int, frequency_hz: float, duty_percent: float) -> None:
        """Change frequency and duty of a pwm_out channel together, at its next period.

        The device refuses another frequency if a second channel shares the timer.
        """
        self._request(SET_PWM, pack("<BIH", index, *pwm_wire_values(frequency_hz, duty_percent)))

    def read(self, channel: Channel) -> int | AdcReading | PwmReading | FreqReading:
        """Read a channel: a GPIO's pin level, the counts a DAC drives, or an ADC, PWM or frequency reading."""
        payload = self._request(READ, bytes([channel.index]))
        try:
            if channel.type == ADC_IN:
                return AdcReading.parse(payload)
            if channel.type == PWM_OUT:
                return PwmReading.parse(payload)
            if channel.type == FREQ_IN:
                return FreqReading.parse(payload)
            size = 2 if channel.type == DAC_OUT else 1
            if len(payload) < size:
                raise ValueError(f"expected at least {size} bytes, got {len(payload)}")
            return int.from_bytes(payload[:size], "little")
        except ValueError as error:
            raise DeviceError(f"Malformed READ response: {error}") from None

    def enable_outputs(self) -> None:
        """Leave the safe state: outputs start at their configured initial values."""
        self._request(ENABLE_OUTPUTS)

    def _request(self, msg_type: int, payload: bytes = b"") -> bytes:
        """Send one request with retries and return the response payload."""
        name = _COMMAND_NAMES.get(msg_type, f"0x{msg_type:02X}")
        seq = self._next_seq
        request = Packet(REQUEST, msg_type, seq, payload).encode_frame()
        self._next_seq = (seq + 1) & 0xFFFF

        for attempt in range(_RETRIES + 1):
            if attempt:
                self.retries += 1
                self._write(DELIMITER)
            self._write(request)
            reply = self._wait_for(seq, msg_type)
            if reply is not None:
                break
        else:
            raise TimeoutError(f"{name} timed out after {_RETRIES + 1} attempts")

        if reply.version != VERSION:
            raise DeviceError(f"Unsupported protocol version {reply.version}")
        if reply.kind == ERROR:
            raise _device_error(name, reply.payload)
        return reply.payload

    def _wait_for(self, seq: int, msg_type: int) -> Packet | None:
        deadline = monotonic() + _RESPONSE_TIMEOUT
        while monotonic() < deadline:
            # With nothing pending, read(1) returns on the next byte or after _READ_SLICE.
            size = min(self._port.in_waiting, MAX_ENCODED + 1) or 1
            for reply in self._receiver.feed(self._port.read(size)):
                if reply.seq == seq and reply.msg_type == msg_type and reply.kind in (RESPONSE, ERROR):
                    return reply
        return None

    def _write(self, data: bytes) -> None:
        if self._port.write(data) != len(data):
            raise OSError("Incomplete serial write")


def _device_error(name: str, payload: bytes) -> DeviceError:
    """The first byte is the error code; channel commands append [index, reason], other bytes are ignored."""
    if not payload:
        return DeviceError(f"Malformed {name} error response")
    code = payload[0]
    message = f"{name} failed with device error 0x{code:02X} ({ERROR_NAMES.get(code, 'unknown')})"
    if code == INVALID_ARG and len(payload) >= 3:
        index, reason = payload[1], payload[2]
        message += f": channel {index} {CHANNEL_REASON_NAMES.get(reason, f'reason 0x{reason:02X}')}"
        return DeviceError(message, code, index, reason)
    return DeviceError(message, code)
