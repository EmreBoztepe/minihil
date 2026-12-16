from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

from minihil.cli import main
from minihil.device import Device, DeviceError
from minihil.protocol import DELIMITER, ERROR, HEARTBEAT, REQUEST, RESET_TO_SAFE, RESPONSE
from minihil.protocol import HeartbeatStatus, Packet
from test_ping import FakeSerial

# Same status as firmware/tests/test_hil_usb_cdc.c: uptime 0x01020304 ms, POWER_ON, 0 CRC and 2 frame errors.
STATUS = bytes.fromhex("04 03 02 01 01 00 00 02 00")


def status_reply(seq: int, payload: bytes = STATUS) -> bytes:
    return Packet(RESPONSE, HEARTBEAT, seq, payload).encode_frame()


class HeartbeatStatusTests(unittest.TestCase):
    def test_parses_status(self):
        status = HeartbeatStatus.parse(STATUS)
        self.assertEqual(status, HeartbeatStatus(0x01020304, 1, 0, 2))
        self.assertTrue(status.is_safe)
        self.assertEqual(status.safe_state_name, "POWER_ON")
        self.assertFalse(HeartbeatStatus.parse(bytes(9)).is_safe)
        self.assertEqual(HeartbeatStatus.parse(STATUS[:4] + b"\x09" + STATUS[5:]).safe_state_name, "0x09")

    def test_rejects_wrong_size(self):
        with self.assertRaisesRegex(ValueError, "has 8 bytes, expected at least 9"):
            HeartbeatStatus.parse(STATUS[:-1])

    def test_ignores_fields_appended_by_newer_firmware(self):
        self.assertEqual(HeartbeatStatus.parse(STATUS + b"\x11\x22"), HeartbeatStatus.parse(STATUS))


class HeartbeatDeviceTests(unittest.TestCase):
    def test_sends_timeout_and_reads_status(self):
        port = FakeSerial((status_reply(1),))
        self.assertEqual(Device(port).heartbeat(1000).rx_frame_errors, 2)
        # timeout_ms 1000 = E8 03, as in the HEARTBEAT example of docs/PROTOCOL.md.
        self.assertEqual(port.writes, [DELIMITER, Packet(REQUEST, HEARTBEAT, 1, b"\xE8\x03").encode_frame()])

    def test_validates_timeout_before_sending(self):
        for timeout_ms in (-1, 99, 10001):
            with self.subTest(timeout_ms=timeout_ms):
                port = FakeSerial()
                with self.assertRaisesRegex(ValueError, "must be 0 or 100..10000"):
                    Device(port).heartbeat(timeout_ms)
                self.assertEqual(port.writes, [DELIMITER])
        for timeout_ms in (0, 100, 10000):
            with self.subTest(timeout_ms=timeout_ms):
                Device(FakeSerial((status_reply(1),))).heartbeat(timeout_ms)

    def test_reports_malformed_and_error_responses(self):
        for reply, message in (
            (status_reply(1, STATUS[:-1]), "Malformed HEARTBEAT response"),
            (Packet(ERROR, HEARTBEAT, 1, b"\x05"), r"device error 0x05 \(INVALID_ARG\)"),
        ):
            with self.subTest(message=message):
                port = FakeSerial((reply if isinstance(reply, bytes) else reply.encode_frame(),))
                with self.assertRaisesRegex(DeviceError, message):
                    Device(port).heartbeat()


class ResetToSafeTests(unittest.TestCase):
    def test_sends_empty_request(self):
        port = FakeSerial((Packet(RESPONSE, RESET_TO_SAFE, 1).encode_frame(),))
        Device(port).reset_to_safe()
        self.assertEqual(port.writes, [DELIMITER, Packet(REQUEST, RESET_TO_SAFE, 1).encode_frame()])

    def test_ignores_fields_appended_by_newer_firmware(self):
        port = FakeSerial((Packet(RESPONSE, RESET_TO_SAFE, 1, b"\x00").encode_frame(),))
        Device(port).reset_to_safe()


class HeartbeatCliTests(unittest.TestCase):
    def run_cli(self, port: FakeSerial, *args: str, sleep=None) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with patch("minihil.cli.serial.Serial") as open_serial, patch("minihil.cli.sleep", sleep or (lambda s: None)), \
                redirect_stdout(out), redirect_stderr(err):
            open_serial.return_value.__enter__.return_value = port
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_heartbeat_count_prints_each_status(self):
        port = FakeSerial((status_reply(1),), (status_reply(2),))
        code, out, _ = self.run_cli(port, "heartbeat", "COM5", "--count", "2")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("safe_state POWER_ON"), 2)
        self.assertIn("uptime  16909.060 s", out)
        self.assertEqual(port.writes[1:], [Packet(REQUEST, HEARTBEAT, seq, b"\xE8\x03").encode_frame() for seq in (1, 2)])

    def test_ctrl_c_stops_and_warns_about_watchdog(self):
        def interrupt(seconds):
            raise KeyboardInterrupt

        port = FakeSerial((status_reply(1),))
        code, out, _ = self.run_cli(port, "heartbeat", "COM5", "--timeout-ms", "500", sleep=interrupt)
        self.assertEqual(code, 0)
        self.assertIn("enters the safe state 500 ms after the last heartbeat", out)

    def test_invalid_timeout_fails(self):
        code, _, err = self.run_cli(FakeSerial(), "heartbeat", "COM5", "--timeout-ms", "50")
        self.assertEqual(code, 1)
        self.assertIn("must be 0 or 100..10000", err)

    def test_safe_command(self):
        port = FakeSerial((Packet(RESPONSE, RESET_TO_SAFE, 1).encode_frame(),))
        code, out, _ = self.run_cli(port, "safe", "COM5")
        self.assertEqual(code, 0)
        self.assertIn("safe state (HOST_REQUEST)", out)


if __name__ == "__main__":
    unittest.main()
