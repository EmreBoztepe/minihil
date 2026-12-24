from math import isnan
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest

from gui_case import Board, GuiCase, WindowCase

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QValidator, QWheelEvent
from PySide6.QtTest import QTest

from minihil.config import load_plan
from minihil.protocol import CONFIG_BEGIN, ENABLE_OUTPUTS, HEARTBEAT, RESET_TO_SAFE, SET, SET_PWM
from minihil.protocol import FreqReading, HeartbeatStatus
from minihil_gui.live import LivePage, format_value
from minihil_gui.widgets import NumberBox
from minihil_gui.worker import DeviceWorker

ROOT = Path(__file__).resolve().parents[2]
LOOPBACK = ROOT / "profiles" / "loopback.yaml"
DAC1, DAC1_SENSE, DAC2, DAC2_SENSE, GPIO, GPIO_SENSE, PWM, PWM_SENSE = range(8)
OFF, ON = HeartbeatStatus(0, 5, 0, 0), HeartbeatStatus(0, 0, 0, 0)


class WorkerChannelTests(GuiCase):
    """The worker without its thread: slots run directly, the timers never fire."""

    def setUp(self) -> None:
        self.start(Board())

    def start(self, board: Board) -> None:
        self.board = board
        self.plan = load_plan(LOOPBACK)
        self.worker = DeviceWorker(lambda *args, **options: self.board, lambda: [])
        self.applied, self.lost, self.driven, self.refused, self.samples, self.closed = [], [], [], [], [], []
        self.worker.applied.connect(self.applied.append)
        self.worker.no_profile.connect(self.lost.append)
        self.worker.driven.connect(lambda index, error: self.driven.append((index, error)))
        self.worker.refused.connect(self.refused.append)
        self.worker.sampled.connect(lambda time, readings: self.samples.append(readings))
        self.worker.closed.connect(self.closed.append)
        self.worker.open_link("COM7", 921600)

    def test_apply_leaves_the_outputs_off_and_starts_measuring(self):
        self.worker.apply(self.plan)
        self.assertEqual(self.applied, [self.plan])
        self.assertEqual(self.board.channels, self.plan.channels)
        self.assertTrue(self.board.safe)
        self.assertTrue(self.worker._sampler.isActive())
        self.worker._sample()
        self.assertEqual(sorted(self.samples[0]), [DAC1_SENSE, DAC2_SENSE, GPIO_SENSE, PWM_SENSE])

    def test_drive_commands(self):
        self.worker.apply(self.plan)
        self.worker.enable()
        self.worker.drive(DAC1, (2048,))
        self.worker.drive(PWM, (50.5, 10.0))
        self.worker.drive(PWM, (0.0, 10.0))  # 0 Hz: duty 0 stops the edges
        self.assertEqual(self.board.sent(SET), [pack("<BH", DAC1, 2048), pack("<BH", PWM, 0)])
        self.assertEqual(self.board.sent(SET_PWM), [pack("<BIH", PWM, 50500, 1000)])
        self.assertEqual(self.driven, [(DAC1, ""), (PWM, ""), (PWM, "")])

    def test_nothing_is_sent_without_a_profile(self):
        count = len(self.board.requests)
        self.worker.enable()
        self.worker.drive(DAC1, (1,))
        self.worker._sample()
        self.assertEqual(len(self.board.requests), count)

    def test_refusals_keep_the_link(self):
        self.worker.apply(self.plan)
        self.worker.drive(DAC1, (1,))  # outputs are off
        self.assertIn("çıkışlar kapalı", self.driven[-1][1])
        self.board.reject = {SET_PWM: bytes([5, PWM, 11]), ENABLE_OUTPUTS: b"\x07"}
        self.worker.drive(PWM, (100.0, 50.0))
        self.assertIn("aynı timer", self.driven[-1][1])
        self.worker.enable()
        self.assertIn("Çıkışlar açılamadı", self.refused[-1])
        self.assertEqual(self.closed, [])

    def test_refused_profile_leaves_the_board_safe(self):
        for board, message in ((Board(board_id=9), "The profile is for stm32f407_disco"),
                               (Board(reject={CONFIG_BEGIN: b"\x06"}), "BUSY")):
            with self.subTest(message=message):
                self.start(board)
                board.safe = False  # still driving an earlier profile
                self.worker.apply(self.plan)
                self.assertIn(message, self.lost[0])
                self.assertTrue(board.safe)
                self.assertFalse(self.worker._sampler.isActive())
                self.assertEqual((self.applied, self.closed), ([], []))

    def test_lost_link_during_each_action(self):
        for action in (lambda w: w.apply(self.plan), lambda w: w.enable(), lambda w: w.drive(DAC1, (1,)),
                       lambda w: w._sample()):
            self.start(Board())
            self.worker.apply(self.plan)
            self.board.unplugged = True
            action(self.worker)
            self.assertEqual(len(self.closed), 1)
            self.assertIn("kendisi kapatır", self.closed[0])
            self.assertFalse(self.worker._sampler.isActive() or self.worker._timer.isActive())

    def test_restarted_board_is_noticed(self):
        self.worker.apply(self.plan)
        self.board.restart()
        self.worker._sample()
        self.assertIn("yeniden başladı", self.lost[0])
        self.assertFalse(self.worker._sampler.isActive())
        self.assertEqual(self.closed, [])


