"""Steps of one test as a tree of three branches, edited in place: add, drag, choose the signal, type the value.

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

from PySide6.QtCore import QEvent, QPoint, Qt, QSize, QTimer, Signal
from PySide6.QtWidgets import QApplication, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QTableWidgetItem, QToolButton
from PySide6.QtWidgets import QVBoxLayout, QWidget
from shiboken6 import isValid

from minihil.config import ConfigError
from minihil.config.casetext import CaseText
from minihil.config.testcase import EXPECT, MEASURE, NO_SIGNAL, PHASES, SET, WAIT, Target
from minihil.config.testcase import case_plan, duration_text, parse_duration, profile_names, targets
from minihil.runner import Outcome, StepResult

from .expectation import FORMS, NO_SIGNAL_TEXT, converted, form_of, hint, is_number, parse, plain, text_of, tolerance
from .signal_list import SignalList
from .style import RED, RUNNING_FILL, TEXT_GREY, VERDICT_FILLS, icon, pixmap, set_property
from .widgets import ComboBox, EntryEdit, NumberBox, Table, tool_button

HANDLE, ACTION, SIGNAL, PARAMETER, EXPECTATION, MEASURED, RESULT, COMMENT = range(8)
_TITLES = ("#", "İşlem / Ad", "", "Parametre", "Beklenti", "Ölçülen", "Sonuç", "Yorum")
_WIDTHS = (40, 98, 172, 92, 166, 92, 82, None)
_ACTIONS = {SET: "Output", EXPECT: "Input", MEASURE: "Input", WAIT: "Wait"}
_ICONS = {SET: "output", EXPECT: "input", MEASURE: "input", WAIT: "wait"}
_ICON_COLOR = "#0E7384"
_ACTION_HINTS = {SET: "miniHIL'in seçilen çıkışını sürer", WAIT: "Sonraki adımdan önce bekler",
                 EXPECT: "miniHIL'in seçilen girişini ölçer, beklenen değerde değilse test FAIL olur",
                 MEASURE: "miniHIL'in seçilen girişini ölçüp rapora yazar, sonucu etkilemez"}
_PHASES = {"setup": "Hazırlık", "steps": "Test", "teardown": "Bitiş"}
_PHASE_TITLES = {"setup": "Hazırlık", "steps": "Test adımları", "teardown": "Bitiş"}
_PHASE_NOTES = {"setup": "Testten önce", "steps": "", "teardown": "Test hata alsa da çalışır"}
_RESULT_TEXTS = {Outcome.DONE: "NONE", Outcome.NOT_RUN: "Koşulmadı"}  # NONE: nothing was compared
_WORST_FIRST = (Outcome.ERROR, Outcome.FAIL, Outcome.PASS, Outcome.DONE, Outcome.NOT_RUN)
_HEADING = -1  # position of a phase's heading, above its first row
_ONLY_MEASURE_TEXT = "yalnız ölç"
_WORD = "word"  # form of a digital value
_ROW_HEIGHT = 24
_INDENT = 20  # px, of the steps under their heading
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
        self._headings: dict[int, str] = {}  # table row -> phase
        self._collapsed: set[str] = set()  # phases
        self._path = Path()
        self._writable: dict[str, Target] = {}
        self._readable: dict[str, Target] = {}
        self._profile: tuple[Path, str] | None = None  # whose signals these are
        self._selected: tuple[str, int] | None = None  # phase and position of the row
        self._results: list[StepResult] = []
        self._running = False
        self._active: list[QWidget] = []  # fields of the selected row
        self._read_only = False
        self._drop: tuple[str, int] | None = None  # phase and position
        self._refill = QTimer(self, singleShot=True, interval=0)  # never inside a signal of a cell's own widget
        self._refill.timeout.connect(self._fill)
        self.signals = SignalList()  # for the page to place beside the steps
        self.signals.chosen.connect(self.insert)
        self.signals.dragged.connect(self.drag_to)
        self.signals.dropped.connect(self._drop_signal)

        box = QVBoxLayout(self, spacing=6)
        box.setContentsMargins(0, 0, 0, 0)
        self.message = QLabel(objectName="message", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.message.hide()
        box.addWidget(self.message)
        self._build_tools()
        self.table = self._build_table()
        body = QHBoxLayout(spacing=6)
        body.addWidget(self._build_palette())
        body.addWidget(self.table, 1)
        box.addLayout(body, 1)
        settings = QVBoxLayout(spacing=6)
        settings.addWidget(QLabel("Seçili adımın ayarları", objectName="dockTitle"))
        settings.addWidget(self._build_options())
        box.addLayout(settings)
        self._build_header()
        self._update()

    # ---- Widgets ----

    def _build_palette(self) -> QWidget:
        """The kinds of steps, on a strip of its own beside the table."""
        palette = QWidget(objectName="palette")
        column = QVBoxLayout(palette, spacing=4)
        column.setContentsMargins(0, 2, 0, 0)
        self.add = {}
        for kind in (SET, EXPECT, WAIT):
            button = self.add[kind] = tool_button(
                _ICONS[kind], f"{_ACTIONS[kind]} ekle: {_ACTION_HINTS[kind]}. Seçili adımın veya bölümün altına eklenir",
                color=_ICON_COLOR)
            button.clicked.connect(lambda _=False, kind=kind: self.insert(kind))
            column.addWidget(button)
        column.addStretch()
        return palette

    def _build_tools(self) -> None:
        """Buttons for the selected step, for the page to place in its tool bar."""
        self.up = tool_button("up", "Adımı yukarı taşı")
        self.down = tool_button("down", "Adımı aşağı taşı")
        self.remove = tool_button("delete", "Adımı sil")
        self.up.clicked.connect(lambda: self._shift(-1))
        self.down.clicked.connect(lambda: self._shift(1))
        self.remove.clicked.connect(self._remove)

    def _build_table(self) -> Table:
        table = Table(_TITLES, _WIDTHS)
        table.setObjectName("steps")
        table.setAccessibleName("Test adımları")
        table.horizontalHeaderItem(HANDLE).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        table.verticalHeader().setMinimumSectionSize(_ROW_HEIGHT)
        table.itemSelectionChanged.connect(self._select)
        self._running_rows = _RunningRows(table)
        table.setItemDelegate(self._running_rows)
        self._line = QFrame(table.viewport(), objectName="dropLine")
        self._line.hide()
        return table

    def _build_options(self) -> QWidget:
        """Settings of the selected step that are not in the table."""
        self.options = QWidget()
        row = QHBoxLayout(self.options, spacing=6)
        row.setContentsMargins(0, 0, 0, 0)
        self.form = ComboBox("Beklentinin biçimi")
        self.timeout = NumberBox(0, 1e7, 3, "Zaman aşımı")
        self.timeout.setSuffix(" ms")
        self.timeout.setSpecialValueText("yok")
        self.timeout.setToolTip("Değer tutana kadar en çok bu süre boyunca ölçümü tekrarlar")
        self.place = ComboBox("Adımın bölümü")
        for phase, text in _PHASES.items():
            self.place.addItem(text, phase)
        for text, widget, width in (("Beklentinin biçimi", self.form, 150), ("Zaman aşımı", self.timeout, 90),
                                    ("Bölüm", self.place, 90)):
            row.addWidget(QLabel(text, objectName="muted"))
            widget.setFixedWidth(width)
            row.addWidget(widget)
            row.addSpacing(10)
        row.addStretch()
        self.form.activated.connect(self._change_form)
        self.timeout.valueChanged.connect(self._change_timeout)
        self.place.activated.connect(self._change_phase)
        return self.options

    def _build_header(self) -> None:
        """Name and profile of the test, for the page to place."""
        self.header = QWidget()
        form = QFormLayout(self.header, horizontalSpacing=12, verticalSpacing=8)
        self.title = QLineEdit(accessibleName="Testin adı")
        self.profile = ComboBox("Testin profili")
        self.profile.setMinimumWidth(200)
        form.addRow("Ad", self.title)
        form.addRow("Profil", self.profile)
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
        self._show_all_results()

    def show_step_result(self) -> None:
        """A step was added to the shown results."""
        done = len(self._results)
        for row, entry in enumerate(self.rows):
            if entry is None:
                self._show_phase_result(row)
            elif self._number(entry) in (done - 1, done):
                self._show_result(row)
        self._mark_running()

    def set_read_only(self, read_only: bool) -> None:
        if read_only != self._read_only:
            self._read_only = read_only
            self._update()

    def commit(self) -> None:
        """Take over what was typed but not confirmed yet."""
        widget = QApplication.focusWidget()
        if isinstance(widget, (NumberBox, EntryEdit)) and self.isAncestorOf(widget):
            widget.interpretText() if isinstance(widget, NumberBox) else widget.commit(leaving=True)

    def _settle(self) -> None:
        """Commit and show the result at once. Only for widgets outside the table: it replaces those inside."""
        self.commit()
        if self._refill.isActive():
            self._fill()

    def _load_signals(self) -> None:
        profile = str(self.case.info.get("profile", "")) if self.case else ""
        if self._profile == (self._path.parent, profile):
            return
        self._profile = self._path.parent, profile
        self._writable, self._readable = {}, {}
        try:
            plan = case_plan(self._path, profile) if self.case else None
        except ConfigError as error:
            plan = None
            self._say(f"Profil yüklenemedi, sinyal listesi boş: {error}")
        if plan:
            self._writable = {target.name: target for target in targets(plan, True)}
            self._readable = {target.name: target for target in targets(plan, False)}
        self.signals.show_targets(self._writable, self._readable)

    def _targets(self, kind: str) -> dict[str, Target]:
        return self._writable if kind == SET else self._readable

    def _step(self, entry: _Row) -> Any:
        return self.case.phases[entry.phase][entry.index]

    def _number(self, entry: _Row) -> int:
        """Position in the run."""
        return sum(len(self.case.phases[p]) for p in PHASES[: PHASES.index(entry.phase)]) + entry.index

    def locate(self, problems: str) -> str:
        """Name the row of the table instead of the place in the file: steps[3].set.DAC1_OUT -> Adım 7 (DAC1_OUT)."""
        def row_name(match: re.Match) -> str:
            rows = [(number, entry) for number, entry in enumerate(self.rows, 1)
                    if entry and (entry.phase, entry.index + 1) == (match[1], int(match[2]))]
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
        if last := self.table.focusWidget():
            last.blockSignals(True)  # it reports its text when it goes, for a step that may be another one now
        scroll = self.table.verticalScrollBar().value()
        self.table.blockSignals(True)
        self.table.clearSpans()
        self.table.setRowCount(0)
        self.rows, self._headings = [], {}
        for phase in self.case.phases if self.case else ():
            entries = self._phase_rows(self.case, phase)
            self._add_heading(phase, len(entries))
            for position, entry in enumerate(entries):
                entry.position = position
                self._add_row(entry)
        self._show_all_results()
        self.table.blockSignals(False)
        self.table.verticalScrollBar().setValue(scroll)
        for widget, key in ((self.title, "name"), (self.profile, "profile")):
            value = str(self.case.info.get(key, "")) if self.case else ""
            if widget is self.title:
                self.title.setText(value)
                self.title.setCursorPosition(0)
                continue
            names = profile_names(self._path) if self.case else []
            self.profile.show_items([(name, name) for name in names], value)
        self._restore_selection()
        if column is not None and self.table.currentRow() >= 0:
            widget = self.table.cellWidget(self.table.currentRow(), column)
            if widget:
                widget.setFocus()
        self._update()

    def _add_heading(self, phase: str, count: int) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, _ROW_HEIGHT)
        self.rows.append(None)
        self._headings[row] = phase
        for column in (HANDLE, ACTION, RESULT, COMMENT):
            self.table.setItem(row, column, QTableWidgetItem())
        number = self.table.item(row, HANDLE)
        number.setText(str(row + 1))
        number.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        font = number.font()
        font.setBold(True)
        number.setFont(font)
        note = self.table.item(row, COMMENT)
        note.setText(_PHASE_NOTES[phase] if count else "Boş, buraya sürükle")
        note.setForeground(QColor(TEXT_GREY))
        self.table.setSpan(row, ACTION, 1, RESULT - ACTION)
        self._put(row, ACTION, _Name(phase, _ICON_COLOR, _PHASE_TITLES[phase], bold=True))
        fold = self.table.cellWidget(row, ACTION).fold
        fold.setEnabled(bool(count))
        fold.clicked.connect(lambda: self._fold(phase, phase not in self._collapsed))
        self._put(row, RESULT, QLabel(objectName="cell"))
        self._show_fold(row)

    def _fold(self, phase: str, collapsed: bool) -> None:
        """Hide or show the steps of a phase."""
        (self._collapsed.add if collapsed else self._collapsed.discard)(phase)
        heading = next(row for row, name in self._headings.items() if name == phase)
        for row, entry in enumerate(self.rows):
            if entry and entry.phase == phase:
                self.table.setRowHidden(row, collapsed)
        self._show_fold(heading)
        self._mark_running()
        if collapsed and self.table.isRowHidden(max(self.table.currentRow(), 0)):
            self.table.selectRow(heading)

    def _show_fold(self, row: int) -> None:
        fold, collapsed = self.table.cellWidget(row, ACTION).fold, self._headings[row] in self._collapsed
        fold.setIcon(icon("closed" if collapsed or not fold.isEnabled() else "opened"))
        fold.setAccessibleName(f"{_PHASES[self._headings[row]]} adımlarını {'göster' if collapsed else 'gizle'}")

    def _add_row(self, entry: _Row) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, _ROW_HEIGHT)
        self.rows.append(entry)
        for column in range(len(_TITLES)):
            self.table.setItem(row, column, QTableWidgetItem())
        self._put(row, HANDLE, _Handle(self, entry, row + 1))
        self._put(row, ACTION, self._action(entry))
        if entry.kind and entry.kind != WAIT:
            self._put(row, SIGNAL, self._signal(entry))
        for column, widget in self._values(entry).items():
            self._put(row, column, widget)
        step = self._step(entry)
        if entry.kind and self._entries(self.case, entry.phase, entry.index)[0].key == entry.key:
            self._put(row, COMMENT, self._comment(entry, str(step.get("name") or "")))  # one for all its signals
        self._put(row, RESULT, QLabel(objectName="cell"))
        self.table.setRowHidden(row, entry.phase in self._collapsed)

    def _put(self, row: int, column: int, widget: QWidget) -> None:
        """A cell's widget fills the cell except for a margin."""
        widget.installEventFilter(self)
        if isinstance(widget, NumberBox):
            widget.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setCellWidget(row, column, widget)

    @staticmethod
    def _action(entry: _Row) -> "_Name":
        if not entry.kind:
            name = _Name("broken", RED, "Hatalı adım")
            name.setToolTip("Bu adımın yazımı bozuk: sil ve yeniden ekle")
            return name
        name = _Name(_ICONS[entry.kind], _ICON_COLOR, _ACTIONS[entry.kind] + ":" * (entry.kind != WAIT))
        name.setToolTip(_ACTION_HINTS[entry.kind])
        return name

    def _comment(self, entry: _Row, text: str) -> EntryEdit:
        edit = EntryEdit("Yorum")
        edit.setToolTip(text)
        edit.show_value(text)
        edit.entered.connect(lambda name: self._rename_step(entry, edit, name))
        return edit

    def _signal(self, entry: _Row) -> "ComboBox":
        combo = ComboBox("Sinyal")
        items = [(_signal_text(target), name) for name, target in self._targets(entry.kind).items()]
        combo.show_items(items, entry.key)
        combo.setToolTip(combo.currentText())  # may be longer than the column
        combo.activated.connect(lambda: self._change_signal(entry, combo.currentData()))
        return combo

    def _values(self, entry: _Row) -> dict[int, QWidget]:
        """Widgets of the parameter and expectation columns."""
        step = self._step(entry)
        if entry.kind == WAIT:
            try:
                milliseconds = parse_duration(step[WAIT]) * 1000
            except ValueError:
                milliseconds = 0.0
            box = self._number_box("Bekleme süresi", milliseconds, "ms", 0.001)
            box.valueChanged.connect(lambda value: self._change(entry, _duration(value)))
            return {PARAMETER: box}
        target = self._targets(entry.kind).get(entry.key) if entry.kind else None
        if target is None:
            return {}  # not in the profile: the signal must be chosen first
        if entry.kind != SET:
            widget = self._expectation(entry, target)
            if entry.kind == EXPECT and "timeout" in step:
                _add_note(widget, f"en çok {step['timeout']}")
            return {EXPECTATION: widget}
        value = step[SET][entry.key]
        if target.words:
            combo = ComboBox("Değer")
            combo.show_items([(word, word) for word in target.words], value)
            combo.activated.connect(lambda: self._change(entry, combo.currentData()))
            return {PARAMETER: combo}
        box = self._number_box("Değer", value, target.unit)
        box.valueChanged.connect(lambda number: self._change(entry, plain(number)))
        return {PARAMETER: box}

    def _expectation(self, entry: _Row, target: Target) -> QWidget:
        value = self._step(entry)[EXPECT][entry.key] if entry.kind == EXPECT else None
        if target.words:
            combo = ComboBox("Beklenti")
            combo.show_items([(word, word) for word in target.words] + [(_ONLY_MEASURE_TEXT, MEASURE)],
                             MEASURE if entry.kind == MEASURE else value)
            combo.activated.connect(lambda: self._expect(entry, combo.currentData()))
            return combo
        edit = EntryEdit("Beklenti")
        edit.setPlaceholderText(_ONLY_MEASURE_TEXT if entry.kind == MEASURE else "beklentiyi yaz")
        edit.setToolTip(f"{hint(target)}\nBoş bırakılırsa giriş yalnız ölçülür, sonucu etkilemez")
        edit.show_value(text_of(value, target))
        edit.entered.connect(lambda text: self._enter_expectation(entry, target, edit, text))
        return edit

    @staticmethod
    def _number_box(name: str, value: Any, unit: str, low: float = -_LIMIT) -> NumberBox:
        box = NumberBox(low, _LIMIT, 6, name)
        box.setSuffix(f" {unit}" if unit else "")
        box.setValue(value if is_number(value) else 0)
        return box

    def _show_all_results(self) -> None:
        for row, entry in enumerate(self.rows):
            self._show_result(row) if entry else self._show_phase_result(row)
        self._mark_running()

    def _mark_running(self) -> None:
        """Highlight the step that runs now and keep it in view; the heading stands for it in a folded phase."""
        rows = set()
        for row, entry in enumerate(self.rows if self._running else ()):
            if entry is None:
                heading = row
            elif self._number(entry) == len(self._results):
                rows.add(heading if self.table.isRowHidden(row) else row)
        self._running_rows.rows = rows
        self.table.viewport().update()
        for row in sorted(rows, reverse=True):  # the first signal of the step matters most
            self.table.scrollToItem(self.table.item(row, ACTION))

    def _show_result(self, row: int) -> None:
        entry = self.rows[row]
        number = self._number(entry)
        result = self._results[number] if number < len(self._results) else None
        if result is None:
            self._show_verdict(row, None, self._running and number == len(self._results))
            return
        reading = next((r for r in result.readings if r.target.name == entry.key), None)
        measured, outcome = reading.text if reading else "", result.outcome
        if outcome in (Outcome.PASS, Outcome.FAIL) and reading:
            outcome = Outcome.PASS if reading.ok else Outcome.FAIL  # of this signal
        self._show_verdict(row, outcome, False, NO_SIGNAL_TEXT if measured == NO_SIGNAL else measured, result.message)

    def _show_phase_result(self, row: int) -> None:
        """The worst outcome in a phase, for its heading."""
        phase = self._headings[row]
        first = sum(len(self.case.phases[p]) for p in PHASES[: PHASES.index(phase)])
        last = first + len(self.case.phases[phase])
        outcomes = {result.outcome for result in self._results[first:last]}
        running = self._running and first <= len(self._results) < last
        self._show_verdict(row, next((o for o in _WORST_FIRST if o in outcomes), None), running, own=False)

    def _show_verdict(self, row: int, outcome: Outcome | None, running: bool, measured: str = "", hint: str = "",
                      own: bool = True) -> None:
        """own: the verdict of this row, not of the steps below it."""
        text = "Koşuyor" if running else "" if outcome is None else _RESULT_TEXTS.get(outcome, str(outcome))
        if own:
            self.table.item(row, MEASURED).setText(f" {measured}" if measured else "")
        color, strong, pale = VERDICT_FILLS.get(None if running else outcome, (TEXT_GREY, "transparent", "transparent"))
        label = self.table.cellWidget(row, RESULT)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setText(text)
        label.setToolTip(hint)
        label.setStyleSheet(f"color: {color}; background: {strong if own else pale}")

    # ---- Selection ----

    def eventFilter(self, widget: QWidget, event: QEvent) -> bool:
        """A widget that gets the focus selects its row; a label does so on a click."""
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            if widget.focusPolicy() == Qt.FocusPolicy.NoFocus:
                self.table.setFocus()  # a field that was being edited takes its text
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
        row = self.table.currentRow()
        if row in self._headings:
            self._selected = self._headings[row], _HEADING
        elif 0 <= row < len(self.rows):  # also while a refill waits, or it would undo the user's click
            self._selected = self.rows[row].phase, self.rows[row].position
        self._update()

    def _restore_selection(self) -> None:
        """Select the same place again, or else the nearest row above it, at last the heading of the phase."""
        if self._selected is None:
            return
        phase, position = self._selected
        near = [row for row, name in self._headings.items() if name == phase]
        near += [row for row, entry in enumerate(self.rows)
                 if entry and entry.phase == phase and entry.position <= position]
        for row in near[-1:]:
            if self.table.isRowHidden(row):
                self._fold(phase, False)
            self.table.selectRow(row)
            self.table.scrollToItem(self.table.item(row, ACTION))
            self._select()

    def _update(self) -> None:
        """Show what the selected step allows."""
        entry, editable = self.current, self.case is not None and not self._read_only
        for column in (SIGNAL, PARAMETER, EXPECTATION, COMMENT, HANDLE):
            for row, shown in enumerate(self.rows):
                widget = self.table.cellWidget(row, column)
                if shown and widget:
                    widget.setEnabled(editable)
        for widget in self._active:
            if isValid(widget):
                set_property(widget, "active", False)
        row = self.table.currentRow()
        self._active = [widget for widget in (self.table.cellWidget(row, column) for column in range(len(_TITLES)))
                        if entry and editable and isinstance(widget, (QComboBox, NumberBox, EntryEdit))]
        for widget in self._active:
            set_property(widget, "active", True)
        self.header.setEnabled(editable)
        self.signals.setEnabled(editable and bool(self._writable or self._readable))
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
            items = [(text, " ".join(form)) for form, text in FORMS.items()]
            if target.words:
                items = [(" / ".join(target.words), _WORD)]
            elif target.can_stop:
                items.append((NO_SIGNAL_TEXT.capitalize(), NO_SIGNAL))
            items.append((f"Kontrol yok, {_ONLY_MEASURE_TEXT}", MEASURE))
            current = MEASURE
            if entry.kind == EXPECT:
                value = self._step(entry)[EXPECT][entry.key]
                current = _WORD if value in target.words else " ".join(form_of(value) or ())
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
        if not refill:
            self._show_all_results()
        else:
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

    def _enter_expectation(self, entry: _Row, target: Target, edit: EntryEdit, text: str) -> None:
        old = self._step(entry)[EXPECT][entry.key] if entry.kind == EXPECT else None
        try:
            value = parse(text, target, old) if text else MEASURE
        except ValueError as error:
            self._say(f"{entry.key}, '{text}': {error}")
            edit.refuse()
            return
        self._say("")
        if value != MEASURE:
            edit.show_value(text_of(value, target))
        self._expect(entry, value)

    def _expect(self, entry: _Row, value: Any) -> None:
        """New expectation of an input; MEASURE for none."""
        if value == MEASURE:
            if entry.kind == EXPECT:
                self._change_kind(entry, {MEASURE: [entry.key]})
        elif entry.kind == MEASURE:
            self._change_kind(entry, {EXPECT: {entry.key: value}})
        else:
            self._change(entry, value)
            self._update()  # the form may be another one now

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
        old = self._step(entry)[EXPECT][entry.key] if entry.kind == EXPECT else None
        if name == MEASURE:
            self._expect(entry, MEASURE)
        elif name == _WORD:
            if old not in target.words:
                self._expect(entry, target.words[0])
                self._refill.start()
        else:
            value = _default(EXPECT, target) if old is None else old
            self._expect(entry, value if form == form_of(value) else converted(value, form, target))
            self._refill.start()

    def _change_kind(self, entry: _Row, new: dict) -> None:
        """Between checking and only measuring."""
        self._replace_row(entry, lambda step: {**({"name": step["name"]} if "name" in step else {}), **new})

    def _rename_step(self, entry: _Row, edit: EntryEdit, name: str) -> None:
        edit.show_value(name)
        self._apply(lambda: self.case.with_name(entry.phase, entry.index, name), refill=False)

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

    def insert(self, kind: str, key: str = "", place: tuple[str, int] | None = None) -> None:
        """Add a step for the signal, or for the first one, at place (phase, position) or below the selected step."""
        self._settle()
        if place is None:
            phase, above = self._selected if self.table.selectedItems() else ("steps", None)
            place = phase, len(self._phase_rows(self.case, phase)) if above is None else above + 1
        phase, position = place
        step: dict[str, Any] = {WAIT: "100 ms"}
        if kind != WAIT:
            key = key or next(iter(self._targets(kind)))
            step = {kind: {key: _default(kind, self._targets(kind)[key])}}

        def edit() -> CaseText:
            case, index = self._split_at(self.case, phase, position)
            return case.insert(phase, index, step)

        if self._apply(edit):
            self._selected = phase, position

    def _remove(self) -> None:
        self._settle()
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
        self._settle()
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
        spans = [(row, self.table.rowViewportPosition(row), self.table.rowHeight(row))
                 for row in range(len(self.rows)) if not self.table.isRowHidden(row)]
        row, top, height = min(spans, key=lambda span: max(span[1] - y, y - span[1] - span[2], 0))
        entry = self.rows[row]
        after = entry is None or y > top + height / 2
        if entry:
            self._drop = entry.phase, entry.position + after
        else:  # below the heading: before the first step, or after the hidden ones
            phase = self._headings[row]
            self._drop = phase, len(self._phase_rows(self.case, phase)) if phase in self._collapsed else 0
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

    def _drop_signal(self, kind: str, key: str, position: QPoint) -> None:
        """A signal from the list; let go outside the steps, nothing happens."""
        self._line.hide()
        place, self._drop = self._drop, None
        view = self.table.viewport()
        if place and view.rect().contains(view.mapFromGlobal(position)):
            self.insert(kind, key, place)

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))


