"""Profile screen: choose a profile, edit its signals, see every problem and send it to the board."""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QScrollArea, QSplitter
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from minihil.config import ConfigError, Issue, Plan, load_plan
from minihil.config.issues import ERROR, INFO, WARNING
from minihil.config.profiletext import FRONT_ENDS, SIGNALS, ProfileText
from minihil.config.yamltext import inline

from .documents import Document, DocumentsPage
from .files import repository_folder
from .front_ends_editor import FrontEndsEditor
from .issue_text import issue_text, place
from .profile_sheet import EntriesEditor, ProfileModel
from .signals_editor import SignalsEditor
from .style import ACCENT, AMBER, GREEN, RED, pixmap
from .widgets import ComboBox, Dock, EntryEdit, Splitter, separator, tool_button

_TEMPLATE = """# minihil ECU profile.

format: 0

profile:
  id: {id}
  name: {id}
  hardware: {hardware}

signals: {{}}
"""
_COLORS = {ERROR: RED, WARNING: AMBER}
_WORDS = {ERROR: "hata", WARNING: "uyarı"}


@dataclass
class _File(Document):
    plan: Plan | None = None  # None: the shown text has errors
    issues: list[Issue] = field(default_factory=list)  # errors first; no remarks

    def check(self) -> None:
        try:
            self.plan = load_plan(self.path, text=self.draft)
            issues = self.plan.notes
        except ConfigError as error:
            self.plan, issues = None, error.issues
        self.issues = sorted((i for i in issues if i.severity != INFO), key=lambda issue: issue.severity != ERROR)

    def verdict(self) -> tuple[str, str]:
        """Number of the worst problems, and its colour."""
        counts = Counter(issue.severity for issue in self.issues)
        for severity in (ERROR, WARNING):
            if counts[severity]:
                return f"{counts[severity]} {_WORDS[severity]}", _COLORS[severity]
        return "Geçerli", GREEN


