from collections import deque
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

from minihil.cli import DEFAULT_BAUDRATE, main
from minihil.device import Device, DeviceError
from minihil.protocol import DELIMITER, ERROR, MAX_ENCODED, PING, REQUEST, RESPONSE
from minihil.protocol import FrameReceiver, Packet, cobs_decode, cobs_encode


# Fixed vectors shared by docs/PROTOCOL.md and firmware/tests/test_frame_packet.c.
PING_REQUEST = bytes.fromhex("05 01 01 01 01 06 02 68 69 11 30 00")
PING_REPLY = bytes.fromhex("05 01 02 01 01 06 02 68 69 93 E8 00")


class FakeSerial:
    def __init__(self, *replies: tuple[bytes, ...]) -> None:
        self._replies = iter(replies)
        self._incoming: deque[bytes] = deque()
        self.timeout = 1.0
        self.now = 0.0
        self.writes: list[bytes] = []

    @property
    def in_waiting(self) -> int:
        return len(self._incoming[0]) if self._incoming else 0

    def write(self, data: bytes) -> int:
        self.writes.append(data)
        if data != DELIMITER:
            self._incoming.extend(next(self._replies, ()))
        return len(data)

    def read(self, size: int) -> bytes:
        if not self._incoming:
            self.now += self.timeout
            return b""

        chunk = self._incoming.popleft()
        if len(chunk) > size:
            self._incoming.appendleft(chunk[size:])
        return chunk[:size]


class ProtocolTests(unittest.TestCase):
    def test_matches_firmware_vectors(self):
        for packet, frame in (
            (Packet(REQUEST, PING, 1, b"hi"), PING_REQUEST),
            (Packet(RESPONSE, PING, 1, b"hi"), PING_REPLY),
            (Packet(ERROR, 0x7F, 2, b"\x03"), bytes.fromhex("05 01 03 7F 02 05 01 03 0A 11 00")),
            (Packet(REQUEST, 0x04, 0x0102, b"\xE8\x03"), bytes.fromhex("0B 01 01 04 02 01 02 E8 03 02 3D 00")),
        ):
            with self.subTest(packet=packet):
                self.assertEqual(packet.encode_frame(), frame)
                self.assertEqual(Packet.decode_frame(frame[:-1]), packet)

    def test_cobs_full_block_uses_canonical_encoding(self):
        data = b"\x55" * 254
        encoded = b"\xFF" + data
        self.assertEqual(cobs_encode(data), encoded)
        self.assertEqual(cobs_decode(encoded + b"\x01"), data)
        self.assertEqual(cobs_decode(cobs_encode(data + b"\x00")), data + b"\x00")

    def test_max_payload_survives_fragmented_reads(self):
        packet = Packet(REQUEST, PING, 0xFFFF, bytes(range(255)))
        frame = packet.encode_frame()
        self.assertLessEqual(len(frame), MAX_ENCODED + 1)
        receiver = FrameReceiver()
        self.assertEqual(receiver.feed(frame[:-1]), [])
        self.assertEqual(receiver.feed(frame[-1:]), [packet])

    def test_rejects_oversized_payload(self):
        with self.assertRaisesRegex(ValueError, "Payload exceeds 255 bytes"):
            Packet(REQUEST, PING, 1, bytes(256)).encode_frame()

    def test_receiver_resynchronizes_at_delimiter(self):
        for invalid in (
            DELIMITER,
            b"\x05\x01\x00",
            PING_REPLY[:-2] + b"\xE9\x00",
            b"\x01" * (MAX_ENCODED + 1) + DELIMITER,
        ):
            with self.subTest(invalid=invalid[:16]):
                receiver = FrameReceiver()
                self.assertEqual(receiver.feed(invalid[:-1]), [])
                self.assertEqual(receiver.feed(invalid[-1:] + PING_REPLY), [Packet(RESPONSE, PING, 1, b"hi")])


