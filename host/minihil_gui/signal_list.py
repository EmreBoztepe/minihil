"""Signals of a test's profile: drag one between the steps to make a step of it."""

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from minihil.config.testcase import EXPECT, SET, Target

from .style import ACCENT, ORANGE, icon

_GROUPS = {SET: "Çıkışlar", EXPECT: "Girişler"}
_ICONS = {SET: "output", EXPECT: "input"}
_HINTS = {SET: "Sürükle: bu çıkışı süren bir adım ekler", EXPECT: "Sürükle: bu girişi ölçen bir adım ekler"}


class SignalList(QWidget):
    chosen = Signal(str, str)  # kind of the step and name of the signal: double click or Enter
    dragged = Signal(QPoint)  # global position
    dropped = Signal(str, str, QPoint)

    def __init__(self) -> None:
        super().__init__()
        box = QVBoxLayout(self, spacing=8)
        box.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit(placeholderText="Filtre yaz…", accessibleName="Sinyal ara", clearButtonEnabled=True)
        self.tree = _Tree(self)
        self.tree.setAccessibleName("Profildeki sinyaller")
        self.search.textChanged.connect(self._filter)
        self.tree.itemActivated.connect(self._activate)
        box.addWidget(self.search)
        box.addWidget(self.tree, 1)
        box.addWidget(QLabel("Adımların arasına sürükle veya çift tıkla.", objectName="muted", wordWrap=True))

    def show_targets(self, writable: dict[str, Target], readable: dict[str, Target]) -> None:
        self.tree.clear()
        for kind, targets in ((SET, writable), (EXPECT, readable)):
            group = QTreeWidgetItem(self.tree, [_GROUPS[kind]])
            group.setFlags(Qt.ItemFlag.ItemIsEnabled)
            font = group.font(0)
            font.setBold(True)
            group.setFont(0, font)
            group.setIcon(0, icon("folder", ORANGE))
            for name, target in targets.items():
                item = QTreeWidgetItem(group, [name])
                item.setIcon(0, icon(_ICONS[kind], ACCENT))
                item.setData(0, Qt.ItemDataRole.UserRole, (kind, name))
                unit = f", {target.unit}" if target.unit else ""
                item.setToolTip(0, f"{name} ({target.bound.signal.pin}{unit})\n{_HINTS[kind]}")
            group.setExpanded(True)
        self._filter(self.search.text())

    def _filter(self, text: str) -> None:
        for number in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(number)
            for item in map(group.child, range(group.childCount())):
                item.setHidden(text.strip().casefold() not in item.text(0).casefold())

    def _activate(self, item: QTreeWidgetItem) -> None:
        if signal := _signal(item):
            self.chosen.emit(*signal)


class _Tree(QTreeWidget):
    """Reports a drag of a signal itself, like the handles of the steps do."""

    def __init__(self, owner: SignalList) -> None:
        super().__init__(headerHidden=True, indentation=14)
        self._owner = owner
        self._signal: tuple[str, str] | None = None
        self._start = QPoint()
        self._dragging = False

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        item = self.itemAt(event.position().toPoint())
        self._signal = _signal(item) if item and event.button() == Qt.MouseButton.LeftButton else None
        self._start, self._dragging = event.globalPosition().toPoint(), False

    def mouseMoveEvent(self, event) -> None:
        if self._signal is None:
            super().mouseMoveEvent(event)
            return
        position = event.globalPosition().toPoint()
        if not self._dragging and (position - self._start).manhattanLength() >= QApplication.startDragDistance():
            self._dragging = True
            self.viewport().setCursor(Qt.CursorShape.DragCopyCursor)
        if self._dragging:
            self._owner.dragged.emit(position)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        signal, dragging = self._signal, self._dragging
        self._signal, self._dragging = None, False
        if dragging:
            self.viewport().unsetCursor()
            self._owner.dropped.emit(*signal, event.globalPosition().toPoint())


def _signal(item: QTreeWidgetItem) -> tuple[str, str] | None:
    data = item.data(0, Qt.ItemDataRole.UserRole)
    return tuple(data) if data else None
