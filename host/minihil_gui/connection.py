"""Connection screen: choose the port, see the board and the health of the link."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QPushButton
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from minihil.cli import DEFAULT_BAUDRATE
from minihil.protocol import CHANNEL_TYPE_NAMES, DeviceInfo, HeartbeatStatus

from .style import GREEN, RED
from .worker import HEARTBEAT_MS, Scan

SAFE_STATE_TEXTS = {
    "NONE": "Yok, çıkışlar açık",
    "POWER_ON": "Kart açılışı",
    "HEARTBEAT_TIMEOUT": "Heartbeat zaman aşımı",
    "HOST_REQUEST": "Host isteği",
    "LINK_DISCONNECT": "Bağlantı kopması",
    "CONFIGURED": "Yeni yapılandırma",
}
# A board answers only at the rate of its board.h (BOARD_HOST_UART_BAUD), a USB CDC link ignores it.
BAUD_RATES = (115_200, 230_400, 460_800, 921_600, 1_000_000, 2_000_000)
_EMPTY = "-"


def format_uptime(milliseconds: int) -> str:
    minutes, seconds = divmod(milliseconds // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} sa {minutes} dk"
    return f"{minutes} dk {seconds} sn" if minutes else f"{seconds} sn"


def board_text(info: DeviceInfo) -> str:
    return info.board_name or f"Bilinmeyen kart (0x{info.board_id:04X})"


class ConnectionPage(QWidget):
    connect_requested = Signal(str, int)  # port name, baud rate
    disconnect_requested = Signal()
    scan_requested = Signal(int)  # baud rate

    def __init__(self) -> None:
        super().__init__(objectName="page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._connected = False
        self._scanning = False

        self.port = QComboBox(accessibleName="Kart")
        self.port.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.baud = QComboBox(accessibleName="Hız (baud)")
        for rate in BAUD_RATES:
            self.baud.addItem(str(rate), rate)
        self.baud.setCurrentIndex(BAUD_RATES.index(DEFAULT_BAUDRATE))
        self.baud.setFixedWidth(130)
        self.refresh = QPushButton("Kartı ara")
        self.toggle = QPushButton()
        self.hint = QLabel(objectName="muted", wordWrap=True)
        self.message = QLabel(objectName="message", wordWrap=True)

        row = QHBoxLayout(spacing=12)
        row.addLayout(_labelled("Kart", self.port), 1)
        row.addLayout(_labelled("Hız (baud)", self.baud))
        for button in (self.refresh, self.toggle):
            column = QVBoxLayout()
            column.addStretch()
            column.addWidget(button)
            row.addLayout(column)
        link = _Card()
        link.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        link.box.addLayout(row)
        link.box.addWidget(self.hint)
        link.box.addWidget(self.message)

        self.board, self.firmware, self.protocol, self.max_channels, self.types, self.uid = _values(6)
        board = _Card("Kart")
        board.box.addLayout(_form(("Kart", self.board), ("Firmware", self.firmware), ("Protokol", self.protocol),
                                  ("Kanal sınırı", self.max_channels), ("Kanal tipleri", self.types),
                                  ("Seri kimlik (UID)", self.uid)))
        board.box.addStretch()

        self.heartbeat, self.uptime, self.safe_state, self.retries, self.errors = _values(5)
        health = _Card("Bağlantı durumu")
        health.box.addLayout(_form(("Heartbeat", self.heartbeat), ("Kart çalışma süresi", self.uptime),
                                   ("Güvenli durum nedeni", self.safe_state),
                                   ("Yeniden denenen istek", self.retries),
                                   ("CRC / çerçeve hatası", self.errors)))
        health.box.addWidget(QLabel("Bağlantı 1 saniye kesilirse kart çıkışlarını kendisi kapatır.",
                                    objectName="muted", wordWrap=True))
        health.box.addStretch()

        cards = QHBoxLayout(spacing=16)
        cards.addWidget(board, 1)
        cards.addWidget(health, 1)
        page = QVBoxLayout(self, spacing=16)
        page.setContentsMargins(20, 20, 20, 20)
        page.addWidget(QLabel("Bağlantı", objectName="title"))
        page.addWidget(link)
        page.addLayout(cards)
        page.addStretch()

        self.refresh.clicked.connect(self.request_scan)
        self.toggle.clicked.connect(self._toggle)
        self.port.currentIndexChanged.connect(self._update_controls)
        self.baud.currentIndexChanged.connect(self.request_scan)  # the list belongs to the old rate
        self.show_scan(Scan({}))
        self.show_closed("")

    def request_scan(self) -> None:
        self.scan_requested.emit(self.baud.currentData())

    # ---- States ----

    def show_scanning(self) -> None:
        self._scanning = True
        self.port.setPlaceholderText("Kart aranıyor…")
        self.hint.setText("USB portlarına miniHIL kartı olup olmadığı soruluyor.")
        self._update_controls()

    def show_scan(self, scan: Scan) -> None:
        """List only the ports where a miniHIL board answered, and keep the selection if it is still there."""
        self._scanning = False
        selected = self.port.currentData()
        self.port.clear()
        for name, info in scan.boards.items():
            self.port.addItem(f"{name}, {board_text(info) if info else 'uyumsuz miniHIL kartı'}", name)
        # Qt selects nothing by itself in a list with a placeholder text.
        self.port.setCurrentIndex(max(self.port.findData(selected), 0) if scan.boards else -1)
        self.port.setPlaceholderText("Kart bulunamadı")
        self.hint.setText(_scan_text(scan))
        self._update_controls()

    def show_busy(self, text: str) -> None:
        self._set_controls(False)
        self.toggle.setText(text)
        self.toggle.setEnabled(False)

    def show_connected(self, info: DeviceInfo) -> None:
        self._connected = True
        self._set_controls(False)
        self._set_toggle("Bağlantıyı kes", primary=False)
        self.toggle.setEnabled(True)
        self.toggle.setFocus()  # it lost the focus while disabled
        self.message.hide()
        self.board.setText(board_text(info))
        self.firmware.setText(".".join(map(str, info.firmware_version)))
        self.protocol.setText(f"v{info.protocol_version}")
        self.max_channels.setText("Bilinmiyor" if info.max_channels is None else str(info.max_channels))
        self.types.setText(", ".join(CHANNEL_TYPE_NAMES.get(t, f"0x{t:02X}") for t in info.channel_types) or "Yok")
        self.uid.setText(info.uid.hex().upper())

    def show_status(self, status: HeartbeatStatus, retries: int) -> None:
        self._show_heartbeat("Düzenli", GREEN, f", {HEARTBEAT_MS} ms aralıkla")
        self.uptime.setText(format_uptime(status.uptime_ms))
        self.safe_state.setText(SAFE_STATE_TEXTS.get(status.safe_state_name, status.safe_state_name))
        self.retries.setText(str(retries))
        self.errors.setText(f"{status.rx_crc_errors} / {status.rx_frame_errors}")

    def show_closed(self, reason: str) -> None:
        """No link. After a failure the last values stay, to help find the cause."""
        lost = self._connected and bool(reason)
        answered = not self.toggle.isEnabled()  # the user asked for this, the link was not lost by itself
        self._connected = False
        self._set_controls(True)
        self._set_toggle("Bağlan", primary=True)
        self._update_controls()
        if answered:
            self.toggle.setFocus()
        self.message.setText(reason)
        self.message.setVisible(bool(reason))
        if lost:
            self._show_heartbeat("Kesildi", RED, ", aşağıdaki değerler son okunanlar")
            return
        for value in (self.board, self.firmware, self.protocol, self.max_channels, self.types, self.uid,
                      self.heartbeat, self.uptime, self.safe_state, self.retries, self.errors):
            value.setText(_EMPTY)

    def _show_heartbeat(self, state: str, color: str, detail: str) -> None:
        self.heartbeat.setText(f'<span style="color: {color}; font-weight: 600">{state}</span>{detail}')

    def _set_toggle(self, text: str, primary: bool) -> None:
        self.toggle.setText(text)
        self.toggle.setProperty("primary", primary)
        self.toggle.style().unpolish(self.toggle)  # a style sheet reads the property only when polished
        self.toggle.style().polish(self.toggle)

    def _set_controls(self, enabled: bool) -> None:
        for widget in (self.port, self.baud, self.refresh):
            widget.setEnabled(enabled)

    def _update_controls(self) -> None:
        if self.port.isEnabled():
            self.baud.setEnabled(not self._scanning)
            self.refresh.setEnabled(not self._scanning)
            self.toggle.setEnabled(not self._scanning and self.port.currentIndex() >= 0)

    def _toggle(self) -> None:
        if self._connected:
            self.show_busy("Kesiliyor…")
            self.disconnect_requested.emit()
        else:
            self.message.hide()
            self.show_busy("Bağlanıyor…")
            self.connect_requested.emit(self.port.currentData(), self.baud.currentData())


def _scan_text(scan: Scan) -> str:
    if scan.boards:
        return "Yalnız cevap veren miniHIL kartları listelenir."
    parts = []
    if scan.silent:
        parts.append(f"{', '.join(scan.silent)} portunda miniHIL kartı cevap vermedi. Kartın beslemesini, kabloyu "
                     "ve hızı kontrol edip \"Kartı ara\"ya bas.")
    if scan.busy:
        parts.append(f"{', '.join(scan.busy)} açılamadı, başka bir program kullanıyor olabilir.")
    return " ".join(parts) or "USB-TTL çeviriciyi veya kartın USB kablosunu tak, kart listeye kendiliğinden gelir."


class _Card(QFrame):
    def __init__(self, title: str = "") -> None:
        super().__init__(objectName="card")
        self.box = QVBoxLayout(self, spacing=12)
        self.box.setContentsMargins(16, 16, 16, 16)
        if title:
            self.box.addWidget(QLabel(title, objectName="cardTitle"))


def _labelled(text: str, field: QWidget) -> QVBoxLayout:
    label = QLabel(text)
    label.setBuddy(field)
    column = QVBoxLayout(spacing=4)
    column.addWidget(label)
    column.addWidget(field)
    return column


def _values(count: int) -> list[QLabel]:
    return [QLabel(_EMPTY, wordWrap=True) for _ in range(count)]


def _form(*rows: tuple[str, QLabel]) -> QFormLayout:
    form = QFormLayout(horizontalSpacing=16, verticalSpacing=10)
    for text, value in rows:
        form.addRow(QLabel(text, objectName="muted", minimumWidth=170), value)
    return form