class ProfilePage(DocumentsPage):
    NOUN, ICON, SETTINGS = "profil", "profile_file", "profile"
    send_requested = Signal(object)  # Plan

    def __init__(self, folder: Path | None = None) -> None:
        super().__init__(folder or repository_folder("profiles"))
        self._online = self._sending = self._testing = False
        self._sent: tuple[Path, str] | None = None  # file and its text on the board
        self.model = ProfileModel()
        self.signals = SignalsEditor(self.model)
        self.front_ends = FrontEndsEditor(self.model)
        self.parts = Splitter(Qt.Orientation.Vertical, self._build_sources(), self._build_messages(), sizes=(4, 3))
        self.columns = Splitter(Qt.Orientation.Horizontal, self.parts, self._build_editor(), sizes=(1, 4))
        self.box.addWidget(self.columns, 1)
        self.model.edited.connect(self._set_draft)
        self.model.changed.connect(self._show_properties)
        self.signals.selected.connect(self._update_rows)
        self.front_ends.selected.connect(self._update_rows)
        self.views.currentChanged.connect(self._update_rows)
        self.reload()

    # ---- Widgets ----

    def _build_sources(self) -> Dock:
        tabs = QTabWidget()
        tabs.addTab(self._build_list("Durum"), "Profiller")
        dock = Dock("Kaynaklar")
        dock.box.addWidget(tabs)
        return dock

    def _build_messages(self) -> Dock:
        dock = Dock("Mesajlar")
        self.issues = IssueList()
        self.issues.chosen.connect(self._show_place)
        dock.box.addWidget(self.issues)
        return dock

    def _build_editor(self) -> Dock:
        dock = Dock("Editör", active=True)
        self.views = QTabWidget()
        for editor, title in ((self.signals, "Sinyaller"), (self.front_ends, "Ön devreler")):
            tab = QWidget(objectName="sheetTab")
            tab.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            column = QVBoxLayout(tab)
            column.setContentsMargins(6, 6, 6, 6)
            column.addWidget(editor)
            self.views.addTab(tab, title)
        self.views.addTab(self._build_properties(), "Özellikler")
        self.verdict = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.verdict.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        dock.box.addLayout(self._build_name())
        dock.box.addLayout(self._build_tools())
        dock.box.addWidget(self.views, 1)
        dock.box.addWidget(self.verdict)
        return dock

    def _build_tools(self) -> QHBoxLayout:
        self.send = tool_button("send", "Karta gönder", ACCENT)
        self.up = tool_button("up", "Seçili satırı yukarı taşı")
        self.down = tool_button("down", "Seçili satırı aşağı taşı")
        self.remove = tool_button("delete", "Seçili satırı sil")
        self.send.clicked.connect(self._send)
        self.up.clicked.connect(lambda: self._editor().move(-1))
        self.down.clicked.connect(lambda: self._editor().move(1))
        self.remove.clicked.connect(lambda: self._editor().remove())
        row = QHBoxLayout(spacing=4)
        for widget in (self.send, separator(), self.new, self.open_folder, self.save_button, separator(),
                       self.up, self.down, self.remove, separator(), self.revert):
            row.addWidget(widget)
        row.addStretch()
        return row

    def _build_properties(self) -> QWidget:
        panel = QWidget()
        form = QFormLayout(panel, horizontalSpacing=12, verticalSpacing=8)
        self.title = EntryEdit("Profilin adı")
        self.title.entered.connect(lambda text: self._set_info("name", text))
        self.board = ComboBox("Kart")
        self.board.setMinimumWidth(200)
        self.board.activated.connect(lambda: self._set_info("hardware", self.board.currentData()))
        self.id = QLabel(textFormat=Qt.TextFormat.PlainText)
        self.unmapped = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        form.addRow("Kimlik", self.id)
        form.addRow("Ad", self.title)
        form.addRow("Kart", self.board)
        form.addRow("Bağlanmayan ECU pinleri", self.unmapped)
        self.properties = panel
        return panel

    def _sizes(self) -> dict[str, QSplitter | QHeaderView]:
        return {"editor_docks": self.columns, "left_docks": self.parts, "names": self.table.horizontalHeader(),
                "signal_columns": self.signals.table.horizontalHeader(),
                "front_end_columns": self.front_ends.table.horizontalHeader()}

    # ---- Files ----

    def _document(self, path: Path) -> _File:
        return _File(path)

    def _new_text(self, name: str) -> str:
        boards = self.model.boards() or ["stm32f407_disco"]
        used = self.model.doc.info.get("hardware") if self.model.doc else None
        return _TEMPLATE.format(id=inline(name), hardware=used if used in boards else boards[0])

    def _check_files(self, found: list[_File], changed: list[_File]) -> None:
        self.model.forget_hardware()
        for file in found:
            file.check()

    def _show_row(self, file: _File) -> None:
        row = self.files.index(file)
        self.table.item(row, 0).setText(file.path.stem + " *" * (file.draft is not None))
        text, color = file.verdict()
        self.table.cellWidget(row, 1).setText(f'<span style="color: {color}; font-weight: 600">{text}</span>')

    def commit(self) -> None:
        for editor in (self.signals, self.front_ends):
            editor.commit()
        if self.title.hasFocus():
            self.title.commit(leaving=True)

    # ---- The shown file ----

    def _show_current(self) -> None:
        self._checker.stop()
        file = self._current
        path, before = file.path if file else self.folder / "none.yaml", self.model.path
        problem = self.model.show_text(file.text if file else "", path)
        if problem or path != before:
            self._say(f"Dosya tabloda gösterilemiyor, bir metin düzenleyicide düzelt: {problem}" if problem else "")
        for editor in (self.signals, self.front_ends):
            editor.show_now(path != before)
        self._check_text()

    def _check_text(self) -> None:
        if self._current:
            self._current.check()
            self._show_row(self._current)
        self._show_check()
        self._update()

    def _show_check(self) -> None:
        file = self._current
        issues = file.issues if file else []
        self.signals.show_issues(issues)
        self.front_ends.show_issues(issues)
        self.issues.show_issues(issues)
        self._show_verdict()

    def _show_verdict(self) -> None:
        file = self._current
        if file is None:
            self.verdict.setText("")
            return
        counts, _ = file.verdict()
        if file.plan is None:
            text = f"{counts}: düzeltilene kadar karta gönderilemez"
        else:
            text = f"Profil geçerli, {counts if file.issues else 'hata yok'}"
            if self._sent == (file.path, file.text):
                text += ". Karta gönderildi; çıkışları Canlı kanallar ekranından aç"
        self.verdict.setText(text)
        self.verdict.setStyleSheet(f"color: {RED if file.plan is None else GREEN}; font-weight: 600")

    def _show_properties(self) -> None:
        doc: ProfileText | None = self.model.doc
        info = doc.info if doc else {}
        self.properties.setEnabled(bool(info))
        self.id.setText(str(info.get("id", "")))
        self.title.show_value(str(info.get("name", "")))
        self.board.show_items([(name, name) for name in self.model.boards()], str(info.get("hardware", "")))
        self.unmapped.setText("\n".join(doc.unmapped) or "yok" if doc else "")

    def _set_info(self, key: str, value: str) -> None:
        try:
            if not value:
                raise ValueError("boş bırakılamaz")
            self.model.apply(lambda: self.model.doc.with_info(key, value))
            self._say("")
        except ValueError as error:
            self._say(f"Bu değişiklik yapılamadı: {error}")
            self._show_properties()

    def _show_place(self, section: str, name: str) -> None:
        """Go to what a message is about."""
        if section in (SIGNALS, FRONT_ENDS):
            self.views.setCurrentIndex(section == FRONT_ENDS)
            self._editor().select(name)

    def _editor(self) -> EntriesEditor | None:
        return {0: self.signals, 1: self.front_ends}.get(self.views.currentIndex())

    # ---- Board ----

    def _send(self) -> None:
        self.commit()
        self.reload()  # send what is on the disk now
        file = self._current
        if file is None or file.plan is None or not self._can_send():
            return
        if file.draft is not None:
            self._say(f"Kaydedilmemiş değişiklik var, önce kaydet veya geri al: {file.path.name}")
            return
        self._say("")
        self._sending = True
        self._sent = None
        self._asked = file.path, file.text
        self._update()
        self.send_requested.emit(file.plan)

    def _can_send(self) -> bool:
        return self._online and not self._sending and not self._testing

    def show_applied(self, plan: Plan) -> None:
        """The board has a profile now, sent from here or from the live screen."""
        self._sent = self._asked if self._sending else None
        self._sending = False
        self._show_board()

    def show_no_profile(self, reason: str) -> None:
        """The board refused the profile or lost it."""
        if self._sending:
            self._say(reason)
        self._sending, self._sent = False, None
        self._show_board()

    def show_online(self, online: bool) -> None:
        self._online = online
        if not online:
            self._sending, self._sent = False, None
        self._show_board()

    def show_testing(self, testing: bool) -> None:
        """A test run sends the profiles that it needs, and leaves none."""
        self._testing, self._sent = testing, None
        self._show_board()

    def _show_board(self) -> None:
        self._show_verdict()
        self._update()

    def showEvent(self, event) -> None:
        """Notice files changed in another editor meanwhile."""
        super().showEvent(event)
        self.commit()
        self.reload()

    # ---- Common ----

    def _update(self) -> None:
        file = self._current
        drafted = file is not None and file.draft is not None
        self.name.setText("Bu klasörde profil dosyası (*.yaml) yok." if file is None else
                          file.path.stem + " *" * drafted)
        self.delete.setEnabled(file is not None)
        self.save_button.setEnabled(drafted)
        self.revert.setEnabled(drafted)
        obstacle = ("seçili profil yok" if file is None else "önce hataları düzelt" if file.plan is None else
                    "önce kaydet" if drafted else "önce Bağlantı ekranından karta bağlan" if not self._online else
                    "testler koşuyor" if self._testing else "gönderiliyor" if self._sending else "")
        self.send.setEnabled(not obstacle)
        self.send.setToolTip(f"Karta gönder: {obstacle}" if obstacle else
                             "Karta gönder. Çıkışlar sen açana kadar kapalı kalır")
        self._update_rows()

    def _update_rows(self) -> None:
        """Buttons for the selected row of the shown table."""
        editor = self._editor()
        self.up.setEnabled(editor is not None and editor.neighbour(-1) is not None)
        self.down.setEnabled(editor is not None and editor.neighbour(1) is not None)
        self.remove.setEnabled(editor is not None and editor.current is not None)


