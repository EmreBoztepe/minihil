"""Small widgets shared by the screens."""

from PySide6.QtCore import QLocale, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QDoubleSpinBox, QFrame, QHeaderView, QLabel, QLineEdit
from PySide6.QtWidgets import QSlider, QSplitter, QSplitterHandle, QTableWidget, QToolButton, QVBoxLayout, QWidget

from .style import ACCENT, GREY, icon, set_property


class Card(QFrame):
    def __init__(self, title: str = "") -> None:
        super().__init__(objectName="card")
        self.box = QVBoxLayout(self, spacing=12)
        self.box.setContentsMargins(16, 16, 16, 16)
        if title:
            self.box.addWidget(QLabel(title, objectName="cardTitle"))


class Dock(QFrame):
    """A panel under a thin title bar; the bar of the main panel has the accent colour."""

    def __init__(self, title: str, active: bool = False) -> None:
        super().__init__(objectName="dock")
        outer = QVBoxLayout(self, spacing=0)
        outer.setContentsMargins(1, 1, 1, 1)
        bar = QLabel(title, objectName="dockTitle")
        bar.setProperty("active", active)
        self.box = QVBoxLayout(spacing=6)
        self.box.setContentsMargins(6, 6, 6, 6)
        outer.addWidget(bar)
        outer.addLayout(self.box, 1)


def tool_button(name: str, hint: str, color: str = "#3F4C58") -> QToolButton:
    """Button of a tool bar: an icon with a hint."""
    button = QToolButton(toolTip=hint, accessibleName=hint, icon=icon(name, color))
    button.setIconSize(QSize(18, 18))
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # a click ends the entry in another field
    return button


def separator() -> QFrame:
    line = QFrame(objectName="separator")
    line.setFixedSize(1, 22)
    return line


class Page(QWidget):
    """A screen: the page colour, a margin and cards below each other."""

    def __init__(self) -> None:
        super().__init__(objectName="page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.box = QVBoxLayout(self, spacing=16)
        self.box.setContentsMargins(20, 20, 20, 20)


class NumberBox(QDoubleSpinBox):
    """Number entry with a decimal point; a comma is taken as one too, never as a thousands separator.

    The value changes on Enter or when the field is left, not with every key. Until then the field is
    marked (style property "pending"). The mouse wheel scrolls the page: it must not change what
    drives an ECU.
    """

    def __init__(self, low: float, high: float, decimals: int, name: str) -> None:
        super().__init__(accessibleName=name, decimals=decimals, minimum=low, maximum=high)
        self.setLocale(QLocale.c())
        self.setKeyboardTracking(False)
        self.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.lineEdit().textEdited.connect(self._typed)
        self.editingFinished.connect(lambda: self._mark(False))

    def _typed(self, text: str) -> None:
        self._mark(text != f"{self.prefix()}{self.textFromValue(self.value())}{self.suffix()}")

    def _mark(self, pending: bool) -> None:
        set_property(self, "pending", pending)

    def textFromValue(self, value: float) -> str:
        return f"{value:.10g}"

    def valueFromText(self, text: str) -> float:
        return super().valueFromText(text.replace(",", "."))

    def validate(self, text: str, position: int) -> object:
        return super().validate(text.replace(",", "."), position)

    def wheelEvent(self, event) -> None:
        event.ignore()


class EntryEdit(QLineEdit):
    """Text entry that is taken on Enter or when the field is left, and marked until then, like NumberBox.

    The receiver of entered calls show_value with what it took, or refuse. A refused text stays for
    correction while the field has the focus; without it the last value comes back, so that the field
    never shows something that does not hold.
    """

    entered = Signal(str)

    def __init__(self, name: str) -> None:
        super().__init__(accessibleName=name)
        self._value = ""
        self._leaving = False
        self.textEdited.connect(lambda text: self._mark("pending" if text != self._value else ""))
        self.editingFinished.connect(self.commit)

    def show_value(self, text: str) -> None:
        self._value = text
        self.setText(text)
        self.setCursorPosition(0)
        self._mark("")

    def refuse(self) -> None:
        if self.hasFocus() and not self._leaving:
            self._mark("invalid")
        else:
            self.show_value(self._value)

    def commit(self, leaving: bool = False) -> None:
        self._leaving = leaving
        text = self.text().strip()
        if text == self._value:
            self.show_value(text)
        else:
            self.entered.emit(text)

    def _mark(self, state: str) -> None:
        set_property(self, "state", state)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)  # reports a refused text no second time
        if self.property("state") == "invalid" and event.reason() != Qt.FocusReason.PopupFocusReason:
            self.show_value(self._value)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.show_value(self._value)
        else:
            super().keyPressEvent(event)


