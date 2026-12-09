"""Synchronous miniHIL requests over an open serial port."""

from time import monotonic

from serial import Serial

from .protocol import DELIMITER, ERROR, MAX_ENCODED, PING, REQUEST, RESPONSE, VERSION
from .protocol import FrameReceiver, Packet

_RESPONSE_TIMEOUT = 0.100
_RETRIES = 3


class DeviceError(RuntimeError):
    """The device returned an error or an invalid response."""


class Device:
    """Use a caller-owned serial port with one outstanding request at a time."""

    def __init__(self, port: Serial) -> None:
        self._port = port
        self._receiver = FrameReceiver()
        self._next_seq = 1
        self._write(DELIMITER)

    def ping(self, payload: bytes = b"") -> bytes:
        seq = self._next_seq
        request = Packet(REQUEST, PING, seq, payload).encode_frame()
        self._next_seq = (seq + 1) & 0xFFFF

        previous_timeout = self._port.timeout
        try:
            for attempt in range(_RETRIES + 1):
                if attempt:
                    self._write(DELIMITER)
                self._write(request)
                reply = self._wait_for_ping(seq)
                if reply is not None:
                    break
            else:
                raise TimeoutError(f"PING timed out after {_RETRIES + 1} attempts")
        finally:
            if self._port.timeout != previous_timeout:
                self._port.timeout = previous_timeout

        if reply.version != VERSION:
            raise DeviceError(f"Unsupported protocol version {reply.version}")
        if reply.kind == ERROR:
            if len(reply.payload) != 1:
                raise DeviceError("Malformed PING error response")
            raise DeviceError(f"PING failed with device error 0x{reply.payload[0]:02X}")
        if reply.payload != payload:
            raise DeviceError("PING response payload does not match the request")
        return reply.payload

    def _wait_for_ping(self, seq: int) -> Packet | None:
        deadline = monotonic() + _RESPONSE_TIMEOUT
        while (remaining := deadline - monotonic()) > 0:
            size = min(self._port.in_waiting, MAX_ENCODED + 1)
            if size == 0:
                # Wait for the first byte with the remaining response budget.
                self._port.timeout = remaining
                size = 1
            for reply in self._receiver.feed(self._port.read(size)):
                if reply.seq == seq and reply.msg_type == PING and reply.kind in (RESPONSE, ERROR):
                    return reply
        return None

    def _write(self, data: bytes) -> None:
        if self._port.write(data) != len(data):
            raise OSError("Incomplete serial write")
