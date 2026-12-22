from collections import deque
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from struct import pack
import unittest
from unittest.mock import patch

from minihil.cli import main, parse_channel
from minihil.device import Device, DeviceError
from minihil.protocol import ADC_IN, CONFIG_BEGIN, CONFIG_CHANNEL, CONFIG_COMMIT, DAC_OUT
from minihil.protocol import ENABLE_OUTPUTS, ERROR, GET_CONFIG, READ, RESPONSE, SET
from minihil.protocol import AdcReading, Channel, DeviceInfo, FrameReceiver, Packet, parse_pin, pin_name
from test_get_info import INFO_PAYLOAD, info_payload

PA1, PA4, PD0, PD1 = 0x01, 0x04, 0x30, 0x31


class FakeFirmware:
    """Serial port answering channel commands like the firmware, without its validation.

    reject maps a msg_type to the ERROR payload returned for it instead.
    """

    def __init__(self, reject: dict[int, bytes] | None = None) -> None:
        self.timeout = 1.0
        self.requests: list[Packet] = []
        self.channels: list[Channel] = []
        self.staged: dict[int, Channel] = {}
        self.safe = True
        self.adc = AdcReading(1621, 100, 103)
        self.levels: dict[int, int] = {}
        self.reject = reject or {}
        self._receiver = FrameReceiver()
        self._incoming: deque[bytes] = deque()

    @property
    def in_waiting(self) -> int:
        return len(self._incoming[0]) if self._incoming else 0

    def read(self, size: int) -> bytes:
        if not self._incoming:
            return b""
        chunk = self._incoming.popleft()
        if len(chunk) > size:
            self._incoming.appendleft(chunk[size:])
        return chunk[:size]

    def write(self, data: bytes) -> int:
        for request in self._receiver.feed(data):
            self.requests.append(request)
            kind, payload = self._answer(request.msg_type, request.payload)
            self._incoming.append(Packet(kind, request.msg_type, request.seq, payload).encode_frame())
        return len(data)

    def sent(self, msg_type: int) -> list[bytes]:
        return [r.payload for r in self.requests if r.msg_type == msg_type]

    def _answer(self, msg_type: int, payload: bytes) -> tuple[int, bytes]:
        if msg_type in self.reject:
            return ERROR, self.reject[msg_type]
        if msg_type == CONFIG_BEGIN:
            self.staged.clear()
        elif msg_type == CONFIG_CHANNEL:
            for offset in range(0, len(payload), 12):
                channel = Channel.decode(payload[offset : offset + 12])
                self.staged[channel.index] = channel
        elif msg_type == CONFIG_COMMIT:
            self.channels = [self.staged[i] for i in range(payload[0])]
            self.safe = True
        elif msg_type == GET_CONFIG:
            entries = self.channels[payload[0] : payload[0] + 20]
            return RESPONSE, bytes([len(self.channels)]) + b"".join(c.encode() for c in entries)
        elif msg_type == SET:
            if self.safe:
                return ERROR, b"\x08"
            index, value = payload[0], payload[1] | payload[2] << 8
            self.levels[index] = value
        elif msg_type == READ:
            channel = self.channels[payload[0]]
            if channel.type == ADC_IN:
                return RESPONSE, pack("<HHH", self.adc.mean_x16, self.adc.min, self.adc.max)
            value = self.levels.get(channel.index, 0)
            return RESPONSE, pack("<H", value) if channel.type == DAC_OUT else bytes([value])
        elif msg_type == ENABLE_OUTPUTS:
            self.safe = False
        return RESPONSE, b""


STANDARD = [
    Channel.gpio_out(0, PD0, initial=1, open_drain=True),
    Channel.gpio_in(1, PD1, pull=1),
    Channel.dac_out(2, PA4, initial=1000),
    Channel.adc_in(3, PA1, samples=3),
]


