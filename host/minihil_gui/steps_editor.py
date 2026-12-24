"""Table of the steps of one test, edited in place: add, drag, choose the signal, type the value.

The text of the file stays the only source. An edit changes the text (minihil.config.casetext) and the
table shows what the text says, so the table and the file can never disagree.

Every row is a step of its own to the user. A file may put several signals into one step; such a step is
split as soon as one of its rows is moved or gets settings of its own.
"""

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit
from PySide6.QtWidgets import QPushButton, QTableWidgetItem
from PySide6.QtWidgets import QVBoxLayout, QWidget

from minihil.config import ConfigError
from minihil.config.casetext import CaseText
from minihil.config.testcase import EXPECT, MEASURE, NO_SIGNAL, PHASES, SET, WAIT, Target
from minihil.config.testcase import case_plan, duration_text, parse_duration, profile_names, targets
from minihil.runner import Outcome, StepResult

from .style import GREEN, OUTCOME_COLORS, RED, TEXT_GREY
from .widgets import ComboBox, NumberBox, Table

HANDLE, ACTION, SIGNAL, VALUE, TOLERANCE, MEASURED, RESULT = range(7)
_TITLES = ("Adım", "İşlem", "Kanal", "Değer", "Tolerans", "Ölçülen", "Sonuç")
_WIDTHS = (58, 98, None, 104, 98, 110, 84)
_ACTIONS = {SET: "Output", EXPECT: "Input", MEASURE: "Input", WAIT: "Wait"}
_ACTION_HINTS = {SET: "miniHIL'in seçilen çıkışını sürer", WAIT: "Sonraki adımdan önce bekler",
                 EXPECT: "miniHIL'in seçilen girişini ölçer, beklenen değerde değilse test FAIL olur",
                 MEASURE: "miniHIL'in seçilen girişini ölçüp rapora yazar, sonucu etkilemez"}
_PHASES = {"setup": "Hazırlık", "steps": "Test", "teardown": "Bitiş"}
_PHASE_TITLES = {"setup": "HAZIRLIK", "steps": "TEST ADIMLARI", "teardown": "BİTİŞ (test hata alsa da çalışır)"}
# Forms of an expected number, by the keys that the file uses for them.
_FORMS = {("value", "tolerance"): "Değer ± tolerans", ("value", "tolerance_pct"): "Değer ± yüzde",
          ("min", "max"): "En az – en çok", ("min",): "En az", ("max",): "En çok"}
_NO_SIGNAL_TEXT = "sinyal yok"
_ONLY_MEASURE_TEXT = "yalnız ölç"
_WORD = "word"  # form of a digital value
_ROW_HEIGHT = 42
_LIMIT = 1e9
_PLACE = re.compile(rf"\b({'|'.join(PHASES)})\[(\d+)\]((?:\.[\w-]+)*)")  # in a message of the checks
_SCROLL_EDGE = 24  # px: a drag this near to the edge scrolls


@dataclass
class _Row:
    """One signal of a step, or a whole step without signals."""

    phase: str
    index: int  # of the step in its phase
    key: str = ""  # signal, or signal.duty
    kind: str = ""  # "": the step has errors that only the text can repair
    position: int = 0  # of the row in its phase