class DeviceTests(unittest.TestCase):
    def test_ignores_unrelated_frames_then_reads_split_response(self):
        wrong_seq = Packet(RESPONSE, PING, 0, b"hi").encode_frame()
        wrong_type = Packet(RESPONSE, 0x02, 1, b"hi").encode_frame()
        port = FakeSerial((wrong_seq + wrong_type + PING_REQUEST + PING_REPLY[:5], PING_REPLY[5:]))

        self.assertEqual(Device(port).ping(b"hi"), b"hi")
        self.assertEqual(port.writes, [DELIMITER, PING_REQUEST])

    def test_retry_reuses_sequence_and_accepts_late_response(self):
        port = FakeSerial((PING_REPLY[:5],), (PING_REPLY[5:],))
        with patch("minihil.device.monotonic", side_effect=lambda: port.now):
            self.assertEqual(Device(port).ping(b"hi"), b"hi")

        self.assertEqual(port.writes, [DELIMITER, PING_REQUEST] * 2)
        self.assertAlmostEqual(port.now, 0.100)
        self.assertEqual(port.timeout, 1.0)

    def test_times_out_after_three_retries_and_advances_sequence(self):
        next_reply = Packet(RESPONSE, PING, 2).encode_frame()
        port = FakeSerial((), (), (), (), (next_reply,))
        with patch("minihil.device.monotonic", side_effect=lambda: port.now):
            device = Device(port)
            with self.assertRaisesRegex(TimeoutError, "after 4 attempts"):
                device.ping(b"hi")
            self.assertEqual(port.writes, [DELIMITER, PING_REQUEST] * 4)
            self.assertAlmostEqual(port.now, 0.400)
            self.assertEqual(port.timeout, 1.0)
            self.assertEqual(device.ping(), b"")
        self.assertEqual(port.writes[-1], Packet(REQUEST, PING, 2).encode_frame())

    def test_reports_matching_error_and_invalid_response(self):
        for reply, message in (
            (Packet(ERROR, PING, 1, b"\x03"), "device error 0x03"),
            (Packet(RESPONSE, PING, 1, b"bye"), "payload does not match"),
            (Packet(RESPONSE, PING, 1, b"hi", version=2), "Unsupported protocol version 2"),
        ):
            with self.subTest(reply=reply):
                port = FakeSerial((reply.encode_frame(),))
                with self.assertRaisesRegex(DeviceError, message):
                    Device(port).ping(b"hi")
                self.assertEqual(port.writes, [DELIMITER, PING_REQUEST])


class CliTests(unittest.TestCase):
    def test_ping_prints_success(self):
        port = FakeSerial((PING_REPLY,))
        output = StringIO()
        with patch("minihil.cli.serial.Serial") as open_serial, redirect_stdout(output):
            open_serial.return_value.__enter__.return_value = port
            self.assertEqual(main(["ping", "COM5"]), 0)
        self.assertIn("PING OK (2 bytes)", output.getvalue())
        self.assertEqual(port.writes, [DELIMITER, PING_REQUEST])
        self.assertEqual(open_serial.call_args.args, ("COM5", DEFAULT_BAUDRATE))

    def test_ping_uses_requested_baud(self):
        port = FakeSerial((PING_REPLY,))
        with patch("minihil.cli.serial.Serial") as open_serial, redirect_stdout(StringIO()):
            open_serial.return_value.__enter__.return_value = port
            self.assertEqual(main(["ping", "COM7", "--baud", "115200"]), 0)
        self.assertEqual(open_serial.call_args.args, ("COM7", 115200))

    def test_serial_open_error_sets_nonzero_status(self):
        output = StringIO()
        with patch("minihil.cli.serial.Serial", side_effect=OSError("Port unavailable")), redirect_stderr(output):
            self.assertEqual(main(["ping", "COM5"]), 1)
        self.assertIn("Port unavailable", output.getvalue())
