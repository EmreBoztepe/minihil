from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from struct import pack
import unittest
from unittest.mock import patch

from minihil.cli import format_reading, main, parse_channel
from minihil.device import Device, DeviceError
from minihil.protocol import READ, RESPONSE, SET_PWM, Channel, FreqReading, PwmReading
from test_channels import FakeFirmware

PA1, PB11, PE9 = 0x01, 0x1B, 0x49

PWM = Channel.pwm_out(0, PE9, 1000, 25, open_drain=True)
FREQ = Channel.freq_in(1, PB11, pull=2, periods=16, timeout_ms=1000)
PWM_PAYLOAD = pack("<III", 168_000_000, 168_000, 42_000)
FREQ_PAYLOAD = pack("<IBIIIB", 84_000_000, 2, 168_000, 42_000, 1234, 1)
NO_SIGNAL_PAYLOAD = pack("<IBIIIB", 84_000_000, 0, 0, 0, 7, 1)


class TimerFirmware(FakeFirmware):
    """Answers READ of the timer channels and SET_PWM."""

    def __init__(self, freq_payload: bytes = FREQ_PAYLOAD, **kwargs) -> None:
        super().__init__(**kwargs)
        self.channels = [PWM, FREQ]
        self.freq_payload = freq_payload

    def _answer(self, msg_type: int, payload: bytes) -> tuple[int, bytes]:
        if msg_type == READ and msg_type not in self.reject:
            return RESPONSE, PWM_PAYLOAD if payload[0] == 0 else self.freq_payload
        return super()._answer(msg_type, payload)


class TimerChannelTests(unittest.TestCase):
    def test_entries_match_protocol_layout(self):
        # 1000 Hz = 1 000 000 mHz = 0x000F4240, 25 % = 2500 = 0x09C4
        self.assertEqual(PWM.encode(), bytes.fromhex("00 05 49 00 40 42 0F 00 C4 09 01 00"))
        self.assertEqual(FREQ.encode(), bytes.fromhex("01 06 1B 00 02 10 E8 03 00 00 00 00"))
        self.assertTrue(PWM.is_output)
        self.assertFalse(FREQ.is_output)
        self.assertEqual(PWM.describe(), "  0  pwm_out   PE9   open-drain, initial 1000 Hz, 25 %")
        self.assertEqual(FREQ.describe(), "  1  freq_in   PB11  pull down, 16 periods, timeout 1000 ms")

    def test_pwm_limits(self):
        for frequency, duty, message in ((0.999, 0, "frequency must be 1..100000 Hz"), (100_001, 0, "frequency"),
                                         (float("nan"), 0, "frequency"), (1000, -1, "duty must be 0..100 %"),
                                         (1000, 100.1, "duty")):
            with self.subTest(frequency=frequency, duty=duty), self.assertRaisesRegex(ValueError, message):
                Channel.pwm_out(0, PE9, frequency, duty)

    def test_set_pwm(self):
        port = TimerFirmware()
        Device(port).set_pwm(0, 33.333, 12.34)
        self.assertEqual(port.sent(SET_PWM), [bytes.fromhex("00 35 82 00 00 D2 04")])
        with self.assertRaises(ValueError):
            Device(port).set_pwm(0, 0, 50)
        self.assertEqual(len(port.sent(SET_PWM)), 1)

    def test_timer_conflict_is_named(self):
        with self.assertRaisesRegex(DeviceError, "channel 0 TIMER_CONFLICT"):
            Device(TimerFirmware(reject={SET_PWM: b"\x05\x00\x0B"})).set_pwm(0, 2000, 50)

    def test_readings(self):
        device = Device(TimerFirmware())
        pwm = device.read(PWM)
        self.assertEqual(pwm, PwmReading(168_000_000, 168_000, 42_000))
        self.assertEqual((pwm.frequency_hz, pwm.duty_percent), (1000, 25))
        freq = device.read(FREQ)
        self.assertEqual(freq, FreqReading(84_000_000, 2, 168_000, 42_000, 1234, 1))
        self.assertEqual((freq.frequency_hz, freq.duty_percent), (1000, 25))

    def test_no_signal_and_stopped(self):
        freq = Device(TimerFirmware(NO_SIGNAL_PAYLOAD)).read(FREQ)
        self.assertFalse(freq.has_signal)
        self.assertIsNone(freq.frequency_hz)
        self.assertIsNone(freq.duty_percent)
        self.assertEqual(format_reading(FREQ, freq), "ch 1 freq_in PB11: no signal, level 1  pulses 7")
        stopped = PwmReading(168_000_000, 0, 0)
        self.assertIsNone(stopped.frequency_hz)
        self.assertEqual(format_reading(PWM, stopped), "ch 0 pwm_out PE9: stopped")

    def test_malformed_readings(self):
        for payload in (FREQ_PAYLOAD[:-1], pack("<IBIIIB", 84_000_000, 1, 0, 0, 0, 0)):
            with self.subTest(payload=payload), self.assertRaisesRegex(DeviceError, "Malformed READ response"):
                Device(TimerFirmware(payload)).read(FREQ)
        # Fields appended by a newer firmware are ignored.
        self.assertEqual(Device(TimerFirmware(FREQ_PAYLOAD + b"\xAA")).read(FREQ).pulses, 1234)


