"""What the screens share that edit the YAML files of a folder: list, drafts, save, new, delete."""

from dataclasses import dataclass
from pathlib import Path
import re

from PySide6.QtCore import QByteArray, QFile, QSettings, Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMessageBox
from PySide6.QtWidgets import QSplitter, QTableWidgetItem, QVBoxLayout, QWidget

from .style import ACCENT, icon, pixmap
from .widgets import Page, Table, tool_button

_CHECK_DELAY_MS = 300  # after the last key, before the edited text is checked
_FILE_NAME = re.compile(r"[A-Za-z0-9_-]+")


@dataclass
class Document:
    path: Path
    saved: str = ""  # content on disk
    draft: str | None = None  # edited and not saved yet
    base: str = ""  # content on disk when the draft was begun

    @property
    def text(self) -> str:
        return self.saved if self.draft is None else self.draft


class DocumentsPage(Page):
    """A subclass places the widgets made here and fills in the methods that raise NotImplementedError."""

    NOUN = ""  # what a file holds: "test"
    ICON = ""
    SETTINGS = ""  # group of the sizes in the settings

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = folder
        self.files: list[Document] = []
        self._current: Document | None = None
        self.box.setContentsMargins(6, 6, 6, 6)
        self.box.setSpacing(6)
        self.message = QLabel(objectName="message", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.message.hide()
        self.box.addWidget(self.message)
        noun = self.NOUN
        self.new = tool_button("new", f"Yeni {noun}…")
        self.open_folder = tool_button("folder", "Klasör aç…")
        self.save_button = tool_button("save", f"{noun.capitalize()} dosyasını kaydet")
        self.revert = tool_button("undo", "Kaydedilmemiş değişiklikleri geri al")
        self.delete = tool_button("delete", f"Seçili {noun} dosyasını Geri Dönüşüm Kutusu'na taşı…")
        self.new.clicked.connect(self._choose_new)
        self.open_folder.clicked.connect(self._choose_folder)
        self.save_button.clicked.connect(self.save)
        self.revert.clicked.connect(self._revert)
        self.delete.clicked.connect(self._delete)
        self._checker = QTimer(self, singleShot=True, interval=_CHECK_DELAY_MS)
        self._checker.timeout.connect(self._check_text)

    # ---- For the subclass ----

    def _document(self, path: Path) -> Document:
        return Document(path)

    def _check_files(self, found: list[Document], changed: list[Document]) -> None:
        """The files of the folder were read; changed are those with another content than before."""
        raise NotImplementedError

    def _show_row(self, file: Document) -> None:
        raise NotImplementedError

    def _show_current(self) -> None:
        raise NotImplementedError

    def _check_text(self) -> None:
        raise NotImplementedError

    def _update(self) -> None:
        raise NotImplementedError

    def _new_text(self, name: str) -> str:
        raise NotImplementedError

    def _sizes(self) -> dict[str, QSplitter | QHeaderView]:
        """What the user can resize."""
        raise NotImplementedError

    def commit(self) -> None:
        """Take over what was typed but not confirmed yet."""
        raise NotImplementedError

    # ---- Widgets ----

    def _build_list(self, state_title: str) -> QWidget:
        self.folder_label = QLabel(objectName="muted")
        self.table = Table(("Ad", state_title), (None, 84))
        self.table.setAccessibleName(f"{self.NOUN.capitalize()} listesi")
        self.table.verticalHeader().setMinimumSectionSize(24)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.itemSelectionChanged.connect(self._select)
        panel = QWidget()
        column = QVBoxLayout(panel, spacing=4)
        column.setContentsMargins(4, 4, 4, 4)
        row = QHBoxLayout(spacing=2)
        row.addWidget(self.folder_label, 1)
        row.addWidget(self.delete)
        column.addLayout(row)
        column.addWidget(self.table, 1)
        return panel

    def _build_name(self) -> QHBoxLayout:
        """The tab with the name of the shown file."""
        self.name = QLabel()
        tab = QFrame(objectName="document")
        row = QHBoxLayout(tab, spacing=4)
        row.setContentsMargins(6, 3, 10, 3)
        picture = QLabel()
        picture.setPixmap(pixmap(self.ICON, ACCENT, 16))
        row.addWidget(picture)
        row.addWidget(self.name)
        name = QHBoxLayout()
        name.addWidget(tab)
        name.addStretch()
        return name

    # ---- Sizes ----

    def save_sizes(self, settings: QSettings) -> None:
        for name, widget in self._sizes().items():
            settings.setValue(f"{self.SETTINGS}/{name}", widget.saveState())

    def restore_sizes(self, settings: QSettings) -> None:
        for name, widget in self._sizes().items():
            state = settings.value(f"{self.SETTINGS}/{name}")
            if isinstance(state, QByteArray):
                widget.restoreState(state)

    # ---- Folder ----

    def _choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, f"{self.NOUN.capitalize()} klasörü seç", str(self.folder))
        if name and self.confirm_discard():
            self.show_folder(Path(name))

    def show_folder(self, folder: Path) -> None:
        self.folder = folder
        self.files, self._current = [], None
        self._say("")
        self.reload()

    def reload(self) -> None:
        """Read the folder again. Drafts always stay."""
        known = {file.path: file for file in self.files}
        found, changed = [], []
        for path in sorted(self.folder.glob("*.yaml")):
            file = known.get(path) or self._document(path)
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                text = ""  # the check of the files says why
            if text != file.saved:
                file.saved = text
                changed.append(file)
                if file.draft == text:
                    file.draft = None
            found.append(file)
        self.files = found + [file for file in known.values() if file.draft is not None and file not in found]
        self._check_files(found, changed)
        self.folder_label.setText("/".join(self.folder.parts[-2:]))
        self._show_list()

    def _show_list(self) -> None:
        current = self._current if self._current in self.files else next(iter(self.files), None)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.files))
        for row, file in enumerate(self.files):
            item = QTableWidgetItem()
            item.setToolTip(str(file.path))
            item.setIcon(icon(self.ICON, ACCENT))
            self.table.setItem(row, 0, item)
            self.table.setCellWidget(row, 1, QLabel(objectName="cell"))
            self._show_row(file)
        if current:
            self.table.selectRow(self.files.index(current))
        self.table.blockSignals(False)
        self._current = current
        self._show_current()
        self._update()

    def _select(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows and self.files[rows[0].row()] is not self._current:
            self._current = self.files[rows[0].row()]
            self._show_current()
            self._update()

    # ---- Files ----

    def _set_draft(self, text: str) -> None:
        file = self._current
        if file.draft is None:
            file.base = file.saved
        file.draft = None if text == file.saved else text
        self._show_row(file)
        self._update()
        self._checker.start()

    def save(self) -> bool:
        """Write the draft of the shown file. A file with errors may be saved, but it cannot be used."""
        self.commit()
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
        name, accepted = QInputDialog.getText(self, f"Yeni {self.NOUN}", "Adı (harf, rakam, _ ve -):")
        if accepted:
            self.create(name.strip())

    def create(self, name: str) -> None:
        path = self.folder / f"{name}.yaml"
        if not _FILE_NAME.fullmatch(name):
            self._say(f"{self.NOUN.capitalize()} adında yalnız İngilizce harf, rakam, _ ve - kullanılabilir.")
            return
        try:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(self._new_text(name))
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

    # ---- Messages ----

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

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))


def _trash(path: Path) -> bool:
    result = QFile.moveToTrash(str(path))
    return result[0] if isinstance(result, tuple) else result  # PySide may add the new path
