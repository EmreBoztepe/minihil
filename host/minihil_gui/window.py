"""Main window: status bar with the safe button, screen menu and the screens."""

from pathlib import Path

from PySide6.QtCore import QMetaObject, QSettings, QSize, Qt, QThread, Signal
from PySide6.QtWidgets import QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton
from PySide6.QtWidgets import QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from minihil.config import Plan
from minihil.protocol import DeviceInfo, HeartbeatStatus

from .connection import ConnectionPage, board_text
from .live import LivePage
from .profile_page import ProfilePage
from .style import AMBER_FILL, GREEN, GREY, NEUTRAL_FILL, RED, STYLE, icon
from .tests_page import TestsPage, TestRun
from .worker import DeviceWorker


_NO_PROFILE = "Profil: yüklenmedi"


class MainWindow(QMainWindow):
    _make_safe = Signal()

    def __init__(self, worker: DeviceWorker | None = None, notice: str = "") -> None:
        super().__init__()
        self.setWindowTitle(f"miniHIL ({notice})" if notice else "miniHIL")
        self._notice = notice  # shown next to the name on every screen
        QApplication.styleHints().setColorScheme(Qt.ColorScheme.Light)  # STYLE is unreadable on a dark theme
        self.setStyleSheet(STYLE)
        self.resize(QSize(1480, 860).boundedTo(self.screen().availableSize()))
        self._port_name = ""
        self._settings: QSettings | None = None
        self._online = False

        self.connection = ConnectionPage()
        self.profiles = ProfilePage()
        self.live = LivePage()
        self.tests = TestsPage()
        self._worker = worker or DeviceWorker()
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)

        self.screens = QStackedWidget()
        self._menu = QButtonGroup(self)
        body = QHBoxLayout(spacing=0)
        body.addWidget(self._build_menu())
        body.addWidget(self.screens, 1)
        layout = QVBoxLayout(spacing=0)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._build_header())
        layout.addLayout(body, 1)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)

        # The worker lives in another thread: these calls are queued, the window never waits for the port.
        self.connection.scan_requested.connect(self._worker.scan)
        self.connection.connect_requested.connect(self._remember_port)
        self.connection.connect_requested.connect(self._worker.open_link)
        self.connection.disconnect_requested.connect(self.tests.stop)  # the worker listens only after a run
        self.connection.disconnect_requested.connect(self._worker.close_link)
        self._make_safe.connect(self._worker.make_safe)
        self.safe.clicked.connect(self.tests.stop)
        self.safe.clicked.connect(self.live.stop_driving)
        self.safe.clicked.connect(self._make_safe)
        self.profiles.send_requested.connect(self.live.send)
        self.live.apply_requested.connect(self._worker.apply)
        self.live.enable_requested.connect(self._worker.enable)
        self.live.drive_requested.connect(self._worker.drive)
        self._worker.applied.connect(self._on_applied)
        self._worker.no_profile.connect(self._on_no_profile)
        self._worker.driven.connect(self.live.show_driven)
        self._worker.refused.connect(self.live.show_refused)
        self._worker.sampled.connect(self.live.show_samples)
        self._worker.scanning.connect(self.connection.show_scanning)
        self._worker.scanned.connect(self.connection.show_scan)
        self.tests.run_requested.connect(self._on_run)
        self.tests.run_requested.connect(self._worker.run_tests)
        self._worker.test_started.connect(self._on_test_started)
        self._worker.test_step.connect(self.tests.show_step)
        self._worker.test_done.connect(self.tests.show_test_done)
        self._worker.tests_finished.connect(self._on_tests_finished)
        self._worker.connected.connect(self._on_connected)
        self._worker.status.connect(self._on_status)
        self._worker.closed.connect(self._on_closed)
        self._show_offline("")
        self.connection.toggle.setFocus()
        self._thread.start()
        self.connection.request_scan()

    def _build_header(self) -> QFrame:
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        self.link = QLabel()
        self.profile = QLabel(objectName="muted")
        self.outputs = QLabel(objectName="outputs")
        self.safe = QPushButton("Güvenli duruma al", objectName="safe")
        # A click must not take the focus: the field that loses it would send its half-typed value first.
        self.safe.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        link = QHBoxLayout(spacing=8)
        link.addWidget(self.dot)
        link.addWidget(self.link)

        header = QFrame(objectName="header")
        row = QHBoxLayout(header, spacing=24)
        row.setContentsMargins(20, 10, 20, 10)
        row.addWidget(QLabel("miniHIL", objectName="brand"))
        if self._notice:
            row.addWidget(QLabel(self._notice, objectName="notice"))
        row.addLayout(link)
        row.addWidget(self.profile)
        row.addStretch()
        row.addWidget(self.outputs)
        row.addWidget(self.safe)
        return header

    def _build_menu(self) -> QFrame:
        nav = QFrame(objectName="nav")
        nav.setFixedWidth(168)
        column = QVBoxLayout(nav, spacing=4)
        column.setContentsMargins(0, 8, 0, 8)
        for text, name, page in (("Bağlantı", "connection", self.connection), ("Profil", "profile", self.profiles),
                                 ("Canlı kanallar", "live", self.live), ("Testler", "tests", self.tests)):
            button = QPushButton(icon(name), f" {text}", checkable=True)
            button.setIconSize(QSize(20, 20))
            column.addWidget(button)
            area = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
            area.setWidget(page)
            self._menu.addButton(button, self.screens.addWidget(area))
        self._menu.idClicked.connect(self.screens.setCurrentIndex)
        self._menu.button(0).setChecked(True)
        column.addStretch()
        return nav

    # ---- Link state ----

    def _remember_port(self, port_name: str) -> None:
        self._port_name = port_name

    def _on_connected(self, info: DeviceInfo) -> None:
        self._online = True
        self.connection.show_connected(info)
        self.live.show_connected()
        self.profiles.show_online(True)
        self.tests.show_online(True)
        self._set_dot(GREEN)
        self.link.setText(f"{self._port_name}, {board_text(info)}")
        self.safe.setEnabled(True)

    def _on_status(self, status: HeartbeatStatus, retries: int) -> None:
        self.connection.show_status(status, retries)
        self.live.show_status(status)
        if self.tests.run:
            return  # the tests switch the outputs on and off, faster than this label could follow
        self._set_outputs("Çıkışlar kapalı" if status.is_safe else "Çıkışlar AÇIK",
                          NEUTRAL_FILL if status.is_safe else AMBER_FILL)

    def _on_applied(self, plan: Plan) -> None:
        self.live.show_applied(plan)
        self.profiles.show_applied(plan)
        self.profile.setText(f"Profil: {plan.profile.profile.id}")

    def _on_no_profile(self, reason: str) -> None:
        self.live.show_no_profile(reason)
        self.profiles.show_no_profile(reason)
        self.profile.setText(_NO_PROFILE)

    # ---- Tests ----

    def _on_run(self, run: TestRun) -> None:
        self.live.stop_driving()
        self.live.show_testing(True)
        self.profiles.show_testing(True)
        self._set_outputs("Test koşuyor, çıkışlar sürülüyor", AMBER_FILL)

    def _on_test_started(self, index: int) -> None:
        self.tests.show_test_started(index)
        self.profile.setText(f"Profil: {self.tests.run.cases[index].plan.profile.profile.id} (test)")

    def _on_tests_finished(self, report: Path | None, error: str) -> None:
        self.tests.show_finished(report, error)
        self.live.show_testing(False)
        self.profiles.show_testing(False)
        self.profile.setText(_NO_PROFILE)

    def _on_closed(self, reason: str) -> None:
        self.connection.show_closed(reason)
        self.live.show_closed()
        self.profiles.show_online(False)
        self.tests.show_online(False)
        self._show_offline(reason if self._online else "")
        self._online = False

    def _show_offline(self, lost: str) -> None:
        self._set_dot(RED if lost else GREY)
        self.link.setText(f"{self._port_name} bağlantısı koptu" if lost else "Bağlı değil")
        # Without a link nobody can tell what the outputs do.
        self._set_outputs("Çıkış durumu bilinmiyor", NEUTRAL_FILL)
        self.profile.setText(_NO_PROFILE)
        self.safe.setEnabled(False)

    def _set_dot(self, color: str) -> None:
        self.dot.setStyleSheet(f"background: {color}; border-radius: 5px")

    def _set_outputs(self, text: str, fill: str) -> None:
        self.outputs.setText(text)
        self.outputs.setStyleSheet(f"background: {fill}")

    def remember_sizes(self, settings: QSettings) -> None:
        """Use the panel and column sizes of the last time, and keep them when the window closes."""
        self._settings = settings
        self.profiles.restore_sizes(settings)
        self.tests.restore_sizes(settings)

    def closeEvent(self, event) -> None:
        """Leave the board in the safe state and the port closed."""
        if not (self.profiles.confirm_discard() and self.tests.confirm_discard()):
            event.ignore()
            return
        if self._settings:
            self.profiles.save_sizes(self._settings)
            self.tests.save_sizes(self._settings)
        self.tests.stop()  # otherwise the next call would wait for the end of the run
        if self._thread.isRunning():
            QMetaObject.invokeMethod(self._worker, "shut_down", Qt.ConnectionType.BlockingQueuedConnection)
            self._thread.quit()
            self._thread.wait()
        super().closeEvent(event)
