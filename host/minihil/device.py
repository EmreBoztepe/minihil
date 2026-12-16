"""Synchronous miniHIL requests over an open serial port."""

from struct import pack
from time import monotonic

from serial import Serial

from .protocol import DELIMITER, ERROR, ERROR_NAMES, GET_INFO, HEARTBEAT, MAX_ENCODED, PING, REQUEST
from .protocol import HEARTBEAT_MAX_TIMEOUT_MS, HEARTBEAT_MIN_TIMEOUT_MS, RESET_TO_SAFE, RESPONSE, VERSION
from .protocol import DeviceInfo, FrameReceiver, HeartbeatStatus, Packet

_RESPONSE_TIMEOUT = 0.100
# Read timeout set once on the port. The response deadline is tracked here instead, because
# changing a Windows serial port's timeout reconfigures it: about 18 ms on a USB CDC port.
_READ_SLICE = 0.010
_RETRIES = 3
_COMMAND_NAMES = {PING: "PING", GET_INFO: "GET_INFO", RESET_TO_SAFE: "RESET_TO_SAFE", HEARTBEAT: "HEARTBEAT"}


class DeviceError(RuntimeError):
    """The device returned an error or an invalid response."""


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
            if len(reply.payload) != 1:
                raise DeviceError(f"Malformed {name} error response")
            code = reply.payload[0]
            raise DeviceError(f"{name} failed with device error 0x{code:02X} ({ERROR_NAMES.get(code, 'unknown')})")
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
