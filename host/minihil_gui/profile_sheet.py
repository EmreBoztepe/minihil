"""The profile that is being edited, and what its two tables share."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from minihil.config import ConfigError, Issue
from minihil.config.hardware import Hardware
from minihil.config.issues import ERROR
from minihil.config.loader import load_model
from minihil.config.profiletext import ProfileText

from .issue_text import issue_text, place
from .sheet import Sheet, SheetEditor
from .style import ISSUE_FILLS
from .widgets import EntryEdit


class ProfileModel(QObject):
    """The text of the file is the only source: every edit changes it, and the tables show what it says."""

    changed = Signal()  # by an edit or because another file is shown
    edited = Signal(str)  # new text of the file

    def __init__(self) -> None:
        super().__init__()
        self.doc: ProfileText | None = None
        self.hardware: Hardware | None = None
        self.path = Path()
        self._hardware_file: Path | None = None

    def show_text(self, text: str, path: Path) -> str:
        """Returns why the text cannot be shown, else nothing."""
        self.path = path
        problem = ""
        try:
            self.doc = ProfileText(text) if text else None
        except ValueError as error:
            self.doc, problem = None, str(error)
        self._load_hardware()
        self.changed.emit()
        return problem

    def forget_hardware(self) -> None:
        """The file may have changed: read it again next time."""
        self._hardware_file = None

    def boards(self) -> list[str]:
        """Hardware files that a profile can name."""
        return sorted(file.stem for file in self._hardware_folder().glob("*.yaml"))

    def _hardware_folder(self) -> Path:
        return self.path.resolve().parent.parent / "hardware"

    def _load_hardware(self) -> None:
        path = self._hardware_folder() / f"{self.doc.info.get('hardware')}.yaml" if self.doc else None
        if path is None or path == self._hardware_file:
            return
        self._hardware_file = path
        try:
            self.hardware = load_model(path, Hardware)
        except ConfigError:
            self.hardware = None  # the check of the profile says why

    def apply(self, edit: Callable[[], ProfileText]) -> bool:
        """Run edit, which returns the changed text or raises ValueError. False if nothing changed."""
        if self.doc is None:
            return False
        changed = edit()
        if changed.text == self.doc.text:
            return False
        self.doc = changed
        self._load_hardware()
        self.changed.emit()
        self.edited.emit(changed.text)
        return True


@dataclass
class Entry:
    name: str
    fields: Any  # as in the file, also with errors
    group: str = ""


class EntriesEditor(SheetEditor):
    """Table of the signals or of the front ends."""

    selected = Signal()  # another row, or it can be moved elsewhere now

    SECTION = ""
    NAME = STATE = 0  # columns

    def __init__(self, model: ProfileModel, titles: tuple[str, ...], widths: tuple[int | None, ...], name: str) -> None:
        super().__init__()
        self.model = model
        self._selected: tuple[str, str] | None = None  # group and name; no name: its heading
        self._issues: dict[str, list[Issue]] = {}
        self.table = Sheet(titles, widths, name)
        self.table.itemSelectionChanged.connect(self._select)
        model.changed.connect(self._refill.start)

    # ---- For the subclass ----

    def _fill_rows(self) -> None:
        """Add the headings and, with _add_entry, the rows."""
        raise NotImplementedError

    def _show_options(self) -> None:
        """Settings of the selected row outside the table."""

    def _clean_name(self, text: str) -> str:
        """Raises ValueError if the name cannot be used."""
        raise NotImplementedError

    # ---- Filling ----

    def show_now(self, another: bool) -> None:
        """Fill at once, for the same file or for another one."""
        if another:
            self._selected = None
            self._say("")
            self.table.verticalScrollBar().setValue(0)
        self._fill()

    def _fill(self) -> None:
        self._refill.stop()
        column, scroll = self.clear_rows()
        if self.model.doc:
            self._fill_rows()
        self._show_states()
        self.table.blockSignals(False)
        self.table.verticalScrollBar().setValue(scroll)
        self._restore_selection()
        self.table.focus_column(column)
        self._update()

    def _add_entry(self, entry: Entry, cells: dict[int, QWidget]) -> None:
        row = self.table.add_row()
        self.rows.append(entry)
        for column, widget in cells.items():
            self.table.put(row, column, widget)
        state = QLabel(objectName="cell")
        state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.put(row, self.STATE, state)
        self.table.setRowHidden(row, entry.group in self._collapsed)

    def _name_cell(self, entry: Entry, hint: str) -> EntryEdit:
        edit = EntryEdit("Ad")
        edit.show_value(entry.name)
        edit.setToolTip(hint)
        edit.entered.connect(lambda text: self._rename(entry, edit, text))
        return edit

    def show_issues(self, issues: list[Issue]) -> None:
        self._issues = {}
        for issue in issues:
            section, name = place(issue)
            if section == self.SECTION:
                self._issues.setdefault(name, []).append(issue)
        if not self._refill.isActive():
            self._show_states()

    def _show_states(self) -> None:
        for row, entry in enumerate(self.rows):
            if entry is None:
                continue
            issues = self._issues.get(entry.name, [])
            worst = next((i.severity for i in issues if i.severity == ERROR), issues[0].severity if issues else None)
            text, color, fill = ISSUE_FILLS.get(worst, ("", "#16202B", "transparent"))
            label = self.table.cellWidget(row, self.STATE)
            label.setText(text)
            label.setToolTip("\n".join(map(issue_text, issues)))
            label.setStyleSheet(f"color: {color}; background: {fill}")

    # ---- Selection ----

    @property
    def current(self) -> Entry | None:
        if self._refill.isActive():
            return None  # the rows still show what was there before the last edit
        row = self.table.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) and self.table.selectedItems() else None

    def _select(self) -> None:
        row = self.table.currentRow()
        if row in self._headings:
            self._selected = self._headings[row], ""
        elif 0 <= row < len(self.rows):
            self._selected = self.rows[row].group, self.rows[row].name
        self._update()

    def _restore_selection(self) -> None:
        """Select the same row again, or the first one if it is gone."""
        rows = [row for row, entry in enumerate(self.rows) if entry and (entry.group, entry.name) == self._selected]
        rows += [row for row, group in self._headings.items() if (group, "") == self._selected]
        rows += [row for row, entry in enumerate(self.rows) if entry and entry.group not in self._collapsed]
        if rows:
            self._show_line(rows[0])
        else:
            self._selected = None

    def select(self, name: str) -> None:
        """Show the entry with this name."""
        if self._refill.isActive():
            self._fill()
        for row, entry in enumerate(self.rows):
            if entry and entry.name == name:
                self._show_line(row)
                self.table.setFocus()

    def _show_line(self, row: int) -> None:
        if self.table.isRowHidden(row):
            self._fold(self.rows[row].group, False)
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 0))
        self._select()

    def _update(self) -> None:
        self.table.show_active(self.current is not None)
        self._show_options()
        self.selected.emit()

    def neighbour(self, by: int) -> str | None:
        """Name of the entry that the selected one would change places with."""
        entry = self.current
        if entry is None:
            return None
        names = [other.name for other in self.rows if other and other.group == entry.group]
        index = names.index(entry.name) + by
        return names[index] if 0 <= index < len(names) else None

    # ---- Edits ----

    @property
    def entries(self) -> dict[str, Any]:
        return self.model.doc.sections[self.SECTION] if self.model.doc else {}

    def _apply(self, edit: Callable[[], ProfileText]) -> bool:
        try:
            done = self.model.apply(edit)
        except ValueError as error:
            self._say(f"Bu değişiklik yapılamadı: {error}")
            self._refill.start()
            return False
        if done:
            self._say("")
        return done

    def _replace(self, name: str, fields: dict[str, Any]) -> None:
        if name in self.entries:
            self._apply(lambda: self.model.doc.replace(self.SECTION, name, fields))

    def _rename(self, entry: Entry, edit: EntryEdit, text: str) -> None:
        try:
            name = self._clean_name(text)
            if name != entry.name and name in self.entries:
                raise ValueError(f"{name} adı zaten kullanılıyor")
        except ValueError as error:
            self._say(f"'{text}': {error}")
            edit.refuse()
            return
        self._say("")
        edit.show_value(name)
        if name != entry.name and self._apply(lambda: self.model.doc.rename(self.SECTION, entry.name, name)):
            if self._selected == (entry.group, entry.name):
                self._selected = entry.group, name

    def _insert(self, name: str, fields: dict[str, Any], group: str = "") -> None:
        """Add an entry below the selected one of its group, or at the end of the group, and offer to name it."""
        names = [entry.name for entry in self.rows if entry and entry.group == group]
        current = self.current
        after = current.name if current and current.group == group else names[-1] if names else None
        if self._apply(lambda: self.model.doc.insert(self.SECTION, name, fields, after)):
            self._selected = group, name
            self._fill()
            edit = self.table.cellWidget(self.table.currentRow(), self.NAME)
            edit.setFocus()
            edit.selectAll()

    def move(self, by: int) -> None:
        self._settle()
        name, other = self.current and self.current.name, self.neighbour(by)
        if other:
            self._apply(lambda: self.model.doc.move(self.SECTION, name, other))

    def remove(self) -> None:
        self._settle()
        entry = self.current
        if entry is None:
            return
        near = self.neighbour(1) or self.neighbour(-1) or ""
        if self._apply(lambda: self.model.doc.remove(self.SECTION, entry.name)):
            self._selected = entry.group, near


def with_palette(palette: QWidget, table: Sheet) -> QHBoxLayout:
    body = QHBoxLayout(spacing=6)
    body.addWidget(palette)
    body.addWidget(table, 1)
    return body
