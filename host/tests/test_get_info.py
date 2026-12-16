from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

from minihil.cli import main
from minihil.device import Device, DeviceError
from minihil.protocol import DELIMITER, ERROR, GET_INFO, REQUEST, RESPONSE, DeviceInfo, Packet
from test_ping import FakeSerial

# Example frames from docs/PROTOCOL.md section 12: seq 3, fw 0.1.0, board 0x0001, example UID.
GET_INFO_REQUEST = bytes.fromhex("05 01 01 02 03 01 03 D9 55 00")
GET_INFO_REPLY = bytes.fromhex(
    "05 01 02 02 03 03 14 01 02 01 02 01 0E FF 10 11 12 13 14 15 16 17 18 19 1A 1B 03 52 57 00"
)
INFO_PAYLOAD = bytes.fromhex("01 00 01 00 01 00 FF") + bytes(range(0x10, 0x1C)) + b"\x00"


def info_payload(protocol: int = 1, channel_types: bytes = b"") -> bytes:
    return bytes([protocol]) + INFO_PAYLOAD[1:-1] + bytes([len(channel_types)]) + channel_types


class DeviceInfoTests(unittest.TestCase):
    def test_matches_protocol_document_vectors(self):
        self.assertEqual(Packet(REQUEST, GET_INFO, 3).encode_frame(), GET_INFO_REQUEST)
        reply = Packet.decode_frame(GET_INFO_REPLY[:-1])
        self.assertEqual(reply, Packet(RESPONSE, GET_INFO, 3, INFO_PAYLOAD))

        info = DeviceInfo.parse(reply.payload)
        self.assertEqual(info.protocol_version, 1)
        self.assertEqual(info.firmware_version, (0, 1, 0))
        self.assertEqual(info.board_id, 0x0001)
        self.assertEqual(info.board_name, "stm32f407_disco")
        self.assertEqual(info.max_payload, 255)
        self.assertEqual(info.uid, bytes(range(0x10, 0x1C)))
        self.assertEqual(info.channel_types, ())

    def test_parses_channel_type_list_and_unknown_board(self):
        payload = bytearray(info_payload(channel_types=b"\x01\x02"))
        payload[4:6] = b"\x34\x12"
        info = DeviceInfo.parse(bytes(payload))
        self.assertEqual(info.channel_types, (1, 2))
        self.assertEqual(info.board_id, 0x1234)
        self.assertIsNone(info.board_name)

    def test_ignores_fields_appended_by_newer_firmware(self):
        info = DeviceInfo.parse(info_payload(channel_types=b"\x01\x02") + b"\xAA\xBB")
        self.assertEqual(info.channel_types, (1, 2))
        self.assertEqual(DeviceInfo.parse(INFO_PAYLOAD + b"\x01").channel_types, ())

    def test_rejects_malformed_payloads(self):
        for payload, message in (
            (INFO_PAYLOAD[:-1], "expected at least 20"),
            (info_payload(channel_types=b"\x01")[:-1], "lists 1 channel types but carries 0"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    DeviceInfo.parse(payload)


class GetInfoDeviceTests(unittest.TestCase):
    def request_with(self, reply: Packet) -> FakeSerial:
        return FakeSerial((reply.encode_frame(),))

    def test_reads_info(self):
        port = self.request_with(Packet(RESPONSE, GET_INFO, 1, INFO_PAYLOAD))
        info = Device(port).get_info()
        self.assertEqual(info.firmware_version, (0, 1, 0))
        self.assertEqual(port.writes, [DELIMITER, Packet(REQUEST, GET_INFO, 1).encode_frame()])

    def test_rejects_other_protocol_version_and_malformed_reply(self):
        for reply, message in (
            (Packet(RESPONSE, GET_INFO, 1, info_payload(protocol=2)), "speaks protocol v2, this host supports v1"),
            (Packet(RESPONSE, GET_INFO, 1, INFO_PAYLOAD[:10]), "Malformed GET_INFO response"),
            (Packet(ERROR, GET_INFO, 1, b"\x03"), r"GET_INFO failed with device error 0x03 \(UNKNOWN_CMD\)"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(DeviceError, message):
                    Device(self.request_with(reply)).get_info()


class InfoCliTests(unittest.TestCase):
    def test_info_prints_identity(self):
        port = FakeSerial((Packet(RESPONSE, GET_INFO, 1, INFO_PAYLOAD).encode_frame(),))
        output = StringIO()
        with patch("minihil.cli.serial.Serial") as open_serial, redirect_stdout(output):
            open_serial.return_value.__enter__.return_value = port
            self.assertEqual(main(["info", "COM5"]), 0)
        text = output.getvalue()
        self.assertIn("stm32f407_disco (0x0001)", text)
        self.assertIn("Firmware       0.1.0", text)
        self.assertIn("UID            101112131415161718191A1B", text)
        self.assertIn("Channel types  none", text)


if __name__ == "__main__":
    unittest.main()
