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
ACCENT = "#0E7384"
AMBER_FILL = "#FFD98A"
RUNNING_FILL = "#AFDFE5"
NEUTRAL_FILL = "#EBEEF1"
TEXT_GREY = "#4F5D6B"
ORANGE = "#F07D00"
# Text and fill of a verdict, and the fill of one that comes from the steps below a heading.
VERDICT_FILLS = {Outcome.PASS: ("#14540B", "#77F25C", "#C6E0C0"), Outcome.FAIL: ("#5E0B0B", "#F56262", "#E6C2C2"),
                 Outcome.ERROR: ("#FFFFFF", "#B00000", "#8F4A4A"), Outcome.DONE: ("#4F4F4F", "#E0E0E0", "#EEEEEE")}
OUTCOME_COLORS = {Outcome.PASS: GREEN, Outcome.FAIL: RED, Outcome.ERROR: "#855000"}

STYLE = """
QWidget { font-family: "Segoe UI"; font-size: 15px; color: #16202B; }
QMainWindow, QScrollArea, #page { background: #EBEEF1; }
QDialog { background: #F4F6F8; }  /* also when the desktop has a dark theme */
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
QPushButton:focus { border: 2px solid #0E7384; }
QPushButton:disabled { color: #8A96A3; border-color: #D3DAE1; }
QPushButton[primary="true"] { background: #0E7384; border-color: #0E7384; color: #FFFFFF; }
QPushButton[primary="true"]:hover { background: #0A5663; }
QPushButton[primary="true"]:focus { border: 2px solid #16202B; }
QPushButton[primary="true"]:disabled { background: #9CC7CE; border-color: #9CC7CE; color: #FFFFFF; }
QPushButton:checked { background: #C5DDF3; border-color: #0E7384; }
#safe { min-height: 44px; padding: 0 20px; border: 0; background: #B13A08; color: #FFFFFF; font-weight: 700; }
#safe:hover { background: #8F2E05; }
#safe:focus { border: 2px solid #16202B; }
#safe:disabled { background: #DDB5A3; color: #FFFFFF; }

QDoubleSpinBox { min-height: 34px; padding: 0 8px; border: 1px solid #A9B5C1; border-radius: 4px;
                 background: #FFFFFF; }
QDoubleSpinBox:focus { border: 2px solid #0E7384; }
QDoubleSpinBox[pending="true"] { background: #FFD98A; border: 2px solid #855000; }
QDoubleSpinBox:disabled { background: #F3F5F7; color: #4F5D6B; }
QLineEdit { min-height: 34px; padding: 0 8px; border: 1px solid #A9B5C1; border-radius: 4px; background: #FFFFFF; }
QLineEdit:focus { border: 2px solid #0E7384; }
QLineEdit:disabled { background: #F3F5F7; color: #4F5D6B; }
QLineEdit[state="pending"] { background: #FFD98A; border: 2px solid #855000; }
QLineEdit[state="invalid"] { background: #FBE3E1; border: 2px solid #B3261E; }
QComboBox { min-height: 36px; padding: 0 10px; border: 1px solid #A9B5C1; border-radius: 4px; background: #FFFFFF; }
QComboBox:focus { border: 2px solid #0E7384; }
QComboBox:disabled { background: #F3F5F7; color: #4F5D6B; }
QComboBox::drop-down { border: 0; width: 30px; }
QComboBox::down-arrow { image: url("CHEVRON"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: #FFFFFF; selection-background-color: #C5DDF3; selection-color: #16202B; }


QTableWidget { border: 1px solid #D3DAE1; background: #FFFFFF; selection-background-color: #C5DDF3;
               selection-color: #16202B; outline: 0; }
QTableWidget::item { padding: 6px 8px; border-bottom: 1px solid #E6EAEE; }
QTableWidget::item:selected { background: #C5DDF3; color: #16202B; }
QHeaderView::section { background: #F3F5F7; color: #4F5D6B; font-size: 13px; font-weight: 600; padding: 8px;
                       border: 0; border-bottom: 1px solid #D3DAE1; }
#cell { padding: 0 8px; }
#handle { padding: 0 4px 0 8px; font-weight: 600; color: #4F5D6B; }
#note { font-size: 11px; color: #4F5D6B; }
#dropLine { background: #0E7384; }
QTreeWidget { border: 1px solid #D3DAE1; background: #FFFFFF; outline: 0; }
QTreeWidget::item { min-height: 28px; }
QTreeWidget::item:selected { background: #C5DDF3; color: #16202B; }
QTreeWidget:disabled { background: #F3F5F7; color: #8A96A3; }

#nav { background: #E4E6E8; border-right: 1px solid #C3C8CD; }
#nav QPushButton { min-height: 40px; padding: 0 12px; border: 0; border-left: 4px solid transparent; border-radius: 0;
                   text-align: left; background: transparent; color: #16202B; font-weight: 400; }
#nav QPushButton:hover { background: #D5D9DC; }
#nav QPushButton:focus { border: 2px solid #0E7384; }
#nav QPushButton:checked { background: #FFFFFF; border-left: 4px solid #F07D00; font-weight: 600; }
#nav QPushButton:disabled { background: transparent; color: #7F8D9B; }

/* The tests screen: dense, with docked panels. */
TestsPage QWidget { font-size: 13px; }
#dock { background: #F0F0F0; border: 1px solid #B9BEC3; }
#dockTitle { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #A2A2A2, stop:1 #BDBDBD); color: #16202B; padding: 2px 6px;
             font-size: 12px; }
#dockTitle[active="true"] { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #EDA235, stop:1 #E98600); color: #FFFFFF; }
#document { background: #FFFFFF; border: 1px solid #D0D3D6; border-bottom: 0; }
TestsPage QPushButton { min-height: 24px; padding: 0 10px; border-radius: 3px; font-weight: 400; }
TestsPage QLineEdit, TestsPage QComboBox, TestsPage QDoubleSpinBox { min-height: 24px; border-radius: 3px; padding: 0 6px; }
TestsPage QToolButton { min-height: 26px; min-width: 26px; border: 1px solid transparent; border-radius: 3px;
                        background: transparent; padding: 0 3px; }
TestsPage QToolButton:hover { background: #DDE2E6; }
TestsPage QToolButton:focus { border-color: #0E7384; }
TestsPage QToolButton:disabled { color: #8A96A3; }
#separator { background: #8A8F94; }
#stepsTab { background: #F0F0F0; }
#palette QToolButton:hover { background: #FFFFFF; border-color: #9AA1A8; }
#palette QToolButton:pressed { background: #C5DDF3; }
TestsPage QTabWidget::pane { border: 1px solid #D0D3D6; background: #FFFFFF; top: -1px; }
TestsPage QTabBar::tab { background: #F0F0F0; border: 1px solid #D0D3D6; padding: 4px 8px; margin-right: -1px; }
TestsPage QTabBar::tab:selected { background: #FFFFFF; border-bottom-color: #FFFFFF; }
TestsPage QTabBar::tab:focus { color: #0E7384; }
TestsPage QTableWidget, TestsPage QTreeWidget { border: 0; }
TestsPage QTableWidget::item { padding: 0 4px; border: 0; }
TestsPage #steps { border: 1px solid #9AA1A8; }
TestsPage #steps::item { padding: 0; }  /* Qt would shrink the widgets in the cells by it */
TestsPage QHeaderView::section { background: #FFFFFF; color: #16202B; padding: 4px; font-size: 13px; font-weight: 400;
                                 border: 0; border-right: 1px solid #E6E6E6; }
TestsPage QTreeWidget::item { min-height: 22px; }

/* A cell looks like text; in the selected row it shows that it can be edited. */
#steps QDoubleSpinBox, #steps QComboBox, #steps QLineEdit {
    min-height: 20px; margin: 0; padding: 0 3px; border: 1px solid transparent; border-radius: 0; background: transparent; }
#steps QDoubleSpinBox:disabled, #steps QComboBox:disabled, #steps QLineEdit:disabled { color: #16202B; }
#steps QComboBox::drop-down { width: 0; }
#steps QComboBox::down-arrow { image: none; }
#steps [active="true"] { border-color: #8FA3B5; background: #FFFFFF; }
#steps QComboBox[active="true"]::drop-down { width: 16px; }
#steps QComboBox[active="true"]::down-arrow { image: url("CHEVRON"); }
#steps QDoubleSpinBox:hover, #steps QComboBox:hover, #steps QLineEdit:hover { border-color: #8FA3B5; }
#steps QDoubleSpinBox:focus, #steps QComboBox:focus, #steps QLineEdit:focus { border: 1px solid #0E7384; background: #FFFFFF; }
#steps QDoubleSpinBox[pending="true"], #steps QLineEdit[state="pending"] { background: #FFD98A; border: 1px solid #855000; }
#steps QLineEdit[state="invalid"] { background: #FBE3E1; border: 1px solid #B3261E; }
#steps #cell { padding: 0 4px; }
#steps #handle { padding: 0; font-weight: 400; color: #16202B; }
#steps QToolButton { background: transparent; min-height: 18px; min-width: 18px; max-width: 18px; padding: 0; border: 0; font-size: 15px; }
#steps QToolButton:focus { border: 1px solid #0E7384; }
""".replace("CHEVRON", Path(__file__).with_name("chevron.svg").as_posix())

