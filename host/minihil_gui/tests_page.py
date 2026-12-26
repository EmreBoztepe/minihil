"""Tests screen: choose test files, edit them, run them and see every step."""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QSplitter, QTableWidgetItem, QTabWidget
from PySide6.QtWidgets import QVBoxLayout, QWidget

from minihil.config import Case, ConfigError, check_case, load_cases
from minihil.runner import CaseResult, Outcome, StepResult

from .documents import Document, DocumentsPage
from .files import repository_folder
from .steps_editor import StepsEditor
from .style import ACCENT, GREEN, OUTCOME_COLORS, RED, TEXT_GREY
from .widgets import Dock, Splitter, separator, tool_button

_TEMPLATE = """# minihil test case.

format: 0

test:
  id: {id}
  name: {id}
  profile: {profile}

steps:
  - wait: 10 ms
"""


@dataclass(frozen=True)
class TestRun:
    """An order to the worker. Setting stop ends it early; that works from any thread, at any time."""

    path: Path  # folder of the tests, for the report
    cases: tuple[Case, ...]
    report_dir: Path
    stop: Event = field(default_factory=Event)


@dataclass
class _File(Document):
    case: Case | None = None  # None: the file has errors
    problems: str = ""
    result: CaseResult | None = None
    running: list[StepResult] | None = None  # steps done so far
    checked: bool = True


