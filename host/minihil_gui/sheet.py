"""Table whose cells are fields that look like text, and what the editors built on it share."""

from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QHBoxLayout, QLabel, QTableWidgetItem, QToolButton, QWidget
from shiboken6 import isValid

from .style import ACCENT, icon, pixmap, set_property
from .widgets import EntryEdit, NumberBox, Table

ROW_HEIGHT = 24
INDENT = 20  # px, of the rows under their heading


class Sheet(Table):
    """The first column numbers the rows. The fields of the selected row show that they can be edited."""

    def __init__(self, titles: tuple[str, ...], widths: tuple[int | None, ...], name: str) -> None:
        super().__init__(titles, widths)
        self.setObjectName("sheet")
        self.setAccessibleName(name)
        self.horizontalHeaderItem(0).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.verticalHeader().setMinimumSectionSize(ROW_HEIGHT)
        self._active: list[QWidget] = []

    def add_row(self, bold: bool = False) -> int:
        row = self.rowCount()
        self.insertRow(row)
        self.setRowHeight(row, ROW_HEIGHT)
        for column in range(self.columnCount()):
            self.setItem(row, column, QTableWidgetItem())
        number = self.item(row, 0)
        number.setText(str(row + 1))
        number.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        font = number.font()
        font.setBold(bold)
        number.setFont(font)
        return row

    def put(self, row: int, column: int, widget: QWidget) -> None:
        widget.installEventFilter(self)
        if isinstance(widget, NumberBox):
            widget.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setCellWidget(row, column, widget)

    def eventFilter(self, widget: QWidget, event: QEvent) -> bool:
        """A widget that gets the focus selects its row; a label does so on a click."""
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            place = self._place(widget)
            if place:
                if widget.focusPolicy() == Qt.FocusPolicy.NoFocus:
                    self.setFocus()  # a field that was being edited takes its text
                if place[0] != self.currentRow():
                    self.selectRow(place[0])
        return super().eventFilter(widget, event)

    def _place(self, widget: QWidget | None) -> tuple[int, int] | None:
        return next(((row, column) for row in range(self.rowCount()) for column in range(self.columnCount())
                     if widget and self.cellWidget(row, column) is widget), None)

    def show_active(self, active: bool) -> None:
        """Mark the fields of the selected row, or none."""
        for widget in self._active:
            if isValid(widget):
                set_property(widget, "active", False)
        widgets = [self.cellWidget(self.currentRow(), column) for column in range(self.columnCount())]
        self._active = [w for w in widgets if active and isinstance(w, (QComboBox, NumberBox, EntryEdit))]
        for widget in self._active:
            set_property(widget, "active", True)

    # ---- Filling again ----

    def clear_rows(self) -> tuple[int | None, int]:
        """Take all rows away. Returns the column with the focus and the scroll position. Signals stay blocked."""
        place = self._place(QApplication.focusWidget())
        if last := self.focusWidget():
            last.blockSignals(True)  # it reports its text when it goes, for a row that may be another one now
        scroll = self.verticalScrollBar().value()
        self.blockSignals(True)
        self.clearSpans()
        self.setRowCount(0)
        return place and place[1], scroll

    def focus_column(self, column: int | None) -> None:
        """Give the focus to a field of the selected row."""
        widget = self.cellWidget(self.currentRow(), column) if column is not None and self.currentRow() >= 0 else None
        if widget:
            widget.setFocus()


class SheetEditor(QWidget):
    """Editor around a sheet. An edit fills the sheet again soon after, by _fill()."""

    def __init__(self) -> None:
        super().__init__()
        self.message = QLabel(objectName="message", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.message.hide()
        self.table: Sheet  # made by the subclass
        self.rows: list[Any] = []  # by table row, each with the group it belongs to; None: a heading
        self._headings: dict[int, str] = {}  # table row -> group
        self._collapsed: set[str] = set()  # groups
        self._refill = QTimer(self, singleShot=True, interval=0)  # never inside a signal of a cell's own widget
        self._refill.timeout.connect(self._fill)

    def _fill(self) -> None:
        raise NotImplementedError

    # ---- Groups of rows under a heading ----

    def clear_rows(self) -> tuple[int | None, int]:
        self.rows, self._headings = [], {}
        return self.table.clear_rows()

    def add_heading(self, group: str, icon_name: str, title: str, count: int, end: int) -> int:
        """A row for the title of a group with count rows; it covers the columns before end."""
        row = self.table.add_row(bold=True)
        self.rows.append(None)
        self._headings[row] = group
        self.table.setSpan(row, 1, 1, end - 1)
        name = RowName(icon_name, ACCENT, title, bold=True)
        name.fold.setEnabled(bool(count))
        name.fold.clicked.connect(lambda: self._fold(group, group not in self._collapsed))
        self.table.put(row, 1, name)
        self._show_fold(row)
        return row

    def _fold(self, group: str, collapsed: bool) -> None:
        """Hide or show the rows of a group."""
        (self._collapsed.add if collapsed else self._collapsed.discard)(group)
        heading = next(row for row, name in self._headings.items() if name == group)
        for row, entry in enumerate(self.rows):
            if entry and entry.group == group:
                self.table.setRowHidden(row, collapsed)
        self._show_fold(heading)
        if collapsed and self.table.isRowHidden(max(self.table.currentRow(), 0)):
            self.table.selectRow(heading)

    def _show_fold(self, row: int) -> None:
        name, collapsed = self.table.cellWidget(row, 1), self._headings[row] in self._collapsed
        name.fold.setIcon(icon("closed" if collapsed or not name.fold.isEnabled() else "opened"))
        name.fold.setAccessibleName(f"{name.text()}: {'göster' if collapsed else 'gizle'}")

    # ---- Edits ----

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

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))


class RowName(QWidget):
    """What a row is: an icon and a text, for a heading in bold and after an arrow that folds its steps."""

    def __init__(self, icon_name: str, color: str, text: str, bold: bool = False) -> None:
        super().__init__()
        row = QHBoxLayout(self, spacing=4)
        row.setContentsMargins(2 if bold else INDENT + 2, 0, 0, 0)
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