class IssueList(QScrollArea):
    """Every problem of the profile. A click goes to the row that it is about."""

    chosen = Signal(str, str)  # section and name

    def __init__(self) -> None:
        super().__init__(widgetResizable=True, frameShape=QFrame.Shape.NoFrame, objectName="messages")
        self.setAccessibleName("Mesajlar")
        self.rows: list[_IssueRow] = []

    def show_issues(self, issues: list[Issue]) -> None:
        panel = QWidget(objectName="issues")
        column = QVBoxLayout(panel, spacing=0)
        column.setContentsMargins(0, 0, 0, 0)
        self.rows = [_IssueRow(self, issue) for issue in issues]
        for row in self.rows:
            column.addWidget(row)
        if not issues:
            column.addWidget(QLabel("Hata veya uyarı yok.", objectName="muted", margin=6))
        column.addStretch()
        self.setWidget(panel)  # the old one is deleted


class _IssueRow(QFrame):
    def __init__(self, owner: IssueList, issue: Issue) -> None:
        super().__init__(objectName="issue")
        self._owner = owner
        self.place = place(issue)
        self.text = issue_text(issue)
        name = self.place[1] or "Profil"
        self.setAccessibleName(f"{_WORDS[issue.severity]}: {name}: {self.text}")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        picture = QLabel()
        picture.setPixmap(pixmap("broken", _COLORS[issue.severity], 16))
        title = QLabel(name, textFormat=Qt.TextFormat.PlainText)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        texts = QVBoxLayout(spacing=0)
        texts.addWidget(title)
        texts.addWidget(QLabel(self.text, wordWrap=True, textFormat=Qt.TextFormat.PlainText))
        row = QHBoxLayout(self, spacing=6)
        row.setContentsMargins(4, 3, 4, 3)
        row.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(texts, 1)
        if self.place[1]:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip("Satırına git")

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._owner.chosen.emit(*self.place)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._owner.chosen.emit(*self.place)
        else:
            super().keyPressEvent(event)
