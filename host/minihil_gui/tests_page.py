"""Tests screen: choose test files, edit them, run them and see every step."""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import re
from threading import Event

from PySide6.QtCore import QByteArray, QFile, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel
from PySide6.QtWidgets import QMessageBox, QPushButton, QSplitter, QTableWidgetItem

from minihil.config import Case, ConfigError, check_case, load_cases
from minihil.runner import CaseResult, Outcome, StepResult

from .files import repository_folder
from .steps_editor import StepsEditor
from .style import GREEN, OUTCOME_COLORS, RED, TEXT_GREY, set_property
from .widgets import Card, Page, Splitter, Table

_CHECK_DELAY_MS = 300  # after the last key, before the edited text is checked
_ID = re.compile(r"[A-Za-z0-9_-]+")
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
class _File:
    path: Path
    saved: str = ""  # content on disk
    draft: str | None = None  # edited and not saved yet
    base: str = ""  # content on disk when the draft was begun
    case: Case | None = None  # None: the file has errors
    problems: str = ""
    result: CaseResult | None = None
    running: list[StepResult] | None = None  # steps done so far
    checked: bool = True

    @property
    def text(self) -> str:
        return self.saved if self.draft is None else self.draft


class TestsPage(Page):
    __test__ = False  # not a test class, whatever its name says to a collector
    run_requested = Signal(object)  # TestRun

    def __init__(self, folder: Path | None = None, report_dir: Path | None = None) -> None:
        super().__init__()
        self._online = False
        self.run: TestRun | None = None  # going on now
        self._run_files: list[_File] = []
        self.files: list[_File] = []
        self._current: _File | None = None
        self._report: Path | None = None
        tests = repository_folder("testcases")
        self._report_dir = report_dir or tests.parent / "reports"
        self.folder = folder or next((f for f in sorted(tests.glob("*")) if any(f.glob("*.yaml"))), tests)

        self.open_folder = QPushButton("Klasör aç…")
        self.stop_button = QPushButton("Durdur")
        self.start = QPushButton("Seçilenleri koş")
        self.start.setProperty("primary", True)
        title = QHBoxLayout(spacing=8)
        title.addWidget(QLabel("Testler", objectName="title"))
        title.addStretch()
        for button in (self.open_folder, self.stop_button, self.start):
            title.addWidget(button)
        self.message = QLabel(objectName="message", wordWrap=True, textFormat=Qt.TextFormat.PlainText)

        self.columns = Splitter(Qt.Orientation.Horizontal, self._build_list(), self._build_details(), sizes=(1, 3))
        self.parts = Splitter(Qt.Orientation.Vertical, self.columns, self._build_summary(), sizes=(1, 0))
        self.box.addLayout(title)
        self.box.addWidget(self.message)
        self.box.addWidget(self.parts, 1)

        self._checker = QTimer(self, singleShot=True, interval=_CHECK_DELAY_MS)
        self._checker.timeout.connect(self._check_text)
        self.open_folder.clicked.connect(self._choose_folder)
        self.stop_button.clicked.connect(self.stop)
        self.start.clicked.connect(self._start)
        self._say("")
        self.reload()

    def _build_list(self) -> Card:
        card = Card()
        self.folder_label = QLabel(objectName="cardTitle", wordWrap=True)
        self.table = Table(("Test", "Sonuç"), (None, 96))
        self.table.setAccessibleName("Test listesi")
        self.new = QPushButton("Yeni test…")
        self.delete = QPushButton("Sil…")
        self.delete.setToolTip("Seçili testin dosyasını Geri Dönüşüm Kutusu'na taşır")
        self.table.itemSelectionChanged.connect(self._select)
        self.table.itemChanged.connect(self._checked)
        self.new.clicked.connect(self._choose_new)
        self.delete.clicked.connect(self._delete)
        card.box.addWidget(self.folder_label)
        card.box.addWidget(self.table, 1)
        row = QHBoxLayout(spacing=8)
        row.addWidget(self.new, 1)
        row.addWidget(self.delete, 1)
        card.box.addLayout(row)
        return card

    def _build_details(self) -> Card:
        card = Card()
        self.name = QLabel(objectName="cardTitle")
        self.problems = QLabel(objectName="message", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.problems.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.steps = StepsEditor()
        self.verdict = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.verdict.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.revert = QPushButton("Geri al")
        self.save_button = QPushButton("Kaydet")
        row = QHBoxLayout(spacing=8)
        row.addWidget(self.verdict, 1)
        row.addWidget(self.revert)
        row.addWidget(self.save_button)
        self.steps.edited.connect(self._set_draft)
        self.save_button.clicked.connect(self.save)
        self.revert.clicked.connect(self._revert)
        head = QHBoxLayout(spacing=16)
        head.addWidget(self.name)
        head.addWidget(self.steps.header, 1)
        card.box.addLayout(head)
        card.box.addWidget(self.problems)
        card.box.addWidget(self.steps, 1)
        card.box.addLayout(row)
        return card

    def _build_summary(self) -> Card:
        card = Card()
        self.summary = QLabel("Henüz test koşmadı.", wordWrap=True)
        self.open_reports = QPushButton("Rapor klasörünü aç")
        self.open_report = QPushButton("Raporu aç")
        self.open_reports.clicked.connect(lambda: _open(self._report))
        self.open_report.clicked.connect(lambda: _open(self._report / "report.html"))
        row = QHBoxLayout(spacing=8)
        row.addWidget(self.summary, 1)
        row.addWidget(self.open_reports)
        row.addWidget(self.open_report)
        card.box.addLayout(row)
        return card

    # ---- Sizes ----

    def _sizes(self) -> dict[str, QSplitter | QHeaderView]:
        """What the user can resize."""
        return {"columns": self.columns, "parts": self.parts, "test_list": self.table.horizontalHeader(),
                "steps": self.steps.table.horizontalHeader()}

    def save_sizes(self, settings: QSettings) -> None:
        for name, widget in self._sizes().items():
            settings.setValue(f"tests/{name}", widget.saveState())

    def restore_sizes(self, settings: QSettings) -> None:
        for name, widget in self._sizes().items():
            state = settings.value(f"tests/{name}")
            if isinstance(state, QByteArray):
                widget.restoreState(state)

    # ---- Files ----

    def _choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "Test klasörü seç", str(self.folder))
        if name and self.confirm_discard():
            self.show_folder(Path(name))

    def show_folder(self, folder: Path) -> None:
        self.folder = folder
        self.files, self._current = [], None
        self._say("")
        self.reload()

    def reload(self) -> None:
        """Read the folder again. Results stay with unchanged files, drafts always."""
        self.steps.forget_profiles()
        known = {file.path: file for file in self.files}
        cases = self._load_folder()
        files = []
        for path in sorted(self.folder.glob("*.yaml")):
            file = known.get(path) or _File(path)
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                text = ""  # the check below says why
            if text != file.saved:
                file.saved, file.result = text, None
                if file.draft == text:
                    file.draft = None
            file.case, file.problems = cases.get(path) or _load(path)
            files.append(file)
        files += [file for path, file in known.items() if file.draft is not None and file not in files]
        first: dict[str, _File] = {}
        for file in files:
            other = first.setdefault(file.case.id, file) if file.case else file
            if other is not file:
                file.case, file.problems = None, f"test.id: {other.case.id} adını {other.path.name} zaten kullanıyor"
        self.files = files
        self.folder_label.setText("/".join(self.folder.parts[-2:]))
        self._show_list()

    def _load_folder(self) -> dict[Path, tuple[Case, str]]:
        """Every case at once, because that reads their profile only once. Empty if any file has errors."""
        try:
            return {case.files[0].path: (case, "") for case in load_cases(self.folder)}
        except ConfigError:
            return {}

    def _show_list(self) -> None:
        current = self._current if self._current in self.files else next(iter(self.files), None)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.files))
        for row, file in enumerate(self.files):
            item = QTableWidgetItem()
            item.setToolTip(str(file.path))
            self.table.setItem(row, 0, item)
            self.table.setCellWidget(row, 1, QLabel(objectName="cell"))
            self._show_row(file)
        if current:
            self.table.selectRow(self.files.index(current))
        self.table.blockSignals(False)
        self._current = current
        self._show_current()
        self._update()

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

    def _select(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows and self.files[rows[0].row()] is not self._current:
            self._current = self.files[rows[0].row()]
            self._show_current()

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
        file = self._current
        if file.draft is None:
            file.base = file.saved
        file.draft = None if text == file.saved else text
        self.problems.hide()  # they belong to the run of the saved test
        self._show_row(file)
        self._update()
        self._checker.start()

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

    def save(self) -> bool:
        """Write the draft of the shown file. A file with errors may be saved, but it cannot run."""
        self.steps.commit()
        file = self._current
        if file is None or file.draft is None:
            return True
        try:
            on_disk = file.path.read_text(encoding="utf-8") if file.path.exists() else file.base
            if on_disk != file.base and not self._ask(
                    f"{file.path.name} bu arada başka bir programda değişti. Üzerine yazılsın mı?"):
                return False
            file.path.write_text(file.draft, encoding="utf-8", newline="\n")
        except (OSError, UnicodeDecodeError) as error:
            self._say(f"{file.path.name} kaydedilemedi: {error}")
            return False
        file.draft = None
        self._say("")
        self.reload()
        return True

    def _revert(self) -> None:
        if self._current and self._current.draft is not None:
            self._current.draft = None
            self._show_row(self._current)
            self._show_current()
            self._update()

    def _choose_new(self) -> None:
        name, accepted = QInputDialog.getText(self, "Yeni test", "Testin adı (harf, rakam, _ ve -):")
        if accepted:
            self.create(name.strip())

    def create(self, name: str) -> None:
        path = self.folder / f"{name}.yaml"
        if not _ID.fullmatch(name):
            self._say("Test adında yalnız İngilizce harf, rakam, _ ve - kullanılabilir.")
            return
        profile = next((file.case.plan.profile.profile.id for file in self.files if file.case), "loopback")
        try:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(_TEMPLATE.format(id=name, profile=profile))
        except FileExistsError:
            self._say(f"{path.name} zaten var.")
            return
        except OSError as error:
            self._say(f"{path.name} oluşturulamadı: {error}")
            return
        self._say("")
        self.reload()
        self.table.selectRow([file.path for file in self.files].index(path))

    def _delete(self) -> None:
        """Move the shown file to the recycle bin."""
        file = self._current
        if file is None or not self._ask(f"{file.path.name} Geri Dönüşüm Kutusu'na taşınsın mı?"):
            return
        if file.path.exists() and not _trash(file.path):
            self._say(f"{file.path.name} silinemedi: dosya Geri Dönüşüm Kutusu'na taşınamadı.")
            return
        row = self.files.index(file)
        self.files.remove(file)  # with its draft
        self._current = self.files[min(row, len(self.files) - 1)] if self.files else None
        self._say("")
        self.reload()

    def confirm_discard(self) -> bool:
        """True if there are no unsaved changes or the user gives them up."""
        names = [file.path.name for file in self.files if file.draft is not None]
        return not names or self._ask(f"Kaydedilmemiş değişiklikler silinecek: {', '.join(names)}. Devam edilsin mi?")

    def _ask(self, question: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, "miniHIL", question, parent=self)
        yes = box.addButton("Evet", QMessageBox.ButtonRole.YesRole)
        no = box.addButton("Hayır", QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        box.exec()
        return box.clickedButton() == yes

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
        set_property(self.save_button, "primary", self.save_button.isEnabled())
        self.open_report.setEnabled(self._report is not None)
        self.open_reports.setEnabled(self._report is not None)

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))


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


def _trash(path: Path) -> bool:
    result = QFile.moveToTrash(str(path))
    return result[0] if isinstance(result, tuple) else result  # PySide may add the new path


def _open(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
