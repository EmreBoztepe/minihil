"""The only owner of the serial port. Lives in its own thread, so a busy window never delays a heartbeat."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

import serial
from PySide6.QtCore import QObject, QTimer, Signal, Slot
from serial.tools import list_ports

from minihil.device import Device, DeviceError
from minihil.protocol import DeviceInfo

WATCHDOG_MS = 1000
HEARTBEAT_MS = 250
WATCH_MS = 1000  # how soon a plugged board is noticed

_LINK_ERRORS = (DeviceError, OSError)  # TimeoutError and SerialException are OSErrors
_WATCHDOG_NOTE = "Kart, çıkışlarını en geç 1 saniye içinde kendisi kapatır."


@dataclass(frozen=True)
class Scan:
    """Result of asking every USB serial port for a miniHIL board."""

    boards: dict[str, DeviceInfo | None]  # by port name, None: a board this host cannot use
    silent: tuple[str, ...] = ()  # opened, but no miniHIL board answered
    busy: tuple[str, ...] = ()  # could not be opened


def open_serial(name: str, baud: int, **options) -> serial.Serial:
    """Open a port with DTR and RTS off: some boards on other adapters would reset on them."""
    port = serial.Serial(baudrate=baud, **options)
    port.port = name
    port.dtr = port.rts = False
    port.open()
    return port


class DeviceWorker(QObject):
    """Finds boards, opens the link, keeps the board's watchdog fed and runs requests, one at a time.

    Any failed request closes the link: the heartbeats stop and the board makes its outputs safe.
    """

    scanning = Signal()
    scanned = Signal(object)  # Scan
    connected = Signal(object)  # DeviceInfo
    status = Signal(object, int)  # HeartbeatStatus, requests resent since connecting
    closed = Signal(str)  # why the link is closed, empty if the user asked for it

    def __init__(self, open_port: Callable[..., serial.Serial] = open_serial,
                 find_ports: Callable[[], Iterable] = list_ports.comports) -> None:
        super().__init__()
        self._open_port = open_port
        self._find_ports = find_ports
        self._baud = 0
        self._scan = Scan({})
        self._known: set[str] = set()  # USB ports present at the last look
        self._port: serial.Serial | None = None
        self._device: Device | None = None
        self._timer = QTimer(self)  # a child moves to the worker's thread with it
        self._timer.setInterval(HEARTBEAT_MS)
        self._timer.timeout.connect(self._beat)
        self._watcher = QTimer(self)  # runs while no link is open
        self._watcher.setInterval(WATCH_MS)
        self._watcher.timeout.connect(self._watch)

    # ---- Finding boards ----

    @Slot(int)
    def scan(self, baud: int) -> None:
        """Ask every USB serial port who it is. GET_INFO changes nothing on a miniHIL board."""
        if self._device is not None:
            return
        self._watcher.stop()
        self._baud = baud
        self.scanning.emit()
        ports = self._usb_ports()
        self._known = set(ports)
        boards, silent, busy = {}, [], []
        for name in ports:
            try:
                port = self._open_port(name, baud, write_timeout=1.0)
            except (OSError, ValueError):
                busy.append(name)
                continue
            try:
                boards[name] = Device(port).get_info()
            except DeviceError:
                boards[name] = None  # only a miniHIL board sends a valid frame; connecting tells what is wrong
            except OSError:
                silent.append(name)
            finally:
                _close_port(port)
        self._publish(Scan(boards, tuple(silent), tuple(busy)))
        self._watcher.start()

    @Slot()
    def _watch(self) -> None:
        """Scan again when a USB port appears, forget the boards whose port is gone."""
        ports = set(self._usb_ports())
        if ports - self._known:
            self.scan(self._baud)
        elif ports != self._known:
            self._known = ports
            self._publish(Scan({name: info for name, info in self._scan.boards.items() if name in ports},
                               tuple(name for name in self._scan.silent if name in ports),
                               tuple(name for name in self._scan.busy if name in ports)))

    def _publish(self, scan: Scan) -> None:
        self._scan = scan
        self.scanned.emit(scan)

    def _usb_ports(self) -> list[str]:
        """Built-in ports such as Intel AMT are never asked: the host link always runs over USB."""
        return sorted((port.device for port in self._find_ports() if port.vid is not None),
                      key=lambda name: (len(name), name))

    # ---- Link ----

    @Slot(str, int)
    def open_link(self, port_name: str, baud: int) -> None:
        if self._device is not None:
            return
        self._watcher.stop()
        try:
            self._port = self._open_port(port_name, baud, write_timeout=1.0)
        except (OSError, ValueError) as error:
            self._close(_open_error(port_name, error))
            return
        try:
            self._device = Device(self._port)
            info = self._device.get_info()
        except TimeoutError:
            self._close(f"{port_name} açıldı ama kart cevap vermiyor. Portu, hızı, kabloyu ve kartın "
                        "beslemesini kontrol et.")
            return
        except _LINK_ERRORS as error:
            self._close(f"Karta bağlanılamadı: {error}")
            return
        self.connected.emit(info)
        self._timer.start()
        self._beat()

    @Slot()
    def close_link(self) -> None:
        """Make the outputs safe, switch the watchdog off and close the port."""
        if self._device is None:
            return
        try:
            self._device.reset_to_safe()
            self._device.heartbeat(0)
        except _LINK_ERRORS as error:
            self._close(f"Bağlantı kesildi ama güvenli durum doğrulanamadı: {error}. {_WATCHDOG_NOTE}")
        else:
            self._close("")

    @Slot()
    def make_safe(self) -> None:
        if self._device is None:
            return
        try:
            self._device.reset_to_safe()
        except _LINK_ERRORS as error:
            self._close(f"Güvenli durum doğrulanamadı: {error}. {_WATCHDOG_NOTE}")
        else:
            self._beat()  # show the new state now

    @Slot()
    def _beat(self) -> None:
        if self._device is None:
            return
        try:
            status = self._device.heartbeat(WATCHDOG_MS)
        except _LINK_ERRORS as error:
            self._close(f"Bağlantı koptu: {error}. {_WATCHDOG_NOTE}")
        else:
            self.status.emit(status, self._device.retries)

    @Slot()
    def shut_down(self) -> None:
        self.close_link()
        self._watcher.stop()  # timers must stop in their own thread

    def _close(self, reason: str) -> None:
        self._timer.stop()
        port, self._port, self._device = self._port, None, None
        if port is not None:
            _close_port(port)
        self.closed.emit(reason)
        self._watcher.start()


def _close_port(port: serial.Serial) -> None:
    try:
        port.close()
    except OSError:
        pass  # an unplugged adapter may refuse even this


def _open_error(port_name: str, error: Exception) -> str:
    text = str(error)  # pyserial wraps the Windows error in the text only
    if "PermissionError" in text:
        return f"{port_name} açılamadı: başka bir program kullanıyor."
    if "FileNotFoundError" in text:
        return f"{port_name} bulunamadı. Kartı bağla, listeye kendiliğinden gelir."
    return f"{port_name} açılamadı: {text}"