ICONS = {
    "connection": "M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0zM12 18v4",
    "profile": "M4 6h16M4 12h16M4 18h10",
    "live": "M3 13h4l3-8 4 14 3-6h4",
    "tests": "M5 12l4 4 10-10",
    "output": "M11 5H4v14h7",
    "input": "M13 5h7v14h-7",
    "wait": "M12 4a8 8 0 1 0 0 16a8 8 0 0 0 0-16",
    "setup": "M4 4h16v10H4z",
    "steps": "M4 4h16v16H4z",
    "teardown": "M4 10h16v10H4z",
    "case": "M5 4h14v16H5z",
    "opened": "M6 9l6 6 6-6",
    "closed": "M9 6l6 6-6 6",
    "broken": "M12 4l9 16H3zM12 10v5",
    "run": "M7 4l13 8-13 8z",
    "stop": "M6 6h12v12H6z",
    "new": "M6 3h8l5 5v13H6zM14 3v5h5",
    "folder": "M3 6h6l2 3h10v10H3z",
    "save": "M4 4h13l3 3v13H4zM8 4v5h7V4M8 20v-6h8v6",
    "undo": "M9 5L4 10l5 5M4 10h10a5 5 0 0 1 0 10h-3",
    "up": "M12 19V5M6 11l6-6 6 6",
    "down": "M12 5v14M6 13l6 6 6-6",
    "delete": "M5 7h14M9 7V4h6v3M7 7l1 13h8l1-13",
    "report": "M5 3h14v18H5zM9 16v-3M12 16V9M15 16v-5",
}
_FILLED = ("run", "stop")
_ACCENTS = {  # second path in orange, so that the kinds are easy to tell apart
    "setup": "M12 9v12M8 17l4 4 4-4",
    "steps": "M8 9h8M8 15h8",
    "teardown": "M12 3v12M8 11l4 4 4-4",
    "case": "M8 12l3 3 5-6",
    "output": "M9 12h11M16 8l4 4-4 4",
    "input": "M3 12h11M10 8l4 4-4 4",
    "wait": "M12 8v4l3 2",
}


def set_property(widget: QWidget, name: str, value: object) -> None:
    """Change a property the style sheet selects by; it reads properties only when a widget is polished."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def pixmap(name: str, color: str, size: int = 20, accent: str = ORANGE) -> QPixmap:
    second = f'<path d="{_ACCENTS[name]}" stroke="{accent}" stroke-width="2"/>' if name in _ACCENTS else ""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="{color if name in _FILLED else "none"}" '
           f'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="{ICONS[name]}"/>'
           f'{second}</svg>')
    result = QPixmap(2 * size, 2 * size)  # sharp up to 200 % display scaling
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    result.setDevicePixelRatio(2)
    return result


def icon(name: str, color: str = "#3F4C58") -> QIcon:
    result = QIcon()
    result.addPixmap(pixmap(name, color), QIcon.Mode.Normal)
    result.addPixmap(pixmap(name, "#A9B5C1", accent="#A9B5C1"), QIcon.Mode.Disabled)
    return result
