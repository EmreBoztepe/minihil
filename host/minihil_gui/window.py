"""Main window: status bar with the safe button, screen menu and the screens."""

from PySide6.QtCore import QMetaObject, QSize, Qt, QThread, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QScrollArea
from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

from minihil.config import Plan
from minihil.protocol import DeviceInfo, HeartbeatStatus

from .connection import ConnectionPage, board_text
from .live import LivePage
from .style import AMBER_FILL, GREEN, GREY, NEUTRAL_FILL, RED, STYLE, icon
from .worker import DeviceWorker


_NO_PROFILE = "Profil: yüklenmedi"


class MainWindow(QMainWindow):
    _make_safe = Signal()

    def __init__(self, worker: DeviceWorker | None = None, notice: str = "") -> None:
        super().__init__()
        self.setWindowTitle(f"miniHIL ({notice})" if notice else "miniHIL")
        self._notice = notice  # shown next to the name on every screen
        self.setStyleSheet(STYLE)
        self.resize(1360, 820)
        self._port_name = ""
        self._online = False

        self.connection = ConnectionPage()
        self.live = LivePage()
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
        self.connection.disconnect_requested.connect(self._worker.close_link)
        self._make_safe.connect(self._worker.make_safe)
        self.safe.clicked.connect(self.live.stop_driving)
        self.safe.clicked.connect(self._make_safe)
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
        nav.setFixedWidth(200)
        column = QVBoxLayout(nav, spacing=4)
        column.setContentsMargins(10, 14, 10, 14)
        for text, name, page in (("Bağlantı", "connection", self.connection), ("Profil", "profile", None),
                                 ("Canlı kanallar", "live", self.live), ("Testler", "tests", None)):
            button = QPushButton(icon(name), f" {text}", checkable=True)
            button.setIconSize(QSize(20, 20))
            column.addWidget(button)
            if page is None:
                button.setEnabled(False)
                button.setToolTip("Bu ekran henüz yapılmadı")
                continue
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
        self._set_dot(GREEN)
        self.link.setText(f"{self._port_name}, {board_text(info)}")
        self.safe.setEnabled(True)

    def _on_status(self, status: HeartbeatStatus, retries: int) -> None:
        self.connection.show_status(status, retries)
        self.live.show_status(status)
        self._set_outputs("Çıkışlar kapalı" if status.is_safe else "Çıkışlar AÇIK",
                          NEUTRAL_FILL if status.is_safe else AMBER_FILL)

    def _on_applied(self, plan: Plan) -> None:
        self.live.show_applied(plan)
        self.profile.setText(f"Profil: {plan.profile.profile.id}")

    def _on_no_profile(self, reason: str) -> None:
        self.live.show_no_profile(reason)
        self.profile.setText(_NO_PROFILE)

    def _on_closed(self, reason: str) -> None:
        self.connection.show_closed(reason)
        self.live.show_closed()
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

    def closeEvent(self, event) -> None:
        """Leave the board in the safe state and the port closed."""
        if self._thread.isRunning():
            QMetaObject.invokeMethod(self._worker, "shut_down", Qt.ConnectionType.BlockingQueuedConnection)
            self._thread.quit()
            self._thread.wait()
        super().closeEvent(event)
