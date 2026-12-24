"""Start the desktop application: minihil-gui, or python -m minihil_gui."""

import argparse
import sys

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from .demo import DemoBoard, find_ports
from .window import MainWindow
from .worker import DeviceWorker


def build_window(demo: bool) -> MainWindow:
    if not demo:
        return MainWindow()
    worker = DeviceWorker(DemoBoard().open, find_ports, "Simulated board (demo): not a result of real hardware")
    return MainWindow(worker, notice="DEMO: simüle kart, gerçek kart yok")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="minihil-gui")
    parser.add_argument("--demo", action="store_true",
                        help="Use a simulated board with the loopback wires. No real port is opened")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("miniHIL")
    window = build_window(args.demo)
    window.remember_sizes(QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "miniHIL", "gui"))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