class StepsEditor(QWidget):
    edited = Signal(str)  # new text of the file

    def __init__(self) -> None:
        super().__init__()
        self.case: CaseText | None = None
        self.rows: list[_Row | None] = []  # by table row; None: a heading
        self._path = Path()
        self._writable: dict[str, Target] = {}
        self._readable: dict[str, Target] = {}
        self._profile: tuple[Path, str] | None = None  # whose signals these are
        self._selected: tuple[str, int] | None = None  # phase and position of the row
        self._results: list[StepResult] = []
        self._running = False
        self._read_only = False
        self._drop: tuple[str, int] | None = None  # phase and position
        self._refill = QTimer(self, singleShot=True, interval=0)  # never inside a signal of a cell's own widget
        self._refill.timeout.connect(self._fill)

        box = QVBoxLayout(self, spacing=10)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(self._build_tools())
        self.message = QLabel(objectName="message", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.message.hide()
        box.addWidget(self.message)
        self.table = self._build_table()
        box.addWidget(self.table, 1)
        box.addWidget(self._build_options())
        self._build_header()
        self._update()

    # ---- Widgets ----

    def _build_tools(self) -> QHBoxLayout:
        row = QHBoxLayout(spacing=8)
        self.add = {}
        for kind in (SET, EXPECT, WAIT):
            button = self.add[kind] = QPushButton(f"+ {_ACTIONS[kind]}")
            button.setToolTip(f"{_ACTION_HINTS[kind]}. Seçili adımın altına eklenir")
            button.clicked.connect(lambda _=False, kind=kind: self.insert(kind))
            row.addWidget(button)
        row.addStretch()
        self.up = QPushButton("↑", toolTip="Adımı yukarı taşı", accessibleName="Adımı yukarı taşı")
        self.down = QPushButton("↓", toolTip="Adımı aşağı taşı", accessibleName="Adımı aşağı taşı")
        self.remove = QPushButton("Adımı sil")
        self.up.clicked.connect(lambda: self._shift(-1))
        self.down.clicked.connect(lambda: self._shift(1))
        self.remove.clicked.connect(self._remove)
        for button in (self.up, self.down, self.remove):
            row.addWidget(button)
        return row

    def _build_table(self) -> Table:
        table = Table(_TITLES, _WIDTHS)
        table.setObjectName("steps")
        table.setAccessibleName("Test adımları")
        table.itemSelectionChanged.connect(self._select)
        self._line = QFrame(table.viewport(), objectName="dropLine")
        self._line.hide()
        return table

    def _build_options(self) -> QWidget:
        """Settings of the selected step that are not in the table."""
        self.options = QWidget()
        grid = QGridLayout(self.options, horizontalSpacing=12, verticalSpacing=4)
        grid.setContentsMargins(0, 0, 0, 0)
        self.form = ComboBox("Beklenen değerin biçimi")
        self.timeout = NumberBox(0, 1e7, 3, "Zaman aşımı")
        self.timeout.setSuffix(" ms")
        self.timeout.setSpecialValueText("yok")
        self.timeout.setToolTip("Değer tutana kadar en çok bu süre boyunca ölçümü tekrarlar")
        self.place = ComboBox("Adımın bölümü")
        for phase, text in _PHASES.items():
            self.place.addItem(text, phase)
        for column, (text, widget) in enumerate((
                ("Beklenen", self.form), ("Zaman aşımı", self.timeout), ("Bölüm", self.place))):
            grid.addWidget(QLabel(text, objectName="columnTitle"), 0, column)
            grid.addWidget(widget, 1, column)
        grid.setColumnStretch(3, 1)
        self.timeout.setFixedWidth(110)
        self.form.setFixedWidth(172)
        self.form.activated.connect(self._change_form)
        self.timeout.valueChanged.connect(self._change_timeout)
        self.place.activated.connect(self._change_phase)
        return self.options

    def _build_header(self) -> None:
        """Name and profile of the test, for the page to place in its first line."""
        self.header = QWidget()
        row = QHBoxLayout(self.header, spacing=8)
        row.setContentsMargins(0, 0, 0, 0)
        self.title = QLineEdit(accessibleName="Testin adı")
        self.profile = ComboBox("Testin profili")
        for text, widget, stretch in (("Ad", self.title, 1), ("Profil", self.profile, 0)):
            row.addWidget(QLabel(text, objectName="muted"))
            row.addWidget(widget, stretch)
        self.title.editingFinished.connect(self._rename_test)
        self.profile.activated.connect(self._change_profile)

    # ---- Content ----

    def show_text(self, text: str, path: Path) -> None:
        """Show another file, or a text that was changed elsewhere."""
        if path != self._path:
            self._selected = None
        elif self.case and text == self.case.text:
            return
        self._path = path
        try:
            self.case = CaseText(text) if text else None
        except ValueError as error:
            self.case = None
            self._say(f"Dosya tabloda gösterilemiyor, bir metin düzenleyicide düzelt: {error}")
        else:
            self._say("")
        self._load_signals()
        self._fill()

    def forget_profiles(self) -> None:
        """The files may have changed: read them again next time."""
        self._profile = None

    def show_results(self, results: list[StepResult], running: bool = False) -> None:
        """Results of the first steps; the next one is running."""
        self._results, self._running = results, running
        for row in range(len(self.rows)):
            self._show_result(row)

    def show_step_result(self) -> None:
        """A step was added to the shown results."""
        done = len(self._results)
        for row, entry in enumerate(self.rows):
            if entry and self._number(entry) in (done - 1, done):
                self._show_result(row)
                if self._number(entry) == done - 1:
                    self.table.scrollToItem(self.table.item(row, RESULT))

    def set_read_only(self, read_only: bool) -> None:
        if read_only != self._read_only:
            self._read_only = read_only
            self._update()

    def commit(self) -> None:
        """Take over a number that was typed but not confirmed yet."""
        widget = QApplication.focusWidget()
        if isinstance(widget, NumberBox) and self.isAncestorOf(widget):
            widget.interpretText()

    def _load_signals(self) -> None:
        profile = str(self.case.info.get("profile", "")) if self.case else ""
        if self._profile == (self._path.parent, profile):
            return
        self._profile = self._path.parent, profile
        self._writable, self._readable = {}, {}
        if not self.case:
            return
        try:
            plan = case_plan(self._path, profile)
        except ConfigError as error:
            self._say(f"Profil yüklenemedi, kanal listesi boş: {error}")
            return
        self._writable = {target.name: target for target in targets(plan, True)}
        self._readable = {target.name: target for target in targets(plan, False)}

    def _targets(self, kind: str) -> dict[str, Target]:
        return self._writable if kind == SET else self._readable

    def _step(self, entry: _Row) -> Any:
        return self.case.phases[entry.phase][entry.index]

    def _number(self, entry: _Row) -> int:
        """Position in the run."""
        return sum(len(self.case.phases[p]) for p in PHASES[: PHASES.index(entry.phase)]) + entry.index

    def locate(self, problems: str) -> str:
        """Name the row of the table instead of the place in the file: steps[3].set.DAC1_OUT -> Adım 5 (DAC1_OUT)."""
        def row_name(match: re.Match) -> str:
            rows = [(number, entry) for number, entry in enumerate(filter(None, self.rows), 1)
                    if (entry.phase, entry.index + 1) == (match[1], int(match[2]))]
            path = (match[3] or "").split(".", 2)[-1]
            named = [row for row in rows if row[1].key and f"{path}.".startswith(f"{row[1].key}.")]
            number, entry = max(named, key=lambda row: len(row[1].key)) if named else rows[0] if rows else (0, None)
            return match[0] if entry is None else f"Adım {number}" + (f" ({entry.key})" if entry.key else "")
        return _PLACE.sub(row_name, problems)

    @staticmethod
    def _entries(case: CaseText, phase: str, index: int) -> list[_Row]:
        step = case.phases[phase][index]
        kinds = [kind for kind in _ACTIONS if isinstance(step, dict) and kind in step]
        if len(kinds) == 1:
            kind, content = kinds[0], step[kinds[0]]
            if kind == WAIT:
                return [_Row(phase, index, kind=WAIT)]
            if content and isinstance(content, list if kind == MEASURE else dict) and all(
                    isinstance(key, str) for key in content):
                return [_Row(phase, index, key, kind) for key in dict.fromkeys(content)]
        return [_Row(phase, index)]

    # ---- Filling ----

    def _fill(self) -> None:
        self._refill.stop()
        focus = QApplication.focusWidget()
        column = next((c for c in range(len(_TITLES)) for r in range(self.table.rowCount())
                       if focus and self.table.cellWidget(r, c) is focus), None)
        scroll = self.table.verticalScrollBar().value()
        self.table.blockSignals(True)
        self.table.clearSpans()
        self.table.setRowCount(0)
        self.rows = []
        phases = self.case.phases if self.case else {}
        for phase, steps in phases.items():
            if steps and (phases["setup"] or phases["teardown"]):
                self._add_heading(_PHASE_TITLES[phase])
            for position, entry in enumerate(self._phase_rows(self.case, phase)):
                entry.position = position
                self._add_row(entry)
        self.table.blockSignals(False)
        self.table.verticalScrollBar().setValue(scroll)
        for widget, key in ((self.title, "name"), (self.profile, "profile")):
            value = str(self.case.info.get(key, "")) if self.case else ""
            if widget is self.title:
                self.title.setText(value)
                continue
            names = profile_names(self._path) if self.case else []
            self.profile.show_items([(name, name) for name in names], value)
        self._restore_selection()
        if column is not None and self.table.currentRow() >= 0:
            widget = self.table.cellWidget(self.table.currentRow(), column)
            if widget:
                widget.setFocus()
        self._update()

    def _add_heading(self, text: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, 30)
        item = QTableWidgetItem(f"  {text}")
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setForeground(QColor(TEXT_GREY))
        item.setBackground(QColor("#F3F5F7"))
        font = item.font()
        font.setBold(True)
        font.setPixelSize(13)
        item.setFont(font)
        self.table.setItem(row, 0, item)
        self.table.setSpan(row, 0, 1, len(_TITLES))
        self.rows.append(None)

    def _add_row(self, entry: _Row) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, _ROW_HEIGHT)
        self.rows.append(entry)
        for column in range(len(_TITLES)):
            self.table.setItem(row, column, QTableWidgetItem())
        self._put(row, HANDLE, _Handle(self, entry, sum(entry is not None for entry in self.rows)))
        self._put(row, ACTION, self._action(entry))
        if entry.kind and entry.kind != WAIT:
            self._put(row, SIGNAL, self._signal(entry))
        for column, widget in self._values(entry).items():
            self._put(row, column, widget)
        self._put(row, RESULT, QLabel(objectName="cell"))
        self._show_result(row)

    def _put(self, row: int, column: int, widget: QWidget) -> None:
        """A cell's widget fills the cell except for a margin."""
        widget.installEventFilter(self)
        if isinstance(widget, (QComboBox, NumberBox)):
            widget.setProperty("inCell", True)
        self.table.setCellWidget(row, column, widget)

    def _action(self, entry: _Row) -> QLabel:
        text = _ACTIONS.get(entry.kind, "Hatalı adım")
        if entry.kind == EXPECT and "timeout" in self._step(entry):
            text += f'<br><span style="font-size: 11px; color: {TEXT_GREY}">en çok {self._step(entry)["timeout"]}</span>'
        label = QLabel(text, objectName="cell")
        label.setToolTip(_ACTION_HINTS.get(entry.kind, "Bu adımın yazımı bozuk: sil ve yeniden ekle"))
        return label

    def _signal(self, entry: _Row) -> "ComboBox":
        combo = ComboBox("Kanal")
        items = [(_signal_text(target), name) for name, target in self._targets(entry.kind).items()]
        combo.show_items(items, entry.key)
        combo.activated.connect(lambda: self._change_signal(entry, combo.currentData()))
        return combo

    def _values(self, entry: _Row) -> dict[int, QWidget]:
        """Widgets of the value and tolerance columns."""
        step = self._step(entry)
        if entry.kind == WAIT:
            try:
                milliseconds = parse_duration(step[WAIT]) * 1000
            except ValueError:
                milliseconds = 0.0
            box = self._number_box("Bekleme süresi", milliseconds, "", "ms", 0.001)
            box.valueChanged.connect(lambda value: self._change(entry, _duration(value)))
            return {VALUE: box}
        if entry.kind == MEASURE:
            return {VALUE: QLabel(_ONLY_MEASURE_TEXT, objectName="cell")}
        if entry.kind != SET and entry.kind != EXPECT:
            return {}
        value, target = step[entry.kind][entry.key], self._targets(entry.kind).get(entry.key)
        if target is None:
            return {}  # not in the profile: the signal must be chosen first
        if target.words:
            combo = ComboBox("Değer")
            combo.show_items([(word, word) for word in target.words], value)
            combo.activated.connect(lambda: self._change(entry, combo.currentData()))
            return {VALUE: combo}
        if entry.kind == SET:
            box = self._number_box("Değer", value, "", target.unit)
            box.valueChanged.connect(lambda number: self._change(entry, _plain(number)))
            return {VALUE: box}
        if value == NO_SIGNAL:
            return {VALUE: QLabel(_NO_SIGNAL_TEXT, objectName="cell")}
        form = _form(value)
        boxes = {}
        for key in form or ():
            column = TOLERANCE if key.startswith("tolerance") or form == ("min", "max") and key == "max" else VALUE
            prefix = {"value": "", "min": "≥ ", "max": "≤ "}.get(key, "± ")
            unit = "%" if key == "tolerance_pct" else target.unit
            if key == "tolerance" and unit == "%":
                unit = "puan"  # 40 ± 1 points, not 1 % of 40
            box = boxes[column] = self._number_box(_TITLES[column], value[key], prefix, unit)
            box.valueChanged.connect(lambda number, key=key: self._change_part(entry, key, _plain(number)))
        return boxes or {VALUE: QLabel(f'<span style="color: {RED}">biçimi seç</span>', objectName="cell")}

    @staticmethod
    def _number_box(name: str, value: Any, prefix: str, unit: str, low: float = -_LIMIT) -> NumberBox:
        box = NumberBox(low, _LIMIT, 6, name)
        box.setPrefix(prefix)
        box.setSuffix(f" {unit}" if unit else "")
        box.setValue(value if _is_number(value) else 0)
        return box

    def _show_result(self, row: int) -> None:
        entry = self.rows[row]
        if entry is None:
            return
        number = self._number(entry)
        result = self._results[number] if number < len(self._results) else None
        measured, text, color, hint = "", "", TEXT_GREY, ""
        if result:
            reading = next((r for r in result.readings if r.target.name == entry.key), None)
            measured, hint = (reading.text if reading else ""), result.message
            outcome = result.outcome
            if outcome in (Outcome.PASS, Outcome.FAIL) and reading:
                outcome = Outcome.PASS if reading.ok else Outcome.FAIL  # of this signal
            text = {Outcome.DONE: "Tamam", Outcome.NOT_RUN: "Koşulmadı"}.get(outcome, str(outcome))
            color = OUTCOME_COLORS.get(outcome, TEXT_GREY)
        elif self._running and number == len(self._results):
            text = "Koşuyor"
        self.table.item(row, MEASURED).setText(f"  {_NO_SIGNAL_TEXT if measured == NO_SIGNAL else measured}")
        label = self.table.cellWidget(row, RESULT)  # an item would lose its colour while selected
        label.setText(text)
        label.setToolTip(hint)
        label.setStyleSheet(f"color: {color}; font-weight: {400 if text == 'Tamam' else 600}")

    # ---- Selection ----

    def eventFilter(self, widget: QWidget, event: QEvent) -> bool:
        """A widget that gets the focus selects its row; a label does so on a click."""
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            for row in range(self.table.rowCount()):
                if any(self.table.cellWidget(row, column) is widget for column in range(len(_TITLES))):
                    if row != self.table.currentRow():
                        self.table.selectRow(row)
                    break
        return super().eventFilter(widget, event)

    @property
    def current(self) -> _Row | None:
        if self._refill.isActive():
            return None  # the rows still show the steps before the last edit
        row = self.table.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) and self.table.selectedItems() else None

    def _select(self) -> None:
        entry = self.current
        if entry:
            self._selected = entry.phase, entry.position
        self._update()

    def _restore_selection(self) -> None:
        """Select the same place again, or else the nearest row above it."""
        if self._selected is None:
            return
        phase, position = self._selected
        rows = [(row, entry) for row, entry in enumerate(self.rows) if entry]
        near = [row for row, entry in rows if entry.phase == phase and entry.position <= position]
        for row in near[-1:] or [row for row, _ in rows[:1]]:
            self.table.selectRow(row)
            self.table.scrollToItem(self.table.item(row, ACTION))
            self._select()

    def _update(self) -> None:
        """Show what the selected step allows."""
        entry, editable = self.current, self.case is not None and not self._read_only
        for column in (SIGNAL, VALUE, TOLERANCE, HANDLE):
            for row in range(self.table.rowCount()):
                widget = self.table.cellWidget(row, column)
                if widget:
                    widget.setEnabled(editable)
        self.header.setEnabled(editable)
        for kind, button in self.add.items():
            button.setEnabled(editable and (kind == WAIT or bool(self._targets(kind))))
        count = len(self._phase_rows(self.case, entry.phase)) if entry else 0
        self.up.setEnabled(editable and entry is not None and entry.position > 0)
        self.down.setEnabled(editable and entry is not None and entry.position < count - 1)
        self.remove.setEnabled(editable and entry is not None)
        step = self._step(entry) if entry else None
        known = editable and isinstance(step, dict)
        self.place.setEnabled(known)
        self.place.setCurrentIndex(PHASES.index(entry.phase) if entry else -1)
        self._update_expect(entry if known and entry.kind in (EXPECT, MEASURE) else None)

    def _update_expect(self, entry: _Row | None) -> None:
        self.timeout.blockSignals(True)
        self.timeout.setEnabled(entry is not None and entry.kind == EXPECT)
        try:
            self.timeout.setValue(parse_duration(self._step(entry)["timeout"]) * 1000 if entry else 0)
        except (KeyError, ValueError):
            self.timeout.setValue(0)
        self.timeout.blockSignals(False)
        target = self._readable.get(entry.key) if entry else None
        items, current = [], None
        if target:
            # Joined, because Qt does not give a tuple back as it was.
            items = [(text, " ".join(form)) for form, text in _FORMS.items()]
            if target.words:
                items = [(" / ".join(target.words), _WORD)]
            elif target.can_stop:
                items.append((_NO_SIGNAL_TEXT.capitalize(), NO_SIGNAL))
            items.append((f"Kontrol yok, {_ONLY_MEASURE_TEXT}", MEASURE))
            current = MEASURE
            if entry.kind == EXPECT:
                value = self._step(entry)[EXPECT][entry.key]
                current = _WORD if value in target.words else " ".join(_form(value) or ())
        self.form.show_items(items, current)
        self.form.setEnabled(target is not None)

    # ---- Edits ----

    def _apply(self, edit, refill: bool = True) -> bool:
        """Run edit, which returns the changed CaseText."""
        if self._read_only or self.case is None:
            return False
        try:
            changed = edit()
        except ValueError as error:
            self._say(f"Bu değişiklik yapılamadı: {error}")
            self._refill.start()
            return False
        if changed.text == self.case.text:
            return False
        self.case = changed
        self._say("")
        self._results = []
        for row in range(len(self.rows) if not refill else 0):
            self._show_result(row)
        if refill:
            self._refill.start()
        self.edited.emit(changed.text)
        return True

    @classmethod
    def _phase_rows(cls, case: CaseText, phase: str) -> list[_Row]:
        return [row for index in range(len(case.phases[phase])) for row in cls._entries(case, phase, index)]

    @classmethod
    def _split_at(cls, case: CaseText, phase: str, position: int, alone: bool = False) -> tuple[CaseText, int]:
        """Make the row at position begin a step, or be a step alone. Returns the index of that step."""
        rows = cls._phase_rows(case, phase)
        if position >= len(rows):
            return case, len(case.phases[phase])
        index = rows[position].index
        first = next(number for number, row in enumerate(rows) if row.index == index)
        if len(cls._entries(case, phase, index)) == 1 or first == position and not alone:
            return case, index
        step, kind = case.phases[phase][index], rows[position].kind
        content, rest = step[kind], {key: value for key, value in step.items() if key not in ("name", kind)}
        name = {"name": step["name"]} if "name" in step else {}
        for number, key in enumerate(dict.fromkeys(content)):
            single = {kind: [key] if kind == MEASURE else {key: content[key]}, **rest}
            case = case.insert(phase, index + number, single) if number else (
                case.replace(phase, index, {**name, **single}))
        return case, index + position - first

    def _replace_row(self, entry: _Row, change) -> None:
        """Give the row a step of its own and replace that by change(step)."""
        def edit() -> CaseText:
            case, index = self._split_at(self.case, entry.phase, entry.position, alone=True)
            return case.replace(entry.phase, index, change(deepcopy(case.phases[entry.phase][index])))
        self._apply(edit)

    def _replace(self, entry: _Row, step: dict, refill: bool = True) -> bool:
        return self._apply(lambda: self.case.replace(entry.phase, entry.index, step), refill)

    def _change(self, entry: _Row, value: Any, refill: bool = False) -> None:
        """New duration of a wait, or new value of a signal."""
        step = deepcopy(self._step(entry))
        if entry.kind == WAIT:
            step[WAIT] = value
        else:
            step[entry.kind][entry.key] = value
        self._replace(entry, step, refill)

    def _change_part(self, entry: _Row, key: str, number: float) -> None:
        self._change(entry, {**self._step(entry)[EXPECT][entry.key], key: number})

    def _change_signal(self, entry: _Row, key: str) -> None:
        if key is None or key == entry.key:
            return
        content, options = self._step(entry)[entry.kind], self._targets(entry.kind)
        if entry.kind == MEASURE:
            value = None
        else:
            old, new = options.get(entry.key), options[key]
            keep = old is not None and (old.words, old.unit) == (new.words, new.unit) and content[entry.key] != NO_SIGNAL
            value = content[entry.key] if keep else _default(entry.kind, new)

        def change(step: dict) -> dict:
            if entry.kind == MEASURE:
                step[MEASURE] = [key if name == entry.key else name for name in step[MEASURE]]
            else:
                step[entry.kind] = {key if name == entry.key else name: value if name == entry.key else v
                                    for name, v in step[entry.kind].items()}
            return step

        if key in content:  # one step cannot name a signal twice
            self._replace_row(entry, change)
        else:
            self._replace(entry, change(deepcopy(self._step(entry))))

    def _change_form(self) -> None:
        entry, name = self.current, self.form.currentData()
        form, target = tuple(name.split()), self._readable[entry.key]
        if name == MEASURE:
            if entry.kind == EXPECT:
                self._change_kind(entry, {MEASURE: [entry.key]})
            return
        old = self._step(entry)[EXPECT][entry.key] if entry.kind == EXPECT else None
        value = _default(EXPECT, target) if old is None or name == _WORD else old
        if name != _WORD and form != _form(value):
            value = _converted(value, form, target)
        if entry.kind == MEASURE:
            self._change_kind(entry, {EXPECT: {entry.key: value}})
        elif name != _WORD or old not in target.words:
            self._change(entry, value, refill=True)

    def _change_kind(self, entry: _Row, new: dict) -> None:
        """Between checking and only measuring."""
        self._replace_row(entry, lambda step: {**({"name": step["name"]} if "name" in step else {}), **new})

    def _change_timeout(self, milliseconds: float) -> None:
        def change(step: dict) -> dict:
            step.pop("timeout", None)
            return {**step, "timeout": _duration(milliseconds)} if milliseconds else step
        self._replace_row(self.current, change)

    def _rename_test(self) -> None:
        name = self.title.text().strip()
        if self.case and name and name != self.case.info.get("name"):
            self._apply(lambda: self.case.with_info("name", name), refill=False)

    def _change_profile(self) -> None:
        name = self.profile.currentData()
        if name and self._apply(lambda: self.case.with_info("profile", name)):
            self._load_signals()

    def insert(self, kind: str) -> None:
        """Add a step below the selected one."""
        self.commit()
        entry = self.current
        phase = entry.phase if entry else "steps"
        position = entry.position + 1 if entry else len(self._phase_rows(self.case, phase))
        step: dict[str, Any] = {WAIT: "100 ms"}
        if kind != WAIT:
            key, target = next(iter(self._targets(kind).items()))
            step = {kind: [key] if kind == MEASURE else {key: _default(kind, target)}}

        def edit() -> CaseText:
            case, index = self._split_at(self.case, phase, position)
            return case.insert(phase, index, step)

        if self._apply(edit):
            self._selected = phase, position

    def _remove(self) -> None:
        entry = self.current
        step = deepcopy(self._step(entry))
        if entry.kind in (SET, EXPECT, MEASURE) and len(step[entry.kind]) > 1:
            if entry.kind == MEASURE:
                step[MEASURE] = [name for name in step[MEASURE] if name != entry.key]
            else:
                del step[entry.kind][entry.key]
            self._replace(entry, step)
        else:
            self._apply(lambda: self.case.remove(entry.phase, entry.index))

    def _shift(self, by: int) -> None:
        self.commit()
        entry = self.current
        self.move(entry, entry.phase, entry.position + by)

    def _change_phase(self) -> None:
        entry, phase = self.current, self.place.currentData()
        if phase != entry.phase:
            self.move(entry, phase, len(self._phase_rows(self.case, phase)))

    def move(self, entry: _Row, phase: str, position: int) -> None:
        """position counts rows without the moved one."""
        same = phase == entry.phase
        if same and position == entry.position:
            return

        def edit() -> CaseText:
            case, _ = self._split_at(self.case, entry.phase, entry.position, alone=True)
            case, target = self._split_at(case, phase, position + (same and position > entry.position))
            index = self._phase_rows(case, entry.phase)[entry.position].index
            return case.move(entry.phase, index, phase, target - (same and target > index))

        if self._apply(edit):
            self._selected = phase, position

    # ---- Dragging ----

    def drag_to(self, position: QPoint) -> None:
        """Show where the step would land; position is global."""
        view = self.table.viewport()
        y = view.mapFromGlobal(position).y()
        bar = self.table.verticalScrollBar()
        if y < _SCROLL_EDGE or y > view.height() - _SCROLL_EDGE:
            bar.setValue(bar.value() + (-12 if y < _SCROLL_EDGE else 12))
        spans = [(entry, self.table.rowViewportPosition(row), self.table.rowHeight(row))
                 for row, entry in enumerate(self.rows) if entry]
        entry, top, height = min(spans, key=lambda span: max(span[1] - y, y - span[1] - span[2], 0))
        after = y > top + height / 2
        self._drop = entry.phase, entry.position + after
        self._line.setGeometry(0, top + height * after - 2, view.width(), 3)
        self._line.show()
        self._line.raise_()

    def drop(self, entry: _Row) -> None:
        self._line.hide()
        if self._drop is None:
            return
        phase, position = self._drop
        self._drop = None
        self.move(entry, phase, position - (phase == entry.phase and position > entry.position))

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))


