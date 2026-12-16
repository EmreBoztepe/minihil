"""Packet and stream framing for the miniHIL v1 wire protocol."""

from binascii import crc_hqx
from dataclasses import dataclass
from struct import Struct

VERSION = 1
REQUEST = 0x01
RESPONSE = 0x02
ERROR = 0x03
PING = 0x01
GET_INFO = 0x02
RESET_TO_SAFE = 0x03
HEARTBEAT = 0x04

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
}

# safe_state values, docs/PROTOCOL.md section 9.
SAFE_STATE_NAMES = {
    0x00: "NONE",
    0x01: "POWER_ON",
    0x02: "HEARTBEAT_TIMEOUT",
    0x03: "HOST_REQUEST",
    0x04: "LINK_DISCONNECT",
}

# board_id values, docs/PROTOCOL.md section 10.
BOARD_NAMES = {0x0001: "stm32f407_disco"}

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


@dataclass(frozen=True)
class DeviceInfo:
    """GET_INFO response, docs/PROTOCOL.md section 8.2."""

    protocol_version: int
    firmware_version: tuple[int, int, int]
    board_id: int
    max_payload: int
    uid: bytes
    channel_types: tuple[int, ...]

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
        # Fields a newer firmware appends after the list are ignored (PROTOCOL.md section 11).
        channel_types = tuple(payload[_INFO_SIZE : _INFO_SIZE + count])
        return cls(protocol, (major, minor, patch), board_id, max_payload, bytes(uid), channel_types)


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
