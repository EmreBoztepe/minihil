import os
from time import monotonic
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    raise unittest.SkipTest("PySide6 is not installed: pip install ./host[gui]") from None

from serial import SerialException

from minihil.protocol import ENABLE_OUTPUTS, GET_INFO, HEARTBEAT, RESET_TO_SAFE
from minihil_gui.connection import ConnectionPage, format_uptime
from minihil_gui.window import MainWindow
from minihil_gui.worker import DeviceWorker, Scan
from test_runner import LoopbackFirmware

WATCHDOG_ON, WATCHDOG_OFF = b"\xE8\x03", b"\0\0"


class Board(LoopbackFirmware):
    """Simulated board on a port that can also be closed, go silent or be unplugged."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.silent = self.unplugged = self.closed = False

    @property
    def dead(self) -> bool:
        return self.silent

    def write(self, data: bytes) -> int:
        if self.unplugged:
            raise SerialException("WriteFile failed")
        return super().write(data)

    def close(self) -> None:
        self.closed = True


def port(device: str, vid: int | None = 0x067B) -> SimpleNamespace:
    return SimpleNamespace(device=device, vid=vid)


class GuiCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])


class WorkerTests(GuiCase):
    """The worker without its thread: slots run directly, the timer never fires."""

    def setUp(self) -> None:
        self.board = Board()
        self.opened, self.infos, self.states, self.reasons = [], [], [], []
        self.worker = DeviceWorker(self.open_port, lambda: [])
        self.worker.connected.connect(self.infos.append)
        self.worker.status.connect(lambda status, retries: self.states.append((status.safe_state_name, retries)))
        self.worker.closed.connect(self.reasons.append)

    def open_port(self, name: str, baud: int, **options) -> Board:
        self.opened.append((name, baud))
        return self.board

    def test_connects_and_starts_the_heartbeat(self):
        self.worker.open_link("COM7", 921600)
        self.assertEqual(self.opened, [("COM7", 921600)])
        self.assertEqual(self.infos[0].board_name, "stm32f407_disco")
        self.assertEqual(self.states, [("POWER_ON", 0)])
        self.assertEqual(self.board.sent(HEARTBEAT), [WATCHDOG_ON])
        self.assertTrue(self.worker._timer.isActive())
        # Connecting only looks at the board, it changes no output.
        self.assertEqual(self.board.sent(RESET_TO_SAFE) + self.board.sent(ENABLE_OUTPUTS), [])

    def test_second_connect_is_ignored(self):
        self.worker.open_link("COM7", 921600)
        self.worker.open_link("COM8", 921600)
        self.assertEqual(len(self.opened), 1)

    def test_disconnect_leaves_the_board_safe_with_the_watchdog_off(self):
        self.worker.open_link("COM7", 921600)
        self.board.safe = False
        self.worker.close_link()
        self.assertTrue(self.board.safe)
        self.assertEqual(self.board.sent(HEARTBEAT)[-1], WATCHDOG_OFF)
        self.assertEqual(self.reasons, [""])
        self.assert_closed()

    def test_make_safe_reports_the_new_state(self):
        self.worker.open_link("COM7", 921600)
        self.board.safe = False
        self.worker.make_safe()
        self.assertTrue(self.board.safe)
        self.assertEqual(self.states[-1], ("HOST_REQUEST", 0))
        self.assertFalse(self.board.closed)

    def test_failed_requests_close_the_link(self):
        for action, message in (("_beat", "Bağlantı koptu"), ("make_safe", "Güvenli durum doğrulanamadı"),
                                ("close_link", "güvenli durum doğrulanamadı")):
            for fault in ("silent", "unplugged"):
                with self.subTest(action=action, fault=fault):
                    self.setUp()
                    self.worker.open_link("COM7", 921600)
                    setattr(self.board, fault, True)
                    getattr(self.worker, action)()
                    self.assertEqual(len(self.reasons), 1)
                    self.assertIn(message, self.reasons[0])
                    self.assertIn("kendisi kapatır", self.reasons[0])
                    self.assert_closed()

    def test_board_that_cannot_be_used(self):
        self.board.silent = True
        self.worker.open_link("COM3", 921600)
        self.assertIn("kart cevap vermiyor", self.reasons[-1])
        self.assert_closed()

        self.board = Board()
        self.board.info = b"\x02" + self.board.info[1:]
        self.worker.open_link("COM7", 921600)
        self.assertIn("protocol v2", self.reasons[-1])
        self.assertEqual(len(self.board.sent(GET_INFO)), 1)
        self.assertEqual(self.infos, [])
        self.assert_closed()

    def test_port_that_cannot_be_opened(self):
        for cause, message in (("PermissionError(13, 'Access is denied.')", "başka bir program kullanıyor"),
                               ("FileNotFoundError(2, 'not found')", "bulunamadı"), ("other", "açılamadı: .*other")):
            def refuse(name, baud, **options):
                raise SerialException(f"could not open port 'COM7': {cause}")
            with self.subTest(cause=cause):
                self.reasons.clear()
                worker = DeviceWorker(refuse, lambda: [])
                worker.closed.connect(self.reasons.append)
                worker.open_link("COM7", 921600)
                self.assertRegex(self.reasons[0], message)

    def assert_closed(self) -> None:
        self.assertTrue(self.board.closed)
        self.assertFalse(self.worker._timer.isActive())
        count = len(self.board.requests)
        self.worker._beat()
        self.worker.make_safe()
        self.assertEqual(len(self.board.requests), count)


class ScanTests(GuiCase):
    def setUp(self) -> None:
        self.ports: dict[str, Board | None] = {}  # None: another program holds the port
        self.present = []
        self.opened, self.scans = [], []
        self.worker = DeviceWorker(self.open_port, lambda: self.present)
        self.worker.scanned.connect(self.scans.append)
        self.addCleanup(self.worker._watcher.stop)

    def open_port(self, name: str, baud: int, **options) -> Board:
        self.opened.append(name)
        if self.ports[name] is None:
            raise SerialException("could not open port: PermissionError(13)")
        return self.ports[name]

    def plug(self, name: str, board: Board | None) -> None:
        self.ports[name] = board
        self.present.append(port(name))

    def test_lists_only_ports_where_a_board_answers(self):
        silent, old = Board(), Board()
        silent.silent = True
        old.info = b"\x02" + old.info[1:]
        self.present.append(port("COM3", vid=None))  # built in, not USB
        for name, board in (("COM10", Board()), ("COM7", Board()), ("COM4", silent), ("COM5", None), ("COM6", old)):
            self.plug(name, board)
        self.worker.scan(921600)
        scan = self.scans[0]
        self.assertEqual(list(scan.boards), ["COM6", "COM7", "COM10"])
        self.assertIsNone(scan.boards["COM6"])
        self.assertEqual(scan.boards["COM7"].board_name, "stm32f407_disco")
        self.assertEqual((scan.silent, scan.busy), (("COM4",), ("COM5",)))
        self.assertNotIn("COM3", self.opened)
        self.assertTrue(all(board.closed for board in self.ports.values() if board))
        # Asking changes nothing on a board.
        self.assertEqual([r.msg_type for r in self.ports["COM7"].requests], [GET_INFO])

    def test_watch_scans_new_ports_only_and_forgets_removed_ones(self):
        self.worker.scan(921600)
        self.plug("COM7", Board())
        self.worker._watch()
        self.assertEqual(list(self.scans[-1].boards), ["COM7"])
        self.worker._watch()
        self.assertEqual((len(self.scans), self.opened), (2, ["COM7"]))  # nothing changed, nothing sent
        self.present.clear()
        self.worker._watch()
        self.assertEqual(self.scans[-1], Scan({}))
        self.assertEqual(self.opened, ["COM7"])

    def test_no_scan_while_connected(self):
        self.plug("COM7", Board())
        self.worker.scan(921600)
        self.worker.open_link("COM7", 921600)
        self.assertFalse(self.worker._watcher.isActive())
        self.worker.scan(921600)
        self.assertEqual(len(self.scans), 1)
        self.worker.close_link()
        self.assertTrue(self.worker._watcher.isActive())


class ConnectionPageTests(GuiCase):
    def test_selection_survives_a_scan(self):
        page = ConnectionPage()
        page.show_scan(Scan({"COM7": None, "COM10": None}))
        page.port.setCurrentIndex(1)
        page.show_scan(Scan({"COM9": None, "COM10": None}))
        self.assertEqual(page.port.currentData(), "COM10")

    def test_connect_needs_a_board_and_a_finished_scan(self):
        page = ConnectionPage()
        self.assertFalse(page.toggle.isEnabled())
        page.show_scan(Scan({"COM7": None}))
        self.assertTrue(page.toggle.isEnabled())
        page.show_scanning()
        self.assertFalse(page.toggle.isEnabled() or page.refresh.isEnabled())
        page.show_scan(Scan({"COM7": None}))
        self.assertTrue(page.toggle.isEnabled() and page.refresh.isEnabled())

    def test_baud_rate_is_chosen_from_a_list_and_scans_again(self):
        page = ConnectionPage()
        rates = []
        page.scan_requested.connect(rates.append)
        self.assertFalse(page.baud.isEditable())
        self.assertEqual(page.baud.currentData(), 921600)
        page.baud.setCurrentText("115200")
        self.assertEqual(rates, [115200])
        page.show_scan(Scan({"COM7": None}))
        links = []
        page.connect_requested.connect(lambda name, baud: links.append((name, baud)))
        page.toggle.click()
        self.assertEqual(links, [("COM7", 115200)])

    def test_explains_an_empty_list(self):
        page = ConnectionPage()
        self.assertIn("kendiliğinden gelir", page.hint.text())
        page.show_scan(Scan({}, ("COM4",), ("COM5",)))
        self.assertRegex(page.hint.text(), "COM4 portunda .* cevap vermedi.*COM5 açılamadı")

    def test_scan_result_does_not_unlock_a_busy_page(self):
        page = ConnectionPage()
        page.show_scan(Scan({"COM7": None}))
        page.toggle.click()
        page.show_scan(Scan({"COM7": None}))
        self.assertFalse(page.toggle.isEnabled() or page.refresh.isEnabled())

    def test_uptime(self):
        for ms, text in ((5_900, "5 sn"), (65_000, "1 dk 5 sn"), (11_640_000, "3 sa 14 dk")):
            self.assertEqual(format_uptime(ms), text)


class WindowTests(GuiCase):
    """The whole window with the worker in its real thread."""

    def setUp(self) -> None:
        self.board = Board()
        self.present = [port("COM3", vid=None), port("COM7")]
        self.window = MainWindow(DeviceWorker(lambda name, baud, **options: self.board, lambda: self.present))
        self.addCleanup(self.window.close)
        self.page = self.window.connection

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

    def test_connect_make_safe_disconnect(self):
        self.assertFalse(self.window.safe.isEnabled())
        self.connect()
        self.assertEqual(self.window.link.text(), "COM7, stm32f407_disco")
        self.assertIn("freq_in", self.page.types.text())
        self.assertEqual(self.page.safe_state.text(), "Kart açılışı")
        self.assertFalse(self.page.port.isEnabled())

        self.board.safe = False
        self.wait(lambda: self.window.outputs.text() == "Çıkışlar AÇIK")  # needs a heartbeat of the timer
        self.window.safe.click()
        self.wait(lambda: self.window.outputs.text() == "Çıkışlar kapalı")
        self.assertEqual(self.page.safe_state.text(), "Host isteği")

        self.page.toggle.click()
        self.wait(lambda: self.page.toggle.text() == "Bağlan")
        self.assertEqual(self.window.link.text(), "Bağlı değil")
        self.assertEqual(self.page.board.text(), "-")
        self.assertTrue(self.page.port.isEnabled() and self.board.closed)

    def test_lost_link_is_shown_and_can_be_reopened(self):
        self.connect()
        self.board.unplugged = True
        self.wait(lambda: not self.window.safe.isEnabled())
        self.assertEqual(self.window.link.text(), "COM7 bağlantısı koptu")
        self.assertEqual(self.window.outputs.text(), "Çıkış durumu bilinmiyor")
        self.assertFalse(self.page.message.isHidden())
        self.assertIn("Kesildi", self.page.heartbeat.text())
        self.assertEqual(self.page.board.text(), "stm32f407_disco")

        self.present.pop()
        self.wait(lambda: self.page.port.count() == 0)
        self.board = Board()
        self.present.append(port("COM7"))
        self.wait(lambda: self.page.port.count() == 1)
        self.connect()
        self.assertTrue(self.page.message.isHidden())

    def test_closing_the_window_makes_the_board_safe(self):
        self.connect()
        self.board.safe = False
        self.window.close()
        self.assertTrue(self.board.safe and self.board.closed)
        self.assertEqual(self.board.sent(HEARTBEAT)[-1], WATCHDOG_OFF)


if __name__ == "__main__":
    unittest.main()