class LivePageTests(GuiCase):
    """The page alone: the test plays the worker."""

    def setUp(self) -> None:
        self.live = LivePage()
        self.sent = []
        self.live.drive_requested.connect(lambda index, command: self.sent.append((index, command)))
        self.live.show_connected()
        self.live.show_applied(load_plan(LOOPBACK))
        self.live.show_status(OFF)

    def switch_on(self) -> None:
        self.live.show_status(ON)

    def test_controls_follow_the_board(self):
        self.assertTrue(self.live.enable.isEnabled())
        self.assertFalse(self.live.rows[DAC1].isEnabled())
        self.switch_on()
        self.assertFalse(self.live.enable.isEnabled())
        self.assertTrue(self.live.rows[DAC1].isEnabled())
        self.assertEqual([self.live.rows[i].state() for i in (DAC1, DAC2, GPIO, PWM)],
                         [(0.5,), (0.0,), (False,), (1000.0, 25.0)])
        self.assertEqual(self.sent, [])  # showing the initial values sends nothing

    def test_values_are_converted_to_raw(self):
        self.switch_on()
        self.live.rows[DAC1].number.setValue(1.5)
        self.live.rows[DAC2].number.setValue(50)
        self.live.rows[GPIO].button.click()
        self.live.rows[PWM].duty.setValue(40)
        self.assertEqual(self.sent, [(DAC1, (2048,)), (DAC2, (2048,)), (GPIO, (1,)), (PWM, (1000.0, 40.0))])
        self.assertEqual(self.live.rows[GPIO].button.text(), "high")

    def test_dragging_keeps_one_request_on_its_way(self):
        self.switch_on()
        slider = self.live.rows[DAC1].slider
        for step in range(100, 1001, 10):
            slider.setValue(step)
        self.assertEqual(len(self.sent), 1)
        self.live.show_driven(DAC1, "")
        self.assertEqual(self.sent[1:], [(DAC1, (3822,))])  # 2.8 V, only the newest value
        self.live.show_driven(DAC1, "")
        self.assertEqual(len(self.sent), 2)

    def test_refused_value_returns_to_the_last_accepted_one(self):
        self.switch_on()
        number = self.live.rows[DAC1].number
        number.setValue(1.0)
        self.live.show_driven(DAC1, "")
        number.setValue(2.0)
        self.live.show_driven(DAC1, "kart reddetti")
        self.assertEqual(number.value(), 1.0)
        self.assertEqual(self.live.message.text(), "DAC1_OUT: kart reddetti")
        self.assertEqual(len(self.sent), 2)

    def test_value_outside_the_limits_is_not_sent(self):
        self.switch_on()
        self.live.rows[PWM].frequency.setValue(0.5)  # allowed: 0, or 1 Hz and more
        self.assertEqual(self.sent, [])
        self.assertEqual(self.live.rows[PWM].state(), (1000.0, 25.0))
        self.assertIn("sınır dışı", self.live.message.text())
        self.live.rows[DAC1].number.setValue(9)
        self.assertEqual(self.live.rows[DAC1].number.value(), 2.8)

    def test_safe_request_drops_waiting_values(self):
        self.switch_on()
        number = self.live.rows[DAC1].number
        number.setValue(1.0)
        number.setValue(2.0)
        self.live.stop_driving()
        self.live.show_driven(DAC1, "")
        number.setValue(2.5)  # a disabled field committing its text
        self.assertEqual(len(self.sent), 1)
        self.live.show_status(HeartbeatStatus(0, 3, 0, 0))
        self.assertEqual(number.value(), 0.5)
        self.assertTrue(self.live.message.isHidden())

    def test_board_that_switches_off_by_itself_is_explained(self):
        self.switch_on()
        self.live.show_status(HeartbeatStatus(0, 2, 0, 0))
        self.assertIn("Heartbeat zaman aşımı", self.live.message.text())
        self.assertFalse(self.live.rows[DAC1].isEnabled())

    def test_invalid_profile_is_not_sent(self):
        plans = []
        self.live.apply_requested.connect(plans.append)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "bad.yaml"
            path.write_text("format: 0\n", encoding="utf-8")
            self.live.load_profile(path)
        self.assertEqual(plans, [])
        self.assertIn("signals: missing", self.live.message.text())
        self.assertIn(DAC1, self.live.rows)  # the loaded profile stays

    def test_ecu_profile_builds(self):
        self.live.show_applied(load_plan(ROOT / "profiles" / "vehicle_ecu.yaml"))
        self.assertEqual((len(self.live.rows), len(self.live.values)), (13, 8))
        self.switch_on()
        self.assertEqual(self.live.rows[2].button.text(), "open")
        self.assertEqual(self.sent, [])

    def test_wheel_never_changes_an_output(self):
        self.switch_on()
        row = self.live.rows[DAC1]
        for widget in (row.number, row.slider):
            event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            self.app.sendEvent(widget, event)
            self.assertFalse(event.isAccepted())
        self.assertEqual(self.sent, [])


