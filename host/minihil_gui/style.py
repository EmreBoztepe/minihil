"""Colours and widget styles of the interface design (docs/IMPLEMENTATION_PLAN.md, K17)."""

from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from minihil.runner import Outcome

GREEN = "#0F6E3F"
RED = "#B3261E"
GREY = "#A9B5C1"
BLUE = "#0B5CAD"
AMBER_FILL = "#FFD98A"
NEUTRAL_FILL = "#EBEEF1"
TEXT_GREY = "#4F5D6B"
OUTCOME_COLORS = {Outcome.PASS: GREEN, Outcome.FAIL: RED, Outcome.ERROR: "#855000"}

STYLE = """
QWidget { font-family: "Segoe UI"; font-size: 15px; color: #16202B; }
QMainWindow, QScrollArea, #page { background: #EBEEF1; }
QLabel { background: transparent; }

#header { background: #FFFFFF; border-bottom: 1px solid #D3DAE1; }
#brand { font-size: 18px; font-weight: 700; }
#muted { color: #4F5D6B; }
#notice { padding: 6px 12px; border-radius: 4px; font-weight: 600; background: #7A3E9D; color: #FFFFFF; }
#outputs { padding: 6px 12px; border-radius: 4px; font-weight: 600; }
#title { font-size: 24px; font-weight: 600; }
#cardTitle { font-size: 16px; font-weight: 600; }
#card { background: #FFFFFF; border: 1px solid #D3DAE1; border-radius: 6px; }
#message { color: #B3261E; font-weight: 600; }
#warning { color: #855000; }
#signal { font-family: "Consolas"; }
#value { font-size: 18px; font-weight: 600; }
#columnTitle { font-size: 13px; font-weight: 600; color: #4F5D6B; }
#plotTitle { font-size: 14px; font-weight: 600; }

QPushButton { min-height: 36px; padding: 0 16px; border: 1px solid #A9B5C1; border-radius: 4px;
              background: #FFFFFF; font-weight: 600; }
QPushButton:hover { background: #F3F5F7; }
QPushButton:focus { border: 2px solid #0B5CAD; }
QPushButton:disabled { color: #8A96A3; border-color: #D3DAE1; }
QPushButton[primary="true"] { background: #0B5CAD; border-color: #0B5CAD; color: #FFFFFF; }
QPushButton[primary="true"]:hover { background: #084785; }
QPushButton[primary="true"]:focus { border: 2px solid #16202B; }
QPushButton[primary="true"]:disabled { background: #9DBEDE; border-color: #9DBEDE; color: #FFFFFF; }
QPushButton:checked { background: #DCEAF8; border-color: #0B5CAD; }
#safe { min-height: 44px; padding: 0 20px; border: 0; background: #B13A08; color: #FFFFFF; font-weight: 700; }
#safe:hover { background: #8F2E05; }
#safe:focus { border: 2px solid #16202B; }
#safe:disabled { background: #DDB5A3; color: #FFFFFF; }

QDoubleSpinBox { min-height: 34px; padding: 0 8px; border: 1px solid #A9B5C1; border-radius: 4px;
                 background: #FFFFFF; }
QDoubleSpinBox:focus { border: 2px solid #0B5CAD; }
QDoubleSpinBox[pending="true"] { background: #FFD98A; border: 2px solid #855000; }
QDoubleSpinBox:disabled { background: #F3F5F7; color: #4F5D6B; }
QLineEdit { min-height: 34px; padding: 0 8px; border: 1px solid #A9B5C1; border-radius: 4px; background: #FFFFFF; }
QLineEdit:focus { border: 2px solid #0B5CAD; }
QLineEdit:disabled { background: #F3F5F7; color: #4F5D6B; }
QComboBox { min-height: 36px; padding: 0 10px; border: 1px solid #A9B5C1; border-radius: 4px; background: #FFFFFF; }
QComboBox:focus { border: 2px solid #0B5CAD; }
QComboBox:disabled { background: #F3F5F7; color: #4F5D6B; }
QComboBox::drop-down { border: 0; width: 30px; }
QComboBox::down-arrow { image: url("CHEVRON"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: #FFFFFF; selection-background-color: #DCEAF8; selection-color: #16202B; }

QDoubleSpinBox[inCell="true"], QComboBox[inCell="true"] { min-height: 28px; margin: 4px 3px; padding: 0 6px; }
QComboBox[inCell="true"]::drop-down { width: 20px; }

QTableWidget { border: 1px solid #D3DAE1; background: #FFFFFF; selection-background-color: #DCEAF8;
               selection-color: #16202B; outline: 0; }
QTableWidget::item { padding: 6px 8px; border-bottom: 1px solid #E6EAEE; }
#steps::item { padding: 0; }  /* Qt would shrink the widgets in the cells by it */
QTableWidget::item:selected { background: #DCEAF8; color: #16202B; }
QHeaderView::section { background: #F3F5F7; color: #4F5D6B; font-size: 13px; font-weight: 600; padding: 8px;
                       border: 0; border-bottom: 1px solid #D3DAE1; }
#cell { padding: 0 8px; }
#handle { padding: 0 4px 0 8px; font-weight: 600; color: #4F5D6B; }
#dropLine { background: #0B5CAD; }

#nav { background: #1D2935; }
#nav QPushButton { min-height: 44px; padding: 0 14px; border: 0; border-radius: 4px; text-align: left;
                   background: transparent; color: #D6DEE6; font-weight: 400; }
#nav QPushButton:hover { background: #2A3947; }
#nav QPushButton:focus { border: 2px solid #D6DEE6; }
#nav QPushButton:checked { background: #0B5CAD; color: #FFFFFF; font-weight: 600; }
#nav QPushButton:disabled { background: transparent; color: #7F8D9B; }
""".replace("CHEVRON", Path(__file__).with_name("chevron.svg").as_posix())

ICONS = {
    "connection": "M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0zM12 18v4",
    "profile": "M4 6h16M4 12h16M4 18h10",
    "live": "M3 13h4l3-8 4 14 3-6h4",
    "tests": "M5 12l4 4 10-10",
}


def set_property(widget: QWidget, name: str, value: object) -> None:
    """Change a property the style sheet selects by; it reads properties only when a widget is polished."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def icon(name: str) -> QIcon:
    result = QIcon()
    for mode, color in ((QIcon.Mode.Normal, "#FFFFFF"), (QIcon.Mode.Disabled, "#7F8D9B")):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
               f'stroke-width="2" stroke-linecap="round"><path d="{ICONS[name]}"/></svg>')
        pixmap = QPixmap(40, 40)  # drawn at 20 px, sharp up to 200 % display scaling
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(QByteArray(svg.encode())).render(painter)
        painter.end()
        result.addPixmap(pixmap, mode)
    return result
