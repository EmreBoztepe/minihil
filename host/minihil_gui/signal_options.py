"""Settings of the selected signal that are not in the table: its pin, its circuit and its conversion."""

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QTableWidgetItem, QVBoxLayout, QWidget

from minihil.config.hardware import Hardware
from minihil.protocol import FREQ_MAX_PERIODS, FREQ_MAX_TIMEOUT_MS, FREQ_MIN_TIMEOUT_MS

from .expectation import is_number, plain
from .issue_text import onboard_text
from .pins import function_text
from .signal_kinds import KINDS, default, gain_of, limits_of, unit_of
from .widgets import ComboBox, NumberBox, Table, tool_button

_LIMIT = 1e9
_DRIVES = [("İtmeli-çekmeli", "push_pull"), ("Açık drenaj", "open_drain")]
_PULLS = [("yok", "none"), ("yukarı (pull-up)", "up"), ("aşağı (pull-down)", "down")]
_FIELDS = {"pwm_out": ("duty", "drive"), "gpio_out": ("drive",), "adc_in": ("samples",), "gpio_in": ("pull",),
           "freq_in": ("pull", "periods", "timeout_ms")}
SWITCH_TEXTS = {"gnd": "kart pini high olunca ECU girişi GND'ye bağlanır",
                "vbat": "kart pini high olunca ECU girişi VBAT'a bağlanır"}


class SignalOptions(QWidget):
    changed = Signal(str, object)  # field and its new value

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(86)
        self.pin = _Line("Pin")
        self.circuit = _Line("")
        self.fields: dict[str, NumberBox | ComboBox] = {
            "duty": self._number("Duty", 0, 100, 2, " %"),
            "drive": self._choice("Sürüş", _DRIVES),
            "samples": self._number("Ortalaması alınan örnek", 1, 255, 0),
            "pull": self._choice("İç direnç", _PULLS),
            "periods": self._number("Ölçülen periyot", 1, FREQ_MAX_PERIODS, 0),
            "timeout_ms": self._number("Sinyal yok denene kadar", FREQ_MIN_TIMEOUT_MS, FREQ_MAX_TIMEOUT_MS, 0, " ms"),
        }
        self._labels = {key: QLabel(box.accessibleName(), objectName="muted") for key, box in self.fields.items()}
        fields = QHBoxLayout(spacing=6)
        for key, box in self.fields.items():
            fields.addWidget(self._labels[key])
            fields.addWidget(box)
        fields.addStretch()
        left = QVBoxLayout(spacing=4)
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(self.pin)
        left.addWidget(self.circuit)
        left.addLayout(fields)
        left.addStretch()
        self.points = PointsEditor()
        self.points.changed.connect(lambda points: self.changed.emit("points", points))
        row = QHBoxLayout(self, spacing=24)
        row.setContentsMargins(0, 0, 0, 0)
        row.addLayout(left)
        row.addWidget(self.points)
        row.addStretch()

    def _number(self, name: str, low: float, high: float, decimals: int, suffix: str = "") -> NumberBox:
        box = NumberBox(low, high, decimals, name)
        box.setSuffix(suffix)
        box.setFixedWidth(84)
        box.valueChanged.connect(lambda value: self.changed.emit(self._key(box), plain(value)))
        return box

    def _choice(self, name: str, items: list[tuple[str, str]]) -> ComboBox:
        box = ComboBox(name)
        box.setFixedWidth(150)
        box.show_items(items, None)
        box.activated.connect(lambda: self.changed.emit(self._key(box), box.currentData()))
        return box

    def _key(self, box: QWidget) -> str:
        return next(key for key, other in self.fields.items() if other is box)

    def show_signal(self, kind: str, fields: dict[str, Any], front_ends: dict[str, Any],
                    hardware: Hardware | None) -> None:
        """kind is empty if no signal is selected or its type is unknown."""
        self.pin.setVisible(bool(kind))
        shown = _FIELDS.get(kind, ())
        for key, box in self.fields.items():
            self._labels[key].setVisible(key in shown)
            box.setVisible(key in shown)
            if key not in shown:
                continue
            value = fields.get(key, default(kind, key))
            box.blockSignals(True)
            if isinstance(box, NumberBox):
                box.setValue(value if is_number(value) else 0)
            else:
                box.show_items(_DRIVES if key == "drive" else _PULLS, value)
            box.blockSignals(False)
        title, text = _circuit(kind, fields, front_ends, hardware) if kind else ("", "")
        self.circuit.show_text(text, title)
        if kind:
            self.pin.show_text(_pin_text(str(fields.get("pin")), kind, hardware))
        if kind and KINDS[kind].base_unit:
            self.points.show_points(fields.get("points"), unit_of(fields), KINDS[kind].base_unit)
        else:
            self.points.hide()


class _Line(QWidget):
    """A grey title and a text."""

    def __init__(self, title: str) -> None:
        super().__init__()
        row = QHBoxLayout(self, spacing=8)
        row.setContentsMargins(0, 0, 0, 0)
        self._title, self._text = QLabel(title, objectName="muted"), QLabel(textFormat=Qt.TextFormat.PlainText)
        self._title.setMinimumWidth(96)
        row.addWidget(self._title)
        row.addWidget(self._text)
        row.addStretch()

    def text(self) -> str:
        return self._text.text()

    def show_text(self, text: str, title: str = "") -> None:
        if title:
            self._title.setText(title)
        self._text.setText(text)
        self.setVisible(bool(text))