class WidgetTests(GuiCase):
    def test_comma_is_a_decimal_point(self):
        box = NumberBox(0, 100_000, 3, "x")
        for text in ("1,5", "1.5"):
            self.assertEqual(box.valueFromText(text), 1.5)
            self.assertEqual(box.validate(text, 3)[0], QValidator.State.Acceptable)
        self.assertEqual(box.textFromValue(100_000), "100000")

    def test_format_value(self):
        for value, unit, text in ((1.5, "V", "1.500 V"), (100_000, "Hz", "100000 Hz"), (50.21, "%", "50.2 %"),
                                  (-0.04, "%", "0.0 %"), (-22.3, "%", "-22.3 %")):
            self.assertEqual(format_value(value, unit), text)


class PwmReadingTests(GuiCase):
    def test_frequency_and_duty_have_their_own_graph(self):
        live = LivePage()
        live.show_applied(load_plan(LOOPBACK))
        running = FreqReading(84_000_000, 1, 84_000, 50_400, 5, 1)
        for time, reading in enumerate((running, FreqReading(84_000_000, 0, 0, 0, 5, 1))):
            live.show_samples(time, {PWM_SENSE: reading})
        self.assertEqual(live.values[PWM_SENSE].text(), "Sinyal yok (sürekli high)")
        frequency, duty = (graph.curve.getData()[1] for graph in live.plots[PWM_SENSE].graphs)
        self.assertEqual(frequency[0], 1000)
        self.assertTrue(isnan(frequency[1]))
        self.assertEqual(list(duty), [60, 100])