class Slider(QSlider):
    """Horizontal slider that leaves the mouse wheel to the page."""

    def __init__(self, steps: int, name: str) -> None:
        super().__init__(Qt.Orientation.Horizontal, accessibleName=name, maximum=steps)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event) -> None:
        event.ignore()


class ComboBox(QComboBox):
    """Drop-down that leaves the mouse wheel to the page."""

    def __init__(self, name: str) -> None:
        super().__init__(accessibleName=name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def show_items(self, items: list[tuple[str, object]], current: object) -> None:
        """Texts with their data. A current value that is none of them is shown, but cannot be chosen again."""
        self.clear()
        for text, data in items:
            self.addItem(text, data)
        index = next((i for i, (_, data) in enumerate(items) if data == current), -1)
        self.setPlaceholderText("" if current in (None, "") else f"{current} (geçersiz)")
        self.setCurrentIndex(index)

    def wheelEvent(self, event) -> None:
        event.ignore()


class ShortCombo(ComboBox):
    """Shows the data of the chosen item when it is closed; the list says more about each."""

    def initStyleOption(self, option) -> None:
        super().initStyleOption(option)
        if self.currentIndex() >= 0:
            option.currentText = self.currentData() or ""


class _Header(QHeaderView):
    """A column without a title shares the title of the column before it."""

    def _titled(self, column: int) -> bool:
        return bool(self.model().headerData(column, self.orientation()))

    def paintSection(self, painter, rect: QRect, column: int) -> None:
        first = column if self._titled(column) else column - 1
        if first + 1 < self.count() and not self._titled(first + 1):
            rect = QRect(self.sectionViewportPosition(first), rect.y(),
                         self.sectionSize(first) + self.sectionSize(first + 1), rect.height())
        super().paintSection(painter, rect, first)


class Table(QTableWidget):
    """Table whose columns the user can resize. One column takes what the others leave when the table is resized."""

    def __init__(self, titles: tuple[str, ...], widths: tuple[int | None, ...]) -> None:
        """widths in px; None for the column that takes the rest."""
        super().__init__(0, len(titles))
        self._rest = widths.index(None)
        self._shown_width = 0
        self._missing = 0  # by which the columns are wider than the table, because the rest cannot shrink more
        header = _Header(Qt.Orientation.Horizontal, self)
        self.setHorizontalHeader(header)
        self.setHorizontalHeaderLabels(titles)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        header.setMinimumSectionSize(40)
        for column, width in enumerate(widths):
            if width is not None:
                self.setColumnWidth(column, width)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(38)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setShowGrid(False)
        self.setMinimumHeight(130)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = self.viewport().width()
        # The first time the columns fill the table, later the difference keeps what the user has set.
        change = width - (self._shown_width or self.horizontalHeader().length())
        self._shown_width = width
        wanted = self.columnWidth(self._rest) + change - self._missing
        self.setColumnWidth(self._rest, max(wanted, 120))
        self._missing = max(120 - wanted, 0)


class Splitter(QSplitter):
    """Widgets with a handle between them that the user can drag."""

    def __init__(self, orientation: Qt.Orientation, *widgets: QWidget, sizes: tuple[int, ...]) -> None:
        super().__init__(orientation, childrenCollapsible=False, handleWidth=8)
        for number, (widget, size) in enumerate(zip(widgets, sizes)):
            self.addWidget(widget)
            self.setStretchFactor(number, size)
        self.setSizes([size * 1000 for size in sizes])  # only the proportion counts

    def createHandle(self) -> QSplitterHandle:
        return _SplitterHandle(self.orientation(), self)


class _SplitterHandle(QSplitterHandle):
    """A thin line in a handle that is wide enough to grab."""

    def __init__(self, orientation: Qt.Orientation, parent: Splitter) -> None:
        super().__init__(orientation, parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)  # paint again when the mouse comes and goes
        self.setToolTip("Boyutlandırmak için sürükle")

    def paintEvent(self, event) -> None:
        line = QRect(0, 0, 4, 48) if self.orientation() is Qt.Orientation.Horizontal else QRect(0, 0, 48, 4)
        line.moveCenter(self.rect().center())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ACCENT if self.underMouse() else GREY))
        painter.drawRoundedRect(line, 2, 2)