class _RunningRows(QStyledItemDelegate):
    """Paints the rows of the running step in a colour of their own, also over the selection."""

    rows: set[int] = set()

    def paint(self, painter, option, index) -> None:
        if index.row() in self.rows:
            painter.fillRect(option.rect, QColor(RUNNING_FILL))
            option.state &= ~QStyle.StateFlag.State_Selected
        super().paint(painter, option, index)


class _Name(QWidget):
    """What a row is: an icon and a text, for a heading in bold and after an arrow that folds its steps."""

    def __init__(self, icon_name: str, color: str, text: str, bold: bool = False) -> None:
        super().__init__()
        row = QHBoxLayout(self, spacing=4)
        row.setContentsMargins(2 if bold else _INDENT + 2, 0, 0, 0)
        if bold:
            self.fold = QToolButton()
            self.fold.setIconSize(QSize(12, 12))
            self.fold.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            row.addWidget(self.fold)
        picture = QLabel()
        picture.setPixmap(pixmap(icon_name, color, 16))
        self._label = QLabel(text)
        font = self._label.font()
        font.setBold(bold)
        self._label.setFont(font)
        row.addWidget(picture)
        row.addWidget(self._label, 1)

    def text(self) -> str:
        return self._label.text()


class _Handle(QLabel):
    """Number of a row; drag it to move the step."""

    def __init__(self, editor: StepsEditor, entry: _Row, number: int) -> None:
        super().__init__(str(number), objectName="handle", toolTip="Sürükleyerek taşı")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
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


def _add_note(field: QWidget, text: str) -> None:
    """A small text at the right end inside a field."""
    row = QHBoxLayout(field)
    row.setContentsMargins(0, 0, 4, 0)
    row.addStretch()
    note = QLabel(text, objectName="note")
    note.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    row.addWidget(note)


def _signal_text(target: Target) -> str:
    part = " duty" if target.duty else " frekans" if hasattr(target.bound.signal, "duty") or target.can_stop else ""
    return f"{target.bound.name}{part} ({target.bound.signal.pin})"


def _default(kind: str, target: Target) -> Any:
    """Value of a new step: harmless for an output, a starting point for an expectation."""
    signal = target.bound.signal
    if kind == SET:
        return plain(signal.duty) if target.duty else signal.initial if target.words else plain(signal.initial)
    if target.words:
        return target.words[0]
    if target.can_stop:
        return {"value": 1000, "tolerance_pct": 1}
    return {"value": 0, "tolerance": tolerance(target)}


def _duration(milliseconds: float) -> str:
    return duration_text(round(milliseconds / 1000, 6))
