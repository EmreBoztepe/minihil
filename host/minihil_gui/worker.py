"""The only owner of the serial port. Lives in its own thread, so a busy window never delays a heartbeat."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import monotonic

import serial
from PySide6.QtCore import QObject, QTimer, Signal, Slot
from serial.tools import list_ports

from minihil.apply import ApplyError, apply_plan
from minihil.config import Plan
from minihil.device import Device, DeviceError
from minihil.protocol import CHANNEL_REASON_NAMES, DeviceInfo
from minihil.report import RunInfo, write_reports
from minihil.runner import Runner

WATCHDOG_MS = 1000
HEARTBEAT_MS = 250
SAMPLE_MS = 100  # how often the inputs of a loaded profile are read
WATCH_MS = 1000  # how soon a plugged board is noticed

_LINK_ERRORS = (DeviceError, OSError)  # TimeoutError and SerialException are OSErrors
_SAFE_STATE_ERROR = 0x08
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

    A request that gets no usable answer closes the link: the heartbeats stop and the board makes its
    outputs safe. A request the board refuses with an error code is reported, the link stays.
    """

    scanning = Signal()
    scanned = Signal(object)  # Scan
    connected = Signal(object)  # DeviceInfo
    status = Signal(object, int)  # HeartbeatStatus, requests resent since connecting
    applied = Signal(object)  # Plan the board holds now, outputs off
    no_profile = Signal(str)  # why the board holds no known profile
    driven = Signal(int, str)  # channel index, why the board refused the value or empty
    refused = Signal(str)  # why the board refused another request
    sampled = Signal(float, object)  # monotonic time, readings by channel index
    test_started = Signal(int)  # index in TestRun.cases
    test_step = Signal(int, object)  # index, StepResult
    test_done = Signal(int, object)  # index, CaseResult
    tests_finished = Signal(object, str)  # report folder or None, why there is no report
    closed = Signal(str)  # why the link is closed, empty if the user asked for it

    def __init__(self, open_port: Callable[..., serial.Serial] = open_serial,
                 find_ports: Callable[[], Iterable] = list_ports.comports, report_notice: str = "") -> None:
        super().__init__()
        self._open_port = open_port
        self._find_ports = find_ports
        self._report_notice = report_notice
        self._port_name = ""
        self._baud = 0
        self._scan = Scan({})
        self._known: set[str] = set()  # USB ports present at the last look
        self._port: serial.Serial | None = None
        self._device: Device | None = None
        self._timer = QTimer(self)  # a child moves to the worker's thread with it
        self._timer.setInterval(HEARTBEAT_MS)
        self._timer.timeout.connect(self._beat)
        self._plan: Plan | None = None
        self._sampler = QTimer(self)  # runs while a profile is loaded
        self._sampler.setInterval(SAMPLE_MS)
        self._sampler.timeout.connect(self._sample)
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
            self._close(f"Karta bağlanılamadı: {_lost(error)}.")
            return
        self._port_name = port_name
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
            self._close(f"Bağlantı kesildi ama güvenli durum doğrulanamadı: {_lost(error)}. {_WATCHDOG_NOTE}")
        else:
            self._close("")

    @Slot()
    def make_safe(self) -> None:
        if self._device is None:
            return
        try:
            self._device.reset_to_safe()
        except _LINK_ERRORS as error:
            self._close(f"Güvenli durum doğrulanamadı: {_lost(error)}. {_WATCHDOG_NOTE}")
        else:
            self._beat()  # show the new state now

    # ---- Profile and channels ----

    @Slot(object)
    def apply(self, plan: Plan) -> None:
        """Send a profile and read it back. Its outputs stay off until enable()."""
        if self._device is None:
            return
        self._forget_plan()
        try:
            try:
                apply_plan(self._device, plan)
            except (ApplyError, DeviceError) as error:
                if isinstance(error, DeviceError) and error.code is None:
                    raise
                self._device.reset_to_safe()  # the board may still hold and drive the previous profile
                self.no_profile.emit(f"Profil yüklenemedi: {error}")
                self._beat()
                return
        except _LINK_ERRORS as error:
            self._close(f"Profil gönderilirken bağlantı koptu: {_lost(error)}. {_WATCHDOG_NOTE}")
            return
        self._plan = plan
        self.applied.emit(plan)
        self._beat()
        if self._device is not None:
            self._sampler.start()

    @Slot()
    def enable(self) -> None:
        if self._device is None or self._plan is None:
            return
        try:
            self._device.enable_outputs()
        except _LINK_ERRORS as error:
            if _is_refusal(error):
                self.refused.emit(f"Çıkışlar açılamadı: {_refusal(error)}")
            else:
                self._close(f"Çıkışlar açılırken bağlantı koptu: {_lost(error)}. {_WATCHDOG_NOTE}")
                return
        self._beat()

    @Slot(int, object)
    def drive(self, index: int, command: tuple) -> None:
        """Set an output: (raw value,), or (Hz, duty in %) for a PWM where 0 Hz stops the signal."""
        if self._device is None or self._plan is None:
            return
        try:
            if len(command) == 1:
                self._device.set(index, command[0])
            elif command[0]:
                self._device.set_pwm(index, *command)
            else:
                self._device.set(index, 0)  # duty 0: no edges, and the timer keeps its frequency
        except _LINK_ERRORS as error:
            if _is_refusal(error):
                self.driven.emit(index, _refusal(error))
            else:
                self._close(f"Bağlantı koptu: {_lost(error)}. {_WATCHDOG_NOTE}")
        else:
            self.driven.emit(index, "")

    @Slot()
    def _sample(self) -> None:
        if self._device is None or self._plan is None:
            return
        time = monotonic()
        try:
            readings = {channel.index: self._device.read(channel)
                        for channel in self._plan.channels if not channel.is_output}
        except _LINK_ERRORS as error:
            if not _is_refusal(error):
                self._close(f"Bağlantı koptu: {_lost(error)}. {_WATCHDOG_NOTE}")
                return
            self._beat()  # a board that restarted has no channels: this finds out
            if self._plan is not None:
                self._sampler.stop()
                self.refused.emit(f"Ölçüm durdu, profili yeniden yükle: {_refusal(error)}")
        else:
            self.sampled.emit(time, readings)

    # ---- Tests ----

    @Slot(object)
    def run_tests(self, run) -> None:
        """Run the cases of a TestRun one after another. Occupies this thread until the end: only run.stop
        is noticed meanwhile. The runner feeds the watchdog and leaves the board safe after every case."""
        if self._device is None:
            self.tests_finished.emit(None, "Kart bağlı değil, testler koşmadı.")
            return
        report, problem = None, "Testler beklenmeyen bir hatayla durdu, rapor yazılmadı."
        self._timer.stop()
        had_plan = self._plan is not None
        self._forget_plan()
        if had_plan:
            self.no_profile.emit("Testler karta kendi profillerini yükledi. Elle sürmek için profili yeniden yükle.")
        try:
            report, problem = self._run_cases(run)
        finally:
            self.tests_finished.emit(report, problem)
            self._timer.start()
            self._beat()

    def _run_cases(self, run) -> tuple[Path | None, str]:
        device, started, retries = self._device, datetime.now().astimezone(), self._device.retries
        results = []
        runner = Runner(device, on_step=lambda step: self.test_step.emit(len(results), step),
                        on_status=lambda status: self.status.emit(status, device.retries), stop=run.stop.is_set)
        for index, case in enumerate(run.cases):
            self.test_started.emit(index)
            result = runner.run(case)
            results.append(result)
            self.test_done.emit(index, result)
            if result.stopped:
                break
        info = RunInfo(run.path, self._port_name, started, runner.info, device.retries - retries, self._report_notice)
        try:
            return write_reports(run.report_dir, info, results), ""
        except OSError as error:
            return None, f"Testler koştu ama rapor yazılamadı: {error}"

    def _forget_plan(self) -> None:
        self._sampler.stop()
        self._plan = None

    @Slot()
    def _beat(self) -> None:
        if self._device is None:
            return
        try:
            status = self._device.heartbeat(WATCHDOG_MS)
        except _LINK_ERRORS as error:
            self._close(f"Bağlantı koptu: {_lost(error)}. {_WATCHDOG_NOTE}")
        else:
            if self._plan is not None and status.safe_state_name == "POWER_ON":
                self._forget_plan()
                self.no_profile.emit("Kart yeniden başladı ve profili unuttu. Beslemeyi kontrol edip profili "
                                     "yeniden yükle.")
            self.status.emit(status, self._device.retries)

    @Slot()
    def shut_down(self) -> None:
        self.close_link()
        self._watcher.stop()  # timers must stop in their own thread

    def _close(self, reason: str) -> None:
        self._timer.stop()
        self._forget_plan()
        port, self._port, self._device = self._port, None, None
        if port is not None:
            _close_port(port)
        self.closed.emit(reason)
        self._watcher.start()


def _is_refusal(error: Exception) -> bool:
    """The board answered with an error code: the link works, only this request failed."""
    return isinstance(error, DeviceError) and error.code is not None


def _refusal(error: DeviceError) -> str:
    if error.code == _SAFE_STATE_ERROR:
        return "çıkışlar kapalı olduğu için kart değeri almadı."
    if CHANNEL_REASON_NAMES.get(error.reason) == "TIMER_CONFLICT":
        return "aynı timer'ı kullanan diğer PWM başka bir frekansta çalışıyor."
    return f"kart reddetti: {error}"


def _lost(error: Exception) -> str:
    """Why an open link failed, instead of the text of the operating system."""
    if isinstance(error, DeviceError):
        return f"karttan anlaşılmayan bir cevap geldi ({error})"
    if isinstance(error, (TimeoutError, serial.SerialTimeoutException)):
        return "kart cevap vermiyor, beslemesini ve UART kablolarını kontrol et"
    return "seri port kayboldu, USB kablosu çekilmiş olabilir"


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
