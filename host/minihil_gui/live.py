"""Live screen: load a profile, drive its outputs by hand and watch its inputs."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from minihil.config import BoundSignal, ConfigError, Issue, Plan, load_plan
from minihil.config.issues import WARNING
from minihil.protocol import ADC_IN, DAC_OUT, FREQ_IN, GPIO_OUT, HeartbeatStatus

from .connection import SAFE_STATE_TEXTS
from .files import repository_folder
from .issue_text import issue_text, place
from .plots import HISTORY_S, SignalPlot
from .widgets import Card, NumberBox, Page, Slider

_SLIDER_STEPS = 1000
_NO_VALUE = "-"
# Ways into the safe state that the user asked for. Any other one is explained on the screen.
_EXPECTED_SAFE = ("HOST_REQUEST", "CONFIGURED")


def format_value(value: float, unit: str) -> str:
    if unit == "Hz":
        return f"{value:.6g} Hz"
    digits = 3 if unit == "V" else 1
    return f"{round(value, digits) + 0.0:.{digits}f} {unit}"  # + 0.0 turns -0.0 into 0.0


class OutputRow(QWidget):
    """Controls of one output. edited is emitted by the user's changes only."""

    edited = Signal()

    def __init__(self, bound: BoundSignal) -> None:
        super().__init__()
        self.bound = bound
        self.confirmed: tuple = ()  # state the board accepted last
        self.row = QHBoxLayout(self, spacing=12)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.addWidget(QLabel(bound.name, objectName="signal"), 1)

    def state(self) -> tuple:
        raise NotImplementedError

    def show_state(self, state: tuple) -> None:
        raise NotImplementedError

    def initial(self) -> tuple:
        raise NotImplementedError

    def command(self) -> tuple:
        """(raw value,) or (Hz, duty in %) for the worker. Raises ValueError outside the limits."""
        raise NotImplementedError

    def reset(self) -> None:
        """Show the initial value: the board starts there whenever its outputs are enabled."""
        self.confirmed = self.initial()
        self.restore()

    def restore(self) -> None:
        self.blockSignals(True)
        self.show_state(self.confirmed)
        self.blockSignals(False)


class DacRow(OutputRow):
    def __init__(self, bound: BoundSignal) -> None:
        super().__init__(bound)
        scale = bound.scale
        self._low, self._high = ((scale.curve.points[0][0], scale.curve.points[-1][0]) if scale.curve
                                 else scale.limits_v)
        self.slider = Slider(_SLIDER_STEPS, f"{bound.name} kaydırıcı")
        self.slider.setMinimumWidth(110)
        self.number = NumberBox(self._low, self._high, 3, f"{bound.name}, {scale.unit}")
        self.number.setFixedWidth(84)
        self.row.addWidget(self.slider, 1)
        self.row.addWidget(self.number)
        self.row.addWidget(_unit(scale.unit))
        self.slider.valueChanged.connect(self._slid)
        self.number.valueChanged.connect(self._typed)

    def _slid(self, step: int) -> None:
        self.number.setValue(round(self._low + (self._high - self._low) * step / _SLIDER_STEPS, 2))

    def _typed(self, value: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round((value - self._low) / (self._high - self._low) * _SLIDER_STEPS))
        self.slider.blockSignals(False)
        self.edited.emit()

    def state(self) -> tuple:
        return (self.number.value(),)

    def show_state(self, state: tuple) -> None:
        self.number.setValue(state[0])

    def initial(self) -> tuple:
        return (self.bound.signal.initial,)

    def command(self) -> tuple:
        return (self.bound.scale.counts(self.number.value()),)


class GpioRow(OutputRow):
    def __init__(self, bound: BoundSignal) -> None:
        super().__init__(bound)
        self.words = ("open", "closed") if bound.signal.front_end else ("low", "high")
        self.button = QPushButton(checkable=True, accessibleName=bound.name)
        self.button.setFixedWidth(100)
        self.row.addWidget(self.button)
        self.button.toggled.connect(self._toggled)
        self._toggled(False)

    def _toggled(self, on: bool) -> None:
        self.button.setText(self.words[on])
        self.edited.emit()

    def state(self) -> tuple:
        return (self.button.isChecked(),)

    def show_state(self, state: tuple) -> None:
        self.button.setChecked(state[0])

    def initial(self) -> tuple:
        return (self.bound.signal.initial == self.words[1],)

    def command(self) -> tuple:
        return (int(self.button.isChecked()),)


