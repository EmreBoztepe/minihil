from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from minihil.__main__ import main
from minihil.apply import ApplyError, apply_plan
from minihil.config import load_plan
from minihil.device import Device, DeviceError
from minihil.protocol import CONFIG_BEGIN, CONFIG_CHANNEL, CONFIG_COMMIT, ENABLE_OUTPUTS, GET_CONFIG, GET_INFO, RESPONSE
from minihil.protocol import Channel
from test_channels import FakeFirmware

ROOT = Path(__file__).resolve().parents[2]
LOOPBACK = ROOT / "profiles" / "loopback.yaml"
VEHICLE = ROOT / "profiles" / "vehicle_ecu.yaml"


class ProfileFirmware(FakeFirmware):
    def __init__(self, board_id: int = 1, types: bytes = b"\1\2\3\4\5\6", max_channels: int = 32,
                 stored: list[Channel] | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.info = pack("<BBBBHB", 1, 0, 1, 0, board_id, 255) + bytes(12) + bytes([len(types)]) + types
        self.info += bytes([max_channels])
        self.stored = stored

    def _answer(self, msg_type: int, payload: bytes) -> tuple[int, bytes]:
        if msg_type == GET_INFO:
            return RESPONSE, self.info
        if msg_type == GET_CONFIG and self.stored is not None:
            self.channels = self.stored
        return super()._answer(msg_type, payload)


class ApplyTests(unittest.TestCase):
    def test_profiles_are_applied_without_enabling_outputs(self):
        for path, batches in ((LOOPBACK, 1), (VEHICLE, 2)):  # 21 channels need two requests
            with self.subTest(path=path.name):
                plan, port = load_plan(path), ProfileFirmware()
                self.assertEqual(apply_plan(Device(port), plan).board_id, 1)
                self.assertEqual(port.channels, plan.channels)
                self.assertEqual(len(port.sent(CONFIG_CHANNEL)), batches)
                self.assertEqual(port.sent(ENABLE_OUTPUTS), [])

    def test_unsuitable_device_is_left_alone(self):
        for firmware, message in ((dict(board_id=2), r"for stm32f407_disco \(0x0001\).*unknown \(0x0002\)"),
                                  (dict(types=b"\1\2\3\4"), "does not support pwm_out, freq_in"),
                                  (dict(max_channels=7), "8 channels, the device takes 7")):
            port = ProfileFirmware(**firmware)
            with self.subTest(firmware=firmware), self.assertRaisesRegex(ApplyError, message):
                apply_plan(Device(port), load_plan(LOOPBACK))
            self.assertEqual(port.sent(CONFIG_BEGIN), [])

    def test_refused_channel_is_named(self):
        port = ProfileFirmware(reject={CONFIG_COMMIT: b"\x05\x06\x0B"})
        with self.assertRaisesRegex(ApplyError, r"refused PWM_OUT \(pwm_out on PE9\): TIMER_CONFLICT"):
            apply_plan(Device(port), load_plan(LOOPBACK))
        with self.assertRaisesRegex(DeviceError, "BUSY"):
            apply_plan(Device(ProfileFirmware(reject={CONFIG_BEGIN: b"\x06"})), load_plan(LOOPBACK))

    def test_readback_difference(self):
        plan = load_plan(LOOPBACK)
        changed = [Channel.dac_out(0, 4, 683), *plan.channels[1:]]
        for stored, message in ((changed, "initial 682.*initial 683"), (plan.channels[:-1], r"PB11.*\(none\)")):
            with self.subTest(message=message), self.assertRaisesRegex(ApplyError, message):
                apply_plan(Device(ProfileFirmware(stored=stored)), plan)


class CliTests(unittest.TestCase):
    def run_cli(self, port: FakeFirmware, *args: str) -> tuple[int, str, str, bool]:
        output, errors = StringIO(), StringIO()
        with patch("minihil.__main__.serial.Serial") as serial, redirect_stdout(output), redirect_stderr(errors):
            serial.return_value.__enter__.return_value = port
            status = main(list(args))
        return status, output.getvalue(), errors.getvalue(), serial.called

    def test_apply_and_check(self):
        status, output, errors, _ = self.run_cli(ProfileFirmware(), "apply", str(LOOPBACK), "COM7")
        self.assertEqual(status, 0)
        self.assertIn("loopback: applied, 8 channels read back identical", output)
        self.assertIn("warning: signals.DAC1_OUT.pin: PA4", errors)
        status, output, _, opened = self.run_cli(ProfileFirmware(), "check", str(VEHICLE))
        self.assertEqual((status, opened), (0, False))
        self.assertIn("vehicle_ecu: valid, 21 channels on stm32f407_disco", output)

    def test_invalid_profile_never_opens_the_port(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "bad.yaml"
            path.write_text(LOOPBACK.read_text(encoding="utf-8").replace("PE9", "PB12"), encoding="utf-8")
            status, output, errors, opened = self.run_cli(
                ProfileFirmware(), "apply", str(path), "COM7", "--hardware-dir", str(ROOT / "hardware"))
        self.assertEqual((status, output, opened), (1, "", False))
        self.assertIn("error: signals.PWM_OUT.pin: PB12 cannot be pwm_out", errors)

    def test_device_error(self):
        status, _, errors, _ = self.run_cli(ProfileFirmware(board_id=2), "apply", str(LOOPBACK), "COM7")
        self.assertEqual(status, 1)
        self.assertIn("minihil: The profile is for stm32f407_disco", errors)


if __name__ == "__main__":
    unittest.main()
