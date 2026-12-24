"""Small widgets shared by the screens."""

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import QDoubleSpinBox, QFrame, QLabel, QSlider, QVBoxLayout, QWidget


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
        self.lineEdit().textEdited.connect(lambda text: self._mark(text != self.textFromValue(self.value())))
        self.editingFinished.connect(lambda: self._mark(False))

    def _mark(self, pending: bool) -> None:
        if pending != bool(self.property("pending")):
            self.setProperty("pending", pending)
            self.style().unpolish(self)  # a style sheet reads the property only when polished
            self.style().polish(self)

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