class PwmRow(OutputRow):
    def __init__(self, bound: BoundSignal) -> None:
        super().__init__(bound)
        scale = bound.scale
        low, high = (scale.curve.points[0][0], scale.curve.points[-1][0]) if scale.curve else (0, scale.limits_hz[1])
        self.frequency = NumberBox(low, high, 3, f"{bound.name}, {scale.unit}")
        self.frequency.setFixedWidth(100)
        self.duty = NumberBox(0, 100, 2, f"{bound.name} duty, yüzde")
        self.duty.setFixedWidth(64)
        self.row.addWidget(self.frequency)
        self.row.addWidget(_unit(scale.unit))
        self.row.addWidget(self.duty)
        self.row.addWidget(QLabel("% duty"))
        for box in (self.frequency, self.duty):
            box.valueChanged.connect(self.edited)

    def state(self) -> tuple:
        return self.frequency.value(), self.duty.value()

    def show_state(self, state: tuple) -> None:
        self.frequency.setValue(state[0])
        self.duty.setValue(state[1])

    def initial(self) -> tuple:
        return self.bound.signal.initial, self.bound.signal.duty

    def command(self) -> tuple:
        return self.bound.scale.hertz(self.frequency.value()), self.duty.value()


_ROWS = {DAC_OUT: DacRow, GPIO_OUT: GpioRow}