class LiveWindowTests(WindowCase):
    def load(self) -> LivePage:
        self.connect()
        self.window.live.load_profile(LOOPBACK)
        self.wait(self.window.live.enable.isEnabled)
        return self.window.live

    def switch_on(self, live: LivePage) -> None:
        live.enable.click()
        self.wait(live.rows[DAC1].isEnabled)

    def test_loopback_from_profile_to_safe_state(self):
        live = self.load()
        self.assertEqual(self.window.profile.text(), "Profil: loopback")
        self.assertTrue(self.board.safe)
        self.wait(lambda: live.values[PWM_SENSE].text() == "Sinyal yok (sürekli low)")

        self.switch_on(live)
        self.assertEqual(self.window.outputs.text(), "Çıkışlar AÇIK")
        self.wait(lambda: live.values[PWM_SENSE].text() == "1000 Hz, 25.0 % duty")
        live.rows[DAC1].number.setValue(1.5)
        live.rows[GPIO].button.click()
        self.wait(lambda: live.values[DAC1_SENSE].text() == "1.500 V" and live.values[GPIO_SENSE].text() == "high")

        self.window.safe.click()
        self.assertFalse(live.rows[DAC1].isEnabled())  # at once, without waiting for the board
        self.wait(lambda: live.values[DAC1_SENSE].text() == "0.000 V" and live.enable.isEnabled())
        self.assertTrue(self.board.safe)

    def test_half_typed_value_is_not_sent_by_the_safe_button(self):
        live = self.load()
        self.window.show()
        self.window.screens.setCurrentIndex(1)
        self.switch_on(live)
        self.window.activateWindow()
        number = live.rows[DAC1].number
        number.setFocus()
        self.wait(number.hasFocus)
        number.selectAll()
        QTest.keyClicks(number, "2.5")
        QTest.mouseClick(self.window.safe, Qt.MouseButton.LeftButton)
        self.wait(lambda: self.board.safe and live.enable.isEnabled())
        self.assertEqual(self.board.sent(SET), [])

    def test_typed_value_is_marked_until_enter_sends_it(self):
        live = self.load()
        self.switch_on(live)
        duty = live.rows[PWM].duty
        duty.selectAll()
        QTest.keyClicks(duty, "60")
        self.assertTrue(duty.property("pending"))
        self.assertEqual(self.board.sent(SET_PWM), [])
        QTest.keyClick(duty, Qt.Key.Key_Return)
        self.assertFalse(duty.property("pending"))
        self.wait(lambda: live.values[PWM_SENSE].text() == "1000 Hz, 60.0 % duty")

    def test_pause_holds_the_graph_but_not_the_values(self):
        live = self.load()
        self.switch_on(live)
        plot = live.plots[DAC1_SENSE].graphs[0]
        self.wait(lambda: plot.curve.getData()[0] is not None)
        live.pause.click()
        held = len(plot.curve.getData()[0])
        live.rows[DAC1].number.setValue(2.0)
        self.wait(lambda: live.values[DAC1_SENSE].text() == "2.000 V")
        self.assertEqual(len(plot.curve.getData()[0]), held)
        live.pause.click()
        self.wait(lambda: len(plot.curve.getData()[0]) > held)

    def test_restart_and_lost_link_clear_the_profile(self):
        live = self.load()
        self.board.restart()
        self.wait(lambda: not live.rows)
        self.assertIn("yeniden başladı", live.message.text())
        self.assertEqual(self.window.profile.text(), "Profil: yüklenmedi")
        self.assertTrue(live.load.isEnabled())

        live.load_profile(LOOPBACK)
        self.wait(lambda: bool(live.rows))
        self.board.unplugged = True
        self.wait(lambda: not live.rows)
        self.assertFalse(live.load.isEnabled())
        self.assertIn("Bağlantı ekranından", live.empty.text())


if __name__ == "__main__":
    unittest.main()