class TimerCliTests(unittest.TestCase):
    def test_parse_specs(self):
        self.assertEqual(parse_channel(0, "pwm_out:PE9:1000:25:od"), PWM)
        self.assertEqual(parse_channel(0, "pwm_out:PE9:33.333"), Channel.pwm_out(0, PE9, 33.333))
        self.assertEqual(parse_channel(0, "pwm_out:PE9:50:od"), Channel.pwm_out(0, PE9, 50, 0, True))
        self.assertEqual(parse_channel(1, "freq_in:PB11:down:16:1000"), FREQ)
        self.assertEqual(parse_channel(1, "freq_in:PB11"), Channel.freq_in(1, PB11))
        self.assertEqual(parse_channel(1, "freq_in:PA1:4"), Channel.freq_in(1, PA1, periods=4))
        for spec, message in (
            ("pwm_out:PE9", "missing frequency"),
            ("pwm_out:PE9:od", "missing frequency"),
            ("pwm_out:PE9:fast", "frequency must be a number"),
            ("pwm_out:PE9:0.5", "frequency must be 1..100000 Hz"),
            ("pwm_out:PE9:100:101", "duty must be 0..100 %"),
            ("pwm_out:PE9:100:50:50", "too many options"),
            ("freq_in:PB11:sideways", "periods must be 1..64"),
            ("freq_in:PB11:65", "periods must be 1..64"),
            ("freq_in:PB11:up:4:9", "timeout_ms must be 10..10000"),
            ("freq_in:PB11:4:100:1", "too many options"),
        ):
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, message):
                parse_channel(0, spec)

    def run_cli(self, port: FakeFirmware, *args: str) -> tuple[int, str, str]:
        output, errors = StringIO(), StringIO()
        with patch("minihil.cli.serial.Serial") as open_serial, redirect_stdout(output), redirect_stderr(errors):
            open_serial.return_value.__enter__.return_value = port
            status = main(list(args))
        return status, output.getvalue(), errors.getvalue()

    def test_pwm_and_read(self):
        port = TimerFirmware()
        self.assertEqual(self.run_cli(port, "pwm", "COM6", "0", "1000", "25")[:2],
                         (0, "ch 0 pwm_out PE9: 1000 Hz  duty 25.000 %\n"))
        self.assertEqual(port.sent(SET_PWM), [bytes.fromhex("00 40 42 0F 00 C4 09")])
        self.assertEqual(self.run_cli(port, "read", "COM6", "1")[1],
                         "ch 1 freq_in PB11: 1000 Hz  duty 25.000 %  (2 periods)  pulses 1234\n")
        status, _, errors = self.run_cli(port, "pwm", "COM6", "0", "0", "25")
        self.assertEqual(status, 1)
        self.assertIn("frequency must be 1..100000 Hz", errors)


if __name__ == "__main__":
    unittest.main()