class LivePage(Page):
    apply_requested = Signal(object)  # Plan
    enable_requested = Signal()
    drive_requested = Signal(int, object)  # channel index, OutputRow.command()

    def __init__(self) -> None:
        super().__init__()
        self._online = self._applying = self._driving = self._paused = self._testing = False
        self._plan: Plan | None = None
        self._folder = repository_folder("profiles")
        self.rows: dict[int, OutputRow] = {}
        self.values: dict[int, QLabel] = {}
        self.checks: dict[int, QCheckBox] = {}
        self.plots: dict[int, SignalPlot] = {}
        self._inputs: dict[int, BoundSignal] = {}
        self._sent: dict[int, tuple] = {}  # state on its way to the board, by channel
        self._waiting: set[int] = set()  # channels edited again meanwhile

        self.load = QPushButton("Profil yükle…")
        self.enable = QPushButton("Çıkışları aç")
        self.enable.setProperty("primary", True)
        title = QHBoxLayout(spacing=8)
        title.addWidget(QLabel("Canlı kanallar", objectName="title"))
        title.addStretch()
        title.addWidget(self.load)
        title.addWidget(self.enable)
        self.message = QLabel(objectName="message", wordWrap=True)
        self.notes = QLabel(objectName="warning", wordWrap=True)
        for label in (self.message, self.notes):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.empty = QLabel(objectName="muted", wordWrap=True)
        self._body: QWidget | None = None
        self.box.addLayout(title)
        self.box.addWidget(self.message)
        self.box.addWidget(self.notes)
        self.box.addWidget(self.empty)
        self.box.addStretch()

        self.load.clicked.connect(self._choose)
        self.enable.clicked.connect(self._enable)
        self._say("")
        self._show_plan(None)

    # ---- Profile ----

    def _choose(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "ECU profili seç", str(self._folder), "ECU profili (*.yaml)")
        if name:
            self.load_profile(Path(name))

    def load_profile(self, path: Path) -> None:
        """Check the file and send it. An invalid profile never reaches the board."""
        self._folder = path.parent
        try:
            plan = load_plan(path)
        except ConfigError as error:
            self._say(f"{path.name} kullanılamıyor, karta gönderilmedi:\n" +
                      "\n".join(_issue_line(issue) for issue in error.issues))
            return
        self.send(plan)

    def send(self, plan: Plan) -> None:
        self._say("")
        self._applying = True
        self._stop_sending()
        self._update()
        self.apply_requested.emit(plan)

    def show_applied(self, plan: Plan) -> None:
        self._applying = False
        self._show_plan(plan)

    def show_no_profile(self, reason: str) -> None:
        """The board refused the profile or lost it."""
        self._applying = False
        self._show_plan(None)
        self._say(reason)

    def _show_plan(self, plan: Plan | None) -> None:
        self._plan = plan
        self._driving = False
        self._stop_sending()
        for items in (self.rows, self.values, self.checks, self.plots, self._inputs):
            items.clear()
        if self._body is not None:
            self.box.removeWidget(self._body)
            self._body.hide()
            self._body.deleteLater()
            self._body = None
        warnings = [f"Uyarı: {_issue_line(note)}" for note in plan.notes if note.severity == WARNING] if plan else []
        self.notes.setText("\n".join(warnings))
        self.notes.setVisible(bool(warnings))
        if plan:
            self._body = self._build(plan)
            self.box.insertWidget(self.box.count() - 1, self._body)
        self._update()

    def _build(self, plan: Plan) -> QWidget:
        outputs, inputs = Card("Çıkışlar"), Card("Girişler")
        table = QGridLayout(horizontalSpacing=12, verticalSpacing=8)
        table.setColumnStretch(0, 1)
        table.setColumnStretch(1, 1)
        for column, text in enumerate(("Sinyal", "Ölçülen", "Grafik")):
            table.addWidget(QLabel(text, objectName="columnTitle"), 0, column)
        graphs = Card()
        self.pause = QPushButton("Duraklat")
        self.pause.clicked.connect(self._toggle_pause)
        self._paused = False
        head = QHBoxLayout()
        head.addWidget(QLabel(f"Grafik, son {HISTORY_S} saniye", objectName="cardTitle"))
        head.addStretch()
        head.addWidget(self.pause)
        graphs.box.addLayout(head)

        plotted = set()  # types with a graph from the start: one voltage and one frequency
        for bound in plan.signals:
            index, kind = bound.channel.index, bound.channel.type
            if bound.channel.is_output:
                row = self.rows[index] = _ROWS.get(kind, PwmRow)(bound)
                row.reset()
                row.edited.connect(lambda i=index: self._edited(i))
                outputs.box.addWidget(row)
                continue
            self._inputs[index] = bound
            value = self.values[index] = QLabel(_NO_VALUE, objectName="value")
            check = self.checks[index] = QCheckBox(accessibleName=f"{bound.name} grafikte")
            plot = self.plots[index] = SignalPlot(bound, bound.scale.unit if bound.scale else "")
            shown = kind in (ADC_IN, FREQ_IN) and kind not in plotted
            plotted.add(kind)
            check.setChecked(shown)
            plot.setVisible(shown)
            check.toggled.connect(plot.setVisible)
            line = table.rowCount()
            table.addWidget(QLabel(bound.name, objectName="signal"), line, 0)
            table.addWidget(value, line, 1)
            table.addWidget(check, line, 2, Qt.AlignmentFlag.AlignCenter)
            graphs.box.addWidget(plot)
        outputs.box.addWidget(QLabel("Yazdığın değer Enter'a basınca gönderilir, o ana kadar kutu sarı "
                                     "kalır. Sınır dışı değer gönderilmez." if self.rows else "Bu profilde çıkış yok.",
                                     objectName="muted", wordWrap=True))
        inputs.box.addLayout(table)
        graphs.box.addStretch()

        left = QVBoxLayout(spacing=16)
        left.addWidget(outputs)
        left.addWidget(inputs)
        left.addStretch()
        body = QWidget()
        columns = QHBoxLayout(body, spacing=16)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.addLayout(left, 2)
        columns.addWidget(graphs, 3)
        graphs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        return body

    # ---- Outputs ----

    def _enable(self) -> None:
        self._say("")
        self.enable.setEnabled(False)
        self.enable_requested.emit()

    def _edited(self, index: int) -> None:
        if not self._driving:  # a field that is being disabled still commits a half-typed value
            self.rows[index].restore()
            return
        self._say("")
        if index in self._sent:
            self._waiting.add(index)  # only the newest value follows: a dragged slider must not fill the queue
        else:
            self._send(index)

    def _send(self, index: int) -> None:
        row = self.rows[index]
        try:
            command = row.command()
        except ValueError as error:
            row.restore()
            self._say(f"{row.bound.name}: sınır dışı değer karta gönderilmedi ({error}).")
            return
        self._sent[index] = row.state()
        self.drive_requested.emit(index, command)

    def show_driven(self, index: int, error: str) -> None:
        """Answer of the board to drive_requested, empty if it took the value."""
        state = self._sent.pop(index, None)
        if state is None:
            return  # sent before the outputs were made safe
        row = self.rows[index]
        waiting = index in self._waiting
        self._waiting.discard(index)
        if error:
            row.restore()
            self._say(f"{row.bound.name}: {error}")
            return
        row.confirmed = state
        if waiting:
            self._send(index)

    def stop_driving(self) -> None:
        """The user asked for the safe state: nothing more goes out, not even a value already waiting."""
        self._stop_sending()
        self._driving = False
        self._update()

    def _stop_sending(self) -> None:
        self._sent.clear()
        self._waiting.clear()

    # ---- Board state ----

    def show_connected(self) -> None:
        self._online = True
        self._say("")
        self._update()

    def show_closed(self) -> None:
        self._online = self._applying = False
        self._show_plan(None)

    def show_status(self, status: HeartbeatStatus) -> None:
        driving = self._plan is not None and not status.is_safe
        if self._driving and not driving:
            self._stop_sending()
            if status.safe_state_name not in _EXPECTED_SAFE:
                reason = SAFE_STATE_TEXTS.get(status.safe_state_name, status.safe_state_name)
                self._say(f"Kart çıkışlarını kendisi kapattı. Neden: {reason}.")
        if driving != self._driving:
            for row in self.rows.values():
                row.reset()
        self._driving = driving
        self._update()

    def show_samples(self, time: float, readings: dict) -> None:
        for index, reading in readings.items():
            bound = self._inputs.get(index)
            if bound is None:
                continue  # read before the profile was replaced
            text, numbers = _measured(bound, reading)
            self.values[index].setText(text)
            self.plots[index].add(time, numbers)
            if not self._paused and self.checks[index].isChecked():
                self.plots[index].redraw()

    def _toggle_pause(self) -> None:
        """Hold the graphs still. Measuring goes on, so nothing is missing afterwards."""
        self._paused = not self._paused
        self.pause.setText("Sürdür" if self._paused else "Duraklat")

    def show_refused(self, text: str) -> None:
        self._say(text)
        self._update()

    def show_testing(self, testing: bool) -> None:
        """A test run owns the board: nothing can be loaded or driven by hand meanwhile."""
        self._testing = testing
        self._update()

    def _update(self) -> None:
        self.load.setEnabled(self._online and not self._applying and not self._testing)
        self.enable.setEnabled(self._plan is not None and bool(self.rows) and not self._driving
                               and not self._applying)
        for row in self.rows.values():
            row.setEnabled(self._driving and not self._applying)
        self.empty.setVisible(self._plan is None)
        self.empty.setText("Testler koşuyor, bitince profil yükleyebilirsin." if self._testing else
                           "Profil karta gönderiliyor…" if self._applying else
                           "Bir ECU profili yükle. Karta gönderilir, çıkışlar sen açana kadar kapalı kalır."
                           if self._online else "Önce Bağlantı ekranından karta bağlan.")

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))


def _issue_line(issue: Issue) -> str:
    name = place(issue)[1]
    return f"{name}: {issue_text(issue)}" if name else issue_text(issue)


def _measured(bound: BoundSignal, reading) -> tuple[str, tuple[float | None, ...]]:
    """Text to show and one number for each graph of the signal, None where there is nothing to plot."""
    kind = bound.channel.type
    if kind == ADC_IN:
        value = bound.scale.value(reading.mean)
        return format_value(value, bound.scale.unit), (value,)
    if kind == FREQ_IN:
        if not reading.has_signal:
            level = "high" if reading.level else "low"
            return f"Sinyal yok (sürekli {level})", (None, 100.0 if reading.level else 0.0)
        value = bound.scale.value(reading.frequency_hz)
        return f"{format_value(value, bound.scale.unit)}, {reading.duty_percent:.1f} % duty", (value, reading.duty_percent)
    return ("high" if reading else "low"), (float(bool(reading)),)


def _unit(text: str) -> QLabel:
    label = QLabel(text)
    label.setMinimumWidth(24)
    return label
