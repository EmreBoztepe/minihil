from time import monotonic
import unittest

from gui_case import WindowCase
from test_testcase import LOOPBACK_TESTS

from minihil.config import load_cases
from minihil.device import Device
from minihil.runner import Outcome, Runner
from minihil_gui.__main__ import build_window
from minihil_gui.demo import DemoBoard
from test_gui_live import DAC1, DAC1_SENSE, LOOPBACK, PWM_SENSE


class DemoBoardTests(unittest.TestCase):
    def test_behaves_like_the_real_loopback_board(self):
        """The repository's loopback tests end as on the hardware: all pass but the intended failure."""
        runner = Runner(Device(DemoBoard()))
        for case in load_cases(LOOPBACK_TESTS):
            with self.subTest(case=case.id):
                expected = Outcome.FAIL if case.id == "intentional_fail" else Outcome.PASS
                result = runner.run(case)
                self.assertEqual(result.outcome, expected, result.problems)

    def test_watchdog_makes_the_outputs_safe(self):
        board = DemoBoard()
        device = Device(board)
        device.heartbeat(100)
        device.enable_outputs()
        self.assertFalse(device.heartbeat(100).is_safe)
        board._fed = monotonic() - 0.2
        self.assertEqual(device.heartbeat(100).safe_state_name, "HEARTBEAT_TIMEOUT")

    def test_wrong_baud_rate_gets_no_answer(self):
        with self.assertRaises(TimeoutError):
            Device(DemoBoard().open("DEMO", 115200)).get_info()


class DemoWindowTests(WindowCase):
    def make_window(self):
        return build_window(demo=True)

    def test_demo_is_labelled_and_works_without_a_board(self):
        self.assertIn("DEMO", self.window.windowTitle())
        self.connect()
        self.assertEqual(self.window.link.text(), "DEMO, stm32f407_disco")
        live = self.window.live
        live.load_profile(LOOPBACK)
        self.wait(live.enable.isEnabled)
        live.enable.click()
        self.wait(live.rows[DAC1].isEnabled)
        live.rows[DAC1].number.setValue(2.0)
        self.wait(lambda: live.values[DAC1_SENSE].text().startswith(("2.0", "1.99")))
        self.wait(lambda: live.values[PWM_SENSE].text() == "1000 Hz, 25.0 % duty")


if __name__ == "__main__":
    unittest.main()
