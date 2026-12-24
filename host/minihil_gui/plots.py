"""History graphs of the measured signals."""

from collections import deque
from math import isnan, nan

import pyqtgraph as pg
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from minihil.config import BoundSignal
from minihil.protocol import ADC_IN, FREQ_IN, GPIO_IN

HISTORY_S = 30
_COLORS = ("#0B5CAD", "#A34700", "#0F6E3F", "#7A3E9D")


class SignalPlot(QWidget):
    """One input over the last HISTORY_S seconds; a frequency input has a second graph for its duty."""

    def __init__(self, bound: BoundSignal, unit: str) -> None:
        super().__init__()
        kind, color = bound.channel.type, _COLORS[bound.channel.index // 2 % len(_COLORS)]
        title = f"{bound.name} ({unit})" if unit else bound.name
        if kind == ADC_IN:  # the whole range of the input: noise must not look like a signal
            low, high = sorted((bound.scale.value(0), bound.scale.value(bound.scale.max_count)))
            margin = 0.05 * (high - low)
            self.graphs = [Graph(title, color, 180, (low - margin, high + margin))]
        elif kind == GPIO_IN:
            self.graphs = [Graph(title, color, 120, (-0.2, 1.2), [(0, "low"), (1, "high")])]
        else:
            self.graphs = [Graph(title, color, 180)]
        if kind == FREQ_IN:
            self.graphs.append(Graph(f"{bound.name} duty (%)", color, 130, (-5, 105),
                                     [(0, "0"), (50, "50"), (100, "100")]))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        box = QVBoxLayout(self, spacing=8)
        box.setContentsMargins(0, 0, 0, 0)
        for graph in self.graphs:
            box.addWidget(graph)

    def add(self, time: float, values: tuple[float | None, ...]) -> None:
        for graph, value in zip(self.graphs, values, strict=True):
            graph.add(time, value)

    def redraw(self) -> None:
        for graph in self.graphs:
            graph.redraw()


class Graph(QWidget):
    """One line. None is a gap, not a zero. Without a y range the graph grows from 0 with its values."""

    def __init__(self, title: str, color: str, height: int, y_range: tuple[float, float] | None = None,
                 y_ticks: list[tuple[float, str]] | None = None) -> None:
        super().__init__()
        self._points: deque[tuple[float, float]] = deque()
        self._grows = y_range is None
        view = self._view = _View(background="#FFFFFF")
        view.setFixedHeight(height)
        view.setMenuEnabled(False)
        view.setMouseEnabled(False, False)
        view.hideButtons()
        view.showGrid(y=True, alpha=0.15)
        view.setXRange(-HISTORY_S, 0, padding=0)
        view.getAxis("bottom").setTicks([[(-HISTORY_S, f"-{HISTORY_S} s"), (-HISTORY_S / 2, f"-{HISTORY_S // 2} s"),
                                          (0, "şimdi")]])
        for side in ("left", "bottom"):
            view.getAxis(side).setTextPen("#4F5D6B")
            view.getAxis(side).setPen("#D3DAE1")
        view.getAxis("left").setWidth(56)
        view.getAxis("bottom").setStyle(hideOverlappingLabels=False)  # keeps the labels at both ends
        view.getPlotItem().layout.setContentsMargins(0, 6, 24, 0)
        if y_range:
            view.setYRange(*y_range, padding=0)
        if y_ticks:
            view.getAxis("left").setTicks([y_ticks])
        self.curve = view.plot(pen=pg.mkPen(color, width=2), connect="finite", antialias=True)

        box = QVBoxLayout(self, spacing=4)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(QLabel(title, objectName="plotTitle"))
        box.addWidget(view)

    def add(self, time: float, value: float | None) -> None:
        self._points.append((time, nan if value is None else value))
        while self._points[0][0] < time - HISTORY_S:
            self._points.popleft()

    def redraw(self) -> None:
        if not self._points:
            return
        now = self._points[-1][0]
        values = [value for _, value in self._points]
        self.curve.setData([time - now for time, _ in self._points], values)
        if self._grows:
            top = max((value for value in values if not isnan(value)), default=0)
            self._view.setYRange(0, top * 1.1 or 1, padding=0)


class _View(pg.PlotWidget):
    def wheelEvent(self, event) -> None:
        event.ignore()  # scrolls the page
