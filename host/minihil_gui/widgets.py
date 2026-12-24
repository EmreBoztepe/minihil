"""Small widgets shared by the screens."""

from PySide6.QtCore import QLocale, QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QDoubleSpinBox, QFrame, QLabel, QSlider
from PySide6.QtWidgets import QSplitter, QSplitterHandle, QTableWidget, QVBoxLayout, QWidget

from .style import BLUE, GREY, set_property


class Card(QFrame):
    def __init__(self, title: str = "") -> None:
        super().__init__(objectName="card")
        self.box = QVBoxLayout(self, spacing=12)
        self.box.setContentsMargins(16, 16, 16, 16)
        if title:
            self.box.addWidget(QLabel(title, objectName="cardTitle"))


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


class Table(QTableWidget):
    """Table whose columns the user can resize. One column takes what the others leave when the table is resized."""

    def __init__(self, titles: tuple[str, ...], widths: tuple[int | None, ...]) -> None:
        """widths in px; None for the column that takes the rest."""
        super().__init__(0, len(titles))
        self._rest = widths.index(None)
        self._shown_width = 0
        self.setHorizontalHeaderLabels(titles)
        header = self.horizontalHeader()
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
        self.setColumnWidth(self._rest, max(self.columnWidth(self._rest) + change, 120))


class Splitter(QSplitter):
    """Widgets with a handle between them that the user can drag."""

    def __init__(self, orientation: Qt.Orientation, *widgets: QWidget, sizes: tuple[int, ...]) -> None:
        super().__init__(orientation, childrenCollapsible=False, handleWidth=16)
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
        painter.setBrush(QColor(BLUE if self.underMouse() else GREY))
        painter.drawRoundedRect(line, 2, 2)