class _Handle(QLabel):
    """Number of a row; drag it to move the step."""

    def __init__(self, editor: StepsEditor, entry: _Row, number: int) -> None:
        super().__init__(f"⠿ {number}", objectName="handle", toolTip="Sürükleyerek taşı")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._editor, self._entry = editor, entry
        self._start: QPoint | None = None
        self._dragging = False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._editor.commit()
            self._start, self._dragging = event.globalPosition().toPoint(), False

    def mouseMoveEvent(self, event) -> None:
        position = event.globalPosition().toPoint()
        if self._start is None:
            return
        if (position - self._start).manhattanLength() >= QApplication.startDragDistance():
            self._dragging = True
        if self._dragging:
            self._editor.drag_to(position)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            self._editor.drop(self._entry)
        self._start, self._dragging = None, False


def _signal_text(target: Target) -> str:
    part = " duty" if target.duty else " frekans" if hasattr(target.bound.signal, "duty") or target.can_stop else ""
    return f"{target.bound.name}{part} ({target.bound.signal.pin})"


def _form(value: Any) -> tuple[str, ...] | None:
    """Key of _FORMS, or no_signal; None if the value has errors."""
    if value == NO_SIGNAL:
        return (NO_SIGNAL,)
    if isinstance(value, dict) and all(map(_is_number, value.values())):
        return next((form for form in _FORMS if set(form) == set(value)), None)
    return None


