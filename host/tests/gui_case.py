"""Simulated board and helpers of the GUI tests. Needs PySide6, the tests are skipped without it."""

from collections import defaultdict
import os
from time import monotonic
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    import pyqtgraph  # noqa: F401
    from PySide6.QtWidgets import QApplication
except ImportError:
    raise unittest.SkipTest("PySide6 or pyqtgraph is not installed: pip install ./host[gui]") from None

from serial import SerialException

from minihil.protocol import CONFIG_COMMIT, ERROR, READ, RESET_TO_SAFE
from minihil_gui.window import MainWindow
from minihil_gui.worker import DeviceWorker
from test_runner import LoopbackFirmware

WATCHDOG_ON, WATCHDOG_OFF = b"\xE8\x03", b"\0\0"


class Board(LoopbackFirmware):
    """Simulated loopback board on a port that can also be closed, go silent, be unplugged or restart."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.silent = self.unplugged = self.closed = False
        self._outputs_off()

    @property
    def dead(self) -> bool:
        return self.silent

    def write(self, data: bytes) -> int:
        if self.unplugged:
            raise SerialException("WriteFile failed")
        return super().write(data)

    def close(self) -> None:
        self.closed = True

    def trip(self, reason: int) -> None:
        """Make the outputs safe without being asked, like the watchdog."""
        self._outputs_off()
        self.safe, self.reason = True, reason

    def restart(self) -> None:
        self.channels = []
        self.trip(1)

    def _outputs_off(self) -> None:
        self.levels = defaultdict(int)
        self.pwm = defaultdict(lambda: (1_000_000, 0))

    def _answer(self, msg_type: int, payload: bytes) -> tuple[int, bytes]:
        if msg_type == READ and payload[0] >= len(self.channels):
            return ERROR, bytes([5, payload[0], 1])  # INVALID_ARG, BAD_INDEX
        if msg_type in (RESET_TO_SAFE, CONFIG_COMMIT):
            self._outputs_off()
        if msg_type == CONFIG_COMMIT:
            self.reason = 5
        return super()._answer(msg_type, payload)


def port(device: str, vid: int | None = 0x067B) -> SimpleNamespace:
    return SimpleNamespace(device=device, vid=vid)


class GuiCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])


class WindowCase(GuiCase):
    """The whole window with the worker in its real thread."""

    def setUp(self) -> None:
        self.board = Board()
        self.present = [port("COM3", vid=None), port("COM7")]
        self.window = self.make_window()
        self.addCleanup(self.window.close)
        self.page = self.window.connection

    def make_window(self) -> MainWindow:
        return MainWindow(DeviceWorker(lambda name, baud, **options: self.board, lambda: self.present))

    def wait(self, condition) -> None:
        deadline = monotonic() + 5
        while not condition():
            self.assertLess(monotonic(), deadline, "timed out")
            self.app.processEvents()

    def connect(self) -> None:
        self.wait(self.page.toggle.isEnabled)  # the scan at start finds the board
        self.assertEqual(self.page.port.count(), 1)
        self.page.toggle.click()
        self.assertFalse(self.page.toggle.isEnabled())  # no second request while the first runs
        self.wait(lambda: self.window.safe.isEnabled() and "kapalı" in self.window.outputs.text())