class TestsPage(DocumentsPage):
    __test__ = False  # not a test class, whatever its name says to a collector
    NOUN, ICON, SETTINGS = "test", "case", "tests"
    run_requested = Signal(object)  # TestRun

    def __init__(self, folder: Path | None = None, report_dir: Path | None = None) -> None:
        tests = repository_folder("testcases")
        super().__init__(folder or next((f for f in sorted(tests.glob("*")) if any(f.glob("*.yaml"))), tests))
        self._online = False
        self.run: TestRun | None = None  # going on now
        self._run_files: list[_File] = []
        self._report: Path | None = None
        self._report_dir = report_dir or tests.parent / "reports"
        self.steps = StepsEditor()
        self.parts = Splitter(Qt.Orientation.Vertical, self._build_sources(), self._build_summary(), sizes=(4, 1))
        self.columns = Splitter(Qt.Orientation.Horizontal, self.parts, self._build_editor(), sizes=(1, 4))
        self.box.addWidget(self.columns, 1)
        self.stop_button.clicked.connect(self.stop)
        self.start.clicked.connect(self._start)
        self.reload()

    def _build_sources(self) -> Dock:
        """What the user takes from: the tests of the folder, and the signals of the shown test."""
        tests = self._build_list("Sonuç")
        self.table.itemChanged.connect(self._checked)
        signals = QWidget()
        column = QVBoxLayout(signals)
        column.setContentsMargins(4, 4, 4, 4)
        column.addWidget(self.steps.signals)
        self.sources = QTabWidget()
        self.sources.addTab(tests, "Testler")
        self.sources.addTab(signals, "Sinyaller")
        dock = Dock("Kaynaklar")
        dock.box.addWidget(self.sources)
        return dock

    def _build_editor(self) -> Dock:
        dock = Dock("Editör", active=True)
        self.problems = QLabel(objectName="message", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.problems.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.verdict = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.verdict.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        steps = QWidget(objectName="sheetTab")
        steps.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        column = QVBoxLayout(steps)
        column.setContentsMargins(6, 6, 6, 6)
        column.addWidget(self.steps)
        properties = QWidget()
        column = QVBoxLayout(properties)
        column.addWidget(self.steps.header)
        column.addStretch()
        self.views = QTabWidget()
        self.views.addTab(steps, "Test adımları")
        self.views.addTab(properties, "Özellikler")
        self.steps.edited.connect(self._set_draft)
        dock.box.addLayout(self._build_name())
        dock.box.addLayout(self._build_tools())
        dock.box.addWidget(self.problems)
        dock.box.addWidget(self.views, 1)
        dock.box.addWidget(self.verdict)
        return dock

    def _build_tools(self) -> QHBoxLayout:
        self.start = tool_button("run", "İşaretli testleri koş", ACCENT)
        self.stop_button = tool_button("stop", "Koşuyu durdur ve çıkışları güvenli duruma al", RED)
        row = QHBoxLayout(spacing=4)
        for widget in (self.start, self.stop_button, separator(), self.new, self.open_folder, self.save_button,
                       separator(), self.steps.up, self.steps.down, self.steps.remove, separator(), self.revert):
            row.addWidget(widget)
        row.addStretch()
        return row

    def _build_summary(self) -> Dock:
        dock = Dock("Son koşu")
        self.summary = QLabel("Henüz test koşmadı.", wordWrap=True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.open_report = tool_button("report", "Raporu aç")
        self.open_reports = tool_button("folder", "Raporların klasörünü aç")
        self.open_reports.clicked.connect(lambda: _open(self._report))
        self.open_report.clicked.connect(lambda: _open(self._report / "report.html"))
        row = QHBoxLayout(spacing=4)
        row.addWidget(self.open_report)
        row.addWidget(self.open_reports)
        row.addStretch()
        dock.box.addLayout(row)
        dock.box.addWidget(self.summary, 1)
        return dock

    def _sizes(self) -> dict[str, QSplitter | QHeaderView]:
        return {"editor_docks": self.columns, "left_docks": self.parts, "test_names": self.table.horizontalHeader(),
                "case_columns": self.steps.table.horizontalHeader()}

    # ---- Files ----

    def _document(self, path: Path) -> _File:
        return _File(path)

    def commit(self) -> None:
        self.steps.commit()

    def _new_text(self, name: str) -> str:
        profile = next((file.case.plan.profile.profile.id for file in self.files if file.case), "loopback")
        return _TEMPLATE.format(id=name, profile=profile)

    def _check_files(self, found: list[_File], changed: list[_File]) -> None:
        """Results stay with unchanged files."""
        self.steps.forget_profiles()
        for file in changed:
            file.result = None
        cases = self._load_folder()
        for file in found:
            file.case, file.problems = cases.get(file.path) or _load(file.path)
        first: dict[str, _File] = {}
        for file in self.files:
            other = first.setdefault(file.case.id, file) if file.case else file
            if other is not file:
                file.case, file.problems = None, f"test.id: {other.case.id} adını {other.path.name} zaten kullanıyor"

    def _load_folder(self) -> dict[Path, tuple[Case, str]]:
        """Every case at once, because that reads their profile only once. Empty if any file has errors."""
        try:
            return {case.files[0].path: (case, "") for case in load_cases(self.folder)}
        except ConfigError:
            return {}

    def _show_row(self, file: _File) -> None:
        row = self.files.index(file)
        blocked = self.table.blockSignals(True)
        item = self.table.item(row, 0)
        item.setText((file.case.id if file.case else file.path.stem) + (" *" if file.draft is not None else ""))
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if file.case and self.run is None:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        item.setFlags(flags)
        item.setCheckState(Qt.CheckState.Checked if file.checked and file.case else Qt.CheckState.Unchecked)
        text, color = "", TEXT_GREY
        if file.running is not None:
            text = "Koşuyor"
        elif file.result:
            outcome = file.result.outcome
            text, color = ("Durduruldu" if file.result.stopped else str(outcome)), OUTCOME_COLORS[outcome]
        elif file in self._run_files:
            text = "Bekliyor"
        elif not file.case:
            text, color = "Hatalı", RED
        self.table.cellWidget(row, 1).setText(f'<span style="color: {color}; font-weight: 600">{text}</span>')
        self.table.cellWidget(row, 1).setToolTip(f"Süre {file.result.duration_s:.2f} s" if file.result else "")
        self.table.blockSignals(blocked)

    def _checked(self, item: QTableWidgetItem) -> None:
        if item.column() == 0:
            self.files[item.row()].checked = item.checkState() == Qt.CheckState.Checked
            self._update()

    # ---- Details ----

    def _show_current(self) -> None:
        self._checker.stop()
        self._show_steps()
        self._check_text()

    def _show_steps(self) -> None:
        """Show the file in the steps table, with the results if they belong to this text."""
        file = self._current
        self.name.setText("Bu klasörde test dosyası (*.yaml) yok." if file is None else
                          file.case.id if file.case else file.path.name)
        self.steps.header.setVisible(file is not None)
        self.steps.show_text(file.text if file else "", file.path if file else self.folder)
        lines, results = [], []
        if file and file.running is not None:
            results = file.running
        elif file and file.result and file.draft is None:
            results = file.result.steps
            lines = file.result.errors + [step.message for step in results if step.outcome is Outcome.ERROR]
        self.steps.show_results(results, file is not None and file.running is not None)
        self.problems.setText("\n".join(lines))
        self.problems.setVisible(bool(lines))

    # ---- Editing ----

    def _set_draft(self, text: str) -> None:
        self.problems.hide()  # they belong to the run of the saved test
        super()._set_draft(text)

    def _check_text(self) -> None:
        file = self._current
        if file is None:
            self.verdict.setText("")
            return
        case, problems = _check(file.path, file.text)
        if case and file.draft is None and file.case is None:
            problems = file.problems  # an error that only the folder has: the id is used twice
        harmless = "\nUyarı: beklenen değeri olan bir Input adımı yok, bu test hiç FAIL olamaz" if case and case.notes else ""
        self.verdict.setText(self.steps.locate(problems) or f"Test geçerli, hata yok{harmless}")
        color = RED if problems else OUTCOME_COLORS[Outcome.ERROR] if harmless else GREEN
        self.verdict.setStyleSheet(f"color: {color}; font-weight: 600")

    # ---- Running ----

    def _start(self) -> None:
        self.steps.commit()
        self.reload()  # run what is on the disk now: the report names these files with their checksums
        files = [file for file in self.files if file.checked and file.case]
        unsaved = [file.path.name for file in files if file.draft is not None]
        if unsaved:
            self._say(f"Kaydedilmemiş değişiklik var, önce kaydet veya geri al: {', '.join(unsaved)}")
            return
        if not files or not self._online or self.run:
            return
        self._say("")
        for file in files:
            file.result = None
        self._run_files = files
        self.run = TestRun(self.folder, tuple(file.case for file in files), self._report_dir)
        self._report = None
        self.summary.setText("Testler koşuyor…")
        self._refresh()
        self.run_requested.emit(self.run)

    def stop(self) -> None:
        """End the run now; the runner makes the outputs safe. Harmless without a run."""
        if self.run:
            self.run.stop.set()
            self.summary.setText("Testler durduruluyor…")
            self._update()

    def show_test_started(self, index: int) -> None:
        file = self._run_files[index]
        file.running = []
        self._show_row(file)
        self.table.selectRow(self.files.index(file))
        self._show_steps()

    def show_step(self, index: int, step: StepResult) -> None:
        file = self._run_files[index]
        file.running.append(step)
        if file is self._current:
            self.steps.show_step_result()

    def show_test_done(self, index: int, result: CaseResult) -> None:
        file = self._run_files[index]
        file.running, file.result = None, result
        self._show_row(file)
        if file is self._current:
            self._show_steps()

    def show_finished(self, report: Path | None, error: str) -> None:
        results = [file.result for file in self._run_files if file.result]
        total = len(self._run_files)
        self.run, self._run_files, self._report = None, [], report
        for file in self.files:
            file.running = None
        counts = Counter(result.outcome for result in results)
        verdicts = ", ".join(f'{counts[o]} <span style="color: {OUTCOME_COLORS[o]}; font-weight: 600">{o}</span>'
                             for o in (Outcome.PASS, Outcome.FAIL, Outcome.ERROR))
        stopped = any(result.stopped for result in results)
        ran = f"Durduruldu, {total} testten {len(results)} tanesi raporda" if stopped else f"{len(results)} test koştu"
        self.summary.setText(f"<b>{ran}:</b> {verdicts}. Süre {sum(r.duration_s for r in results):.1f} s.")
        if error:
            self._say(error)
        self._refresh()

    def show_online(self, online: bool) -> None:
        self._online = online
        self._update()

    def showEvent(self, event) -> None:
        """Notice files changed in another editor meanwhile."""
        super().showEvent(event)
        if self.run is None:
            self.reload()

    # ---- Common ----

    def _refresh(self) -> None:
        for file in self.files:
            self._show_row(file)
        self._show_steps()
        self._update()

    def _update(self) -> None:
        idle = self.run is None
        file = self._current
        self.open_folder.setEnabled(idle)
        self.new.setEnabled(idle)
        self.delete.setEnabled(idle and file is not None)
        self.stop_button.setEnabled(not idle and not self.run.stop.is_set())
        self.start.setEnabled(idle and self._online and any(f.checked and f.case for f in self.files))
        self.start.setToolTip("" if self._online else "Önce Bağlantı ekranından karta bağlan")
        self.steps.set_read_only(not idle)
        for button in (self.save_button, self.revert):
            button.setEnabled(idle and file is not None and file.draft is not None)
        self.open_report.setEnabled(self._report is not None)
        self.open_reports.setEnabled(self._report is not None)


def _load(path: Path) -> tuple[Case | None, str]:
    try:
        return load_cases(path)[0], ""
    except ConfigError as error:
        return None, str(error)


def _check(path: Path, text: str) -> tuple[Case | None, str]:
    try:
        return check_case(path, text), ""
    except ConfigError as error:
        return None, str(error)


def _open(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
