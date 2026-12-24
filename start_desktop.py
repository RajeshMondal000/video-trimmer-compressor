"""Entry point for the Video Trimmer & Compressor desktop shell."""
from __future__ import annotations

import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from desktop_app import __version__
from desktop_app.main_window import MainWindow
from desktop_app.styles import APP_STYLESHEET


def main() -> int:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Video Trimmer & Compressor")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Video Trimmer & Compressor")
    app.setStyle("Fusion")
    app.setStyleSheet(APP_STYLESHEET)

    try:
        window = MainWindow()
        window.show()
        window.open_paths(app.arguments()[1:])
    except Exception as exc:
        details = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        QMessageBox.critical(None, "Application startup failed", details)
        return 1
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