def _pin_text(name: str, kind: str, hardware: Hardware | None) -> str:
    pin = hardware.pins.get(name) if hardware else None
    if pin is None:
        return f"{name}: bu kartta yok" if hardware else "donanım dosyası okunamadı"
    header = f"konnektör {pin.header}" if pin.header else "konnektöre çıkmıyor"
    note = f". {onboard_text(pin.onboard).capitalize()}" if pin.level in ("warn", "avoid") else ""
    return f"{name}: {', '.join(filter(None, (function_text(pin, kind), header)))}{note}"


def _circuit(kind: str, fields: dict[str, Any], front_ends: dict[str, Any],
             hardware: Hardware | None) -> tuple[str, str]:
    """What the circuit between the pin and the ECU makes of the signal."""
    name = fields.get("front_end")
    front_end = front_ends.get(name) if isinstance(front_ends.get(name), dict) else {}
    gain = f"{gain_of(fields, front_ends):g}"
    if kind not in ("dac_out", "adc_in"):
        if "switch" in front_end:
            return "Ön devre", f"{name}: {SWITCH_TEXTS.get(front_end['switch'], '')}"
        return "Ön devre", f"{name}: kart voltajı = ECU voltajı ÷ {gain}" if "gain" in front_end else ""
    limits = limits_of(fields, front_ends, hardware)
    points = fields.get("points")
    if kind == "dac_out" and isinstance(points, list):
        volts = [point[1] for point in points if isinstance(point, list) and len(point) == 2 and is_number(point[1])]
        limits = (min(volts), max(volts)) if volts else limits
    if limits is None:
        return "", ""
    note = f" ({name}: kart voltajı × {gain})" if "gain" in front_end else ""
    return "ECU'da voltaj", f"{limits[0]:g} … {limits[1]:g} V{' ölçülebilir' * (kind == 'adc_in')}{note}"


class PointsEditor(QWidget):
    """Conversion of a unit: values in the unit and the volts or Hz they stand for."""

    changed = Signal(object)  # list of points

    def __init__(self) -> None:
        super().__init__()
        self._points: list[list[int | float]] = []
        self.none = QLabel()
        self.table = Table(("", " "), (80, None))
        self.table.setObjectName("points")
        self.table.setAccessibleName("Dönüşüm noktaları")
        self.table.setSelectionMode(Table.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setMinimumHeight(0)
        self.table.setFixedSize(190, 84)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.horizontalHeader().setFixedHeight(32)
        self.table.verticalHeader().setMinimumSectionSize(24)
        self.add = tool_button("plus", "Nokta ekle: son iki noktanın arasına")
        self.remove = tool_button("minus", "Son noktadan önceki noktayı sil")
        self.add.clicked.connect(self._add)
        self.remove.clicked.connect(self._remove)
        buttons = QVBoxLayout(spacing=2)
        buttons.addWidget(self.add)
        buttons.addWidget(self.remove)
        buttons.addStretch()
        row = QHBoxLayout(self, spacing=6)
        row.setContentsMargins(0, 0, 0, 0)
        for widget in (QLabel("Dönüşüm", objectName="muted"), self.none, self.table):
            row.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(buttons)

    def show_points(self, points: Any, unit: str, base: str) -> None:
        given = isinstance(points, list)
        self._points = [[value if is_number(value) else 0 for value in point] for point in points
                        if isinstance(point, list) and len(point) == 2] if given else []
        self.none.setText(f"Yok, değer doğrudan {base}. Birim sütununa başka bir birim yazınca noktalar eklenir")
        self.none.setVisible(not given)
        for widget in (self.table, self.add, self.remove):
            widget.setVisible(given)
        for column, title in enumerate((unit, "V (ECU)" if base == "V" else base)):
            self.table.setHorizontalHeaderItem(column, QTableWidgetItem(title))
        if self.table.rowCount() != len(self._points):
            self.table.setRowCount(0)
            self.table.setRowCount(len(self._points))
            for row in range(len(self._points)):
                self.table.setRowHeight(row, 24)
                for column in range(2):
                    self.table.setCellWidget(row, column, self._box(row, column))
        for row, point in enumerate(self._points):
            for column, value in enumerate(point):
                box = self.table.cellWidget(row, column)
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)
        self.remove.setEnabled(len(self._points) > 2)
        self.show()

    def _box(self, row: int, column: int) -> NumberBox:
        box = NumberBox(-_LIMIT, _LIMIT, 6, f"Nokta {row + 1}, {'fiziksel değer' if column else 'değer'}")
        box.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        box.valueChanged.connect(lambda value: self._change(row, column, value))
        return box

    def _change(self, row: int, column: int, value: float) -> None:
        points = [list(point) for point in self._points]
        points[row][column] = plain(value)
        self.changed.emit(points)

    def _add(self) -> None:
        points = [list(point) for point in self._points]
        if len(points) < 2:
            points = [[0, 0], [100, 1]]
        else:
            points.insert(-1, [plain(round((a + b) / 2, 6)) for a, b in zip(points[-2], points[-1])])
        self.changed.emit(points)
        self.table.scrollToBottom()

    def _remove(self) -> None:
        self.changed.emit(self._points[:-2] + self._points[-1:])
