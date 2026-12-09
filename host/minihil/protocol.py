"""Packet and stream framing for the miniHIL v1 wire protocol."""

from binascii import crc_hqx
from dataclasses import dataclass
from struct import Struct

VERSION = 1
REQUEST = 0x01
RESPONSE = 0x02
ERROR = 0x03
PING = 0x01
DELIMITER = b"\x00"
MAX_PAYLOAD = 255
MAX_ENCODED = 265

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