class ChannelModelTests(unittest.TestCase):
    def test_pin_codes(self):
        self.assertEqual(parse_pin("PA4"), 0x04)
        self.assertEqual(parse_pin(" pc1 "), 0x21)
        self.assertEqual(parse_pin("PB10"), 0x1A)
        self.assertEqual(parse_pin("PH15"), 0x7F)
        for code in (0x00, 0x1A, 0x7F):
            self.assertEqual(parse_pin(pin_name(code)), code)
        for name in ("PA16", "PI0", "A4", "P4", "PA", "PA-1"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Invalid pin name"):
                parse_pin(name)

    def test_channel_entries_match_protocol_layout(self):
        self.assertEqual(STANDARD[0].encode(), bytes.fromhex("00 01 30 00 01 01 00 00 00 00 00 00"))
        self.assertEqual(STANDARD[1].encode(), bytes.fromhex("01 02 31 00 01 00 00 00 00 00 00 00"))
        self.assertEqual(STANDARD[2].encode(), bytes.fromhex("02 03 04 00 E8 03 00 00 00 00 00 00"))
        self.assertEqual(STANDARD[3].encode(), bytes.fromhex("03 04 01 00 03 00 00 00 00 00 00 00"))
        for channel in STANDARD:
            self.assertEqual(Channel.decode(channel.encode()), channel)
        with self.assertRaisesRegex(ValueError, "expected 12"):
            Channel.decode(bytes(11))

    def test_describe(self):
        self.assertEqual(
            [c.describe() for c in STANDARD],
            ["  0  gpio_out  PD0   open-drain, initial 1", "  1  gpio_in   PD1   pull up",
             "  2  dac_out   PA4   initial 1000", "  3  adc_in    PA1   3 samples"],
        )

    def test_get_info_max_channels(self):
        self.assertIsNone(DeviceInfo.parse(INFO_PAYLOAD).max_channels)
        info = DeviceInfo.parse(info_payload(channel_types=b"\x01\x02\x03\x04") + b"\x20\xAA")
        self.assertEqual((info.channel_types, info.max_channels), ((1, 2, 3, 4), 32))


class DeviceChannelTests(unittest.TestCase):
    def test_configure_sends_staged_chunks_then_commit(self):
        port = FakeFirmware()
        channels = [Channel.gpio_in(i, 0x40 + i if i < 16 else 0x10 + i - 16) for i in range(25)]
        Device(port).configure(channels)
        self.assertEqual([r.msg_type for r in port.requests],
                         [CONFIG_BEGIN, CONFIG_CHANNEL, CONFIG_CHANNEL, CONFIG_COMMIT])
        self.assertEqual([len(p) for p in port.sent(CONFIG_CHANNEL)], [240, 60])
        self.assertEqual(port.sent(CONFIG_COMMIT), [b"\x19"])
        self.assertEqual(port.channels, channels)

    def test_configure_rejects_gaps_before_sending(self):
        port = FakeFirmware()
        with self.assertRaisesRegex(ValueError, "0..n-1"):
            Device(port).configure([Channel.gpio_in(1, PD0)])
        self.assertEqual(port.requests, [])

    def test_get_config_reads_pages(self):
        port = FakeFirmware()
        device = Device(port)
        self.assertEqual(device.get_config(), [])
        channels = [Channel.gpio_in(i, 0x40 + i if i < 16 else 0x10 + i - 16) for i in range(25)]
        port.channels = channels
        self.assertEqual(device.get_config(), channels)
        self.assertEqual(port.sent(GET_CONFIG)[-2:], [b"\x00", b"\x14"])

    def test_set_read_enable(self):
        port = FakeFirmware()
        device = Device(port)
        device.configure(STANDARD)
        with self.assertRaises(DeviceError) as caught:
            device.set(2, 2048)
        self.assertEqual(caught.exception.code, 0x08)
        self.assertIn("SAFE_STATE", str(caught.exception))
        device.enable_outputs()
        device.set(2, 2048)
        self.assertEqual(port.sent(SET)[-1], bytes.fromhex("02 00 08"))
        self.assertEqual(device.read(STANDARD[2]), 2048)
        self.assertEqual(device.read(STANDARD[1]), 0)
        reading = device.read(STANDARD[3])
        self.assertEqual(reading, AdcReading(1621, 100, 103))
        self.assertAlmostEqual(reading.mean, 101.3125)

    def test_channel_error_detail(self):
        port = FakeFirmware(reject={CONFIG_COMMIT: b"\x05\x03\x06\xEE"})
        with self.assertRaises(DeviceError) as caught:
            Device(port).configure(STANDARD)
        error = caught.exception
        self.assertEqual((error.code, error.index, error.reason), (0x05, 3, 0x06))
        self.assertEqual(str(error),
                         "CONFIG_COMMIT failed with device error 0x05 (INVALID_ARG): channel 3 PIN_IN_USE")

    def test_error_payload_forms(self):
        for payload, message, index in (
            (b"\x04", r"device error 0x04 \(BAD_LEN\)$", None),
            (b"\x07\x01\x02", r"device error 0x07 \(INTERNAL\)$", None),
            (b"\x05\x01\x7F", "channel 1 reason 0x7F", 1),
            (b"", "Malformed SET error response", None),
        ):
            with self.subTest(payload=payload):
                with self.assertRaisesRegex(DeviceError, message) as caught:
                    Device(FakeFirmware(reject={SET: payload})).set(1, 0)
                self.assertEqual(caught.exception.index, index)

    def test_malformed_read(self):
        port = FakeFirmware(reject={})
        device = Device(port)
        port.channels = [Channel.adc_in(0, PA1)]
        with patch.object(port, "_answer", return_value=(RESPONSE, b"\x01\x02")):
            with self.assertRaisesRegex(DeviceError, "Malformed READ response"):
                device.read(port.channels[0])


class ChannelCliTests(unittest.TestCase):
    def test_parse_channel_specs(self):
        self.assertEqual(parse_channel(0, "gpio_out:PD0:1:od"), STANDARD[0])
        self.assertEqual(parse_channel(0, "gpio_out:pd0:od:1"), STANDARD[0])
        self.assertEqual(parse_channel(5, "gpio_out:PD0"), Channel.gpio_out(5, PD0))
        self.assertEqual(parse_channel(1, "gpio_in:PD1:up"), STANDARD[1])
        self.assertEqual(parse_channel(1, "gpio_in:PD1"), Channel.gpio_in(1, PD1))
        self.assertEqual(parse_channel(2, "dac_out:PA4:1000"), STANDARD[2])
        self.assertEqual(parse_channel(3, "adc_in:PA1:3"), STANDARD[3])
        self.assertEqual(parse_channel(3, "adc_in:PA1"), Channel.adc_in(3, PA1, 16))
        for spec, message in (
            ("lin_out:PA0", "unknown type 'lin_out'"),
            ("gpio_in", "missing pin"),
            ("gpio_in:PZ1", "Invalid pin name"),
            ("gpio_out:PD0:2", "options are 0, 1"),
            ("gpio_out:PD0:0:1", "options are 0, 1"),
            ("gpio_in:PD0:sideways", "pull must be one of none, up, down"),
            ("dac_out:PA4:4096", "initial value must be 0..4095"),
            ("adc_in:PA1:0", "samples must be 1..255"),
            ("adc_in:PA1:1:2", "too many options"),
        ):
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, message):
                parse_channel(0, spec)

    def run_cli(self, port: FakeFirmware, *args: str) -> tuple[int, str, str]:
        output, errors = StringIO(), StringIO()
        with patch("minihil.cli.serial.Serial") as open_serial, redirect_stdout(output), redirect_stderr(errors):
            open_serial.return_value.__enter__.return_value = port
            status = main(list(args))
        return status, output.getvalue(), errors.getvalue()

    def test_configure_enable_set_read(self):
        port = FakeFirmware()
        status, output, _ = self.run_cli(
            port, "configure", "COM6", "gpio_out:PD0:1:od", "gpio_in:PD1:up", "dac_out:PA4:1000", "adc_in:PA1:3")
        self.assertEqual(status, 0)
        self.assertEqual(port.channels, STANDARD)
        self.assertIn("  2  dac_out   PA4   initial 1000", output)
        self.assertIn("Outputs are passive", output)

        status, _, errors = self.run_cli(port, "set", "COM6", "2", "2048")
        self.assertEqual(status, 1)
        self.assertIn("SAFE_STATE", errors)
        self.assertIn("'hilctl enable' drives them", errors)

        self.assertEqual(self.run_cli(port, "enable", "COM6")[0], 0)
        self.assertEqual(self.run_cli(port, "set", "COM6", "2", "2048")[:2], (0, "ch 2 = 2048\n"))
        self.assertEqual(self.run_cli(port, "read", "COM6", "2")[1], "ch 2 dac_out PA4: 2048\n")
        with patch("minihil.cli.sleep"):
            status, output, _ = self.run_cli(port, "read", "COM6", "3", "--count", "2")
        self.assertEqual(output, "ch 3 adc_in PA1: mean 101.31  min 100  max 103\n" * 2)

        status, _, errors = self.run_cli(port, "read", "COM6", "4")
        self.assertEqual(status, 1)
        self.assertIn("No channel 4: the device has 4 channels", errors)

    def test_configure_shows_and_clears(self):
        port = FakeFirmware()
        port.channels = STANDARD[:2]
        status, output, _ = self.run_cli(port, "configure", "COM6")
        self.assertEqual(status, 0)
        self.assertEqual(output.splitlines(), [STANDARD[0].describe(), STANDARD[1].describe()])
        self.assertEqual(port.sent(CONFIG_COMMIT), [])

        status, output, _ = self.run_cli(port, "configure", "COM6", "--clear")
        self.assertEqual((status, output), (0, "No channels configured\n"))
        self.assertEqual(port.sent(CONFIG_COMMIT), [b"\x00"])

    def test_configure_reports_spec_errors_without_touching_the_device(self):
        port = FakeFirmware()
        status, _, errors = self.run_cli(port, "configure", "COM6", "gpio_in:PD1", "dac_out:PA4:5000")
        self.assertEqual(status, 1)
        self.assertIn("Channel 1 'dac_out:PA4:5000': initial value must be 0..4095", errors)
        self.assertEqual(port.requests, [])


if __name__ == "__main__":
    unittest.main()