def _default(kind: str, target: Target) -> Any:
    """Value of a new step: harmless for an output, a starting point for an expectation."""
    signal = target.bound.signal
    if kind == SET:
        return _plain(signal.duty) if target.duty else signal.initial if target.words else _plain(signal.initial)
    if target.words:
        return target.words[0]
    if target.can_stop:
        return {"value": 1000, "tolerance_pct": 1}
    return {"value": 0, "tolerance": _tolerance(target)}


def _tolerance(target: Target) -> float:
    return 0.05 if target.unit == "V" else 1


def _converted(value: Any, form: tuple[str, ...], target: Target) -> Any:
    """The same expectation in another form, as far as possible."""
    if form == (NO_SIGNAL,):
        return NO_SIGNAL
    old = {key: number for key, number in value.items() if _is_number(number)} if isinstance(value, dict) else {}
    low, high = old.get("min"), old.get("max")
    middle = old.get("value", (low + high) / 2 if None not in (low, high) else low if high is None else high) or 0
    margin = old.get("tolerance", abs(middle) * old.get("tolerance_pct", 0) / 100) or (
        (high - low) / 2 if None not in (low, high) else 0) or _tolerance(target)
    if form == ("value", "tolerance_pct"):
        middle = middle or 1  # a percentage of 0 is refused
    numbers = {"value": middle, "tolerance": margin, "min": low if low is not None else middle - margin,
               "max": high if high is not None else middle + margin,
               "tolerance_pct": margin / abs(middle) * 100 if middle else 1}
    return {key: _plain(round(numbers[key], 6)) for key in form}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _plain(number: float) -> int | float:
    """5 rather than 5.0 in the file."""
    return int(number) if float(number).is_integer() else number


def _duration(milliseconds: float) -> str:
    return duration_text(round(milliseconds / 1000, 6))
