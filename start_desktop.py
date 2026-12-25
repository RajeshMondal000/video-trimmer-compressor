"""Entry point for the Video Trimmer & Compressor desktop shell."""
from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from desktop_app import __version__
from desktop_app.main_window import MainWindow
from desktop_app.runtime import bundle_root, data_dir, find_tool
from desktop_app.styles import APP_STYLESHEET


def setup_logging() -> None:
    """A windowed EXE has no console, so errors go to a log file."""
    try:
        data_dir().mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=data_dir() / "app.log", filemode="w",
                            encoding="utf-8", level=logging.INFO)
    except OSError:
        pass

    def report(kind, value, trace) -> None:
        logging.error("Unhandled error", exc_info=(kind, value, trace))
        if QApplication.instance():
            QMessageBox.warning(None, "Unexpected error", f"{kind.__name__}: {value}")

    sys.excepthook = report


def play_test_clip(mpv, ffmpeg) -> None:
    """Decode a real file with the bundled libmpv."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        clip = str(Path(folder) / "test.mp4")
        subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc=d=5",
                        "-c:v", "mpeg4", clip], check=True, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=60)
        player = mpv.MPV(vo="null", ao="null")
        try:
            player.play(clip)
            deadline = time.monotonic() + 20
            while (player.time_pos or 0) < 0.5:
                if time.monotonic() > deadline:
                    raise RuntimeError("libmpv did not play the test clip")
                time.sleep(0.1)
        finally:
            player.terminate()


def self_test() -> int:
    """Used by build.py: are the bundled FFmpeg and libmpv usable?"""
    try:
        for name in ("ffmpeg", "ffprobe"):
            tool = find_tool(name)
            if not tool or bundle_root() not in Path(tool).parents:
                raise RuntimeError(f"{name} is not bundled")
            subprocess.run([tool, "-version"], check=True, capture_output=True,
                           stdin=subprocess.DEVNULL)
        from desktop_app.player.mpv_runtime import load_mpv_module
        play_test_clip(load_mpv_module(), find_tool("ffmpeg"))
    except Exception:
        logging.exception("Self-test failed")
        return 1
    return 0


def main() -> int:
    setup_logging()
    if "--self-test" in sys.argv:
        return self_test()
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
        logging.exception("Startup failed")
        details = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        QMessageBox.critical(None, "Application startup failed", details)
        return 1
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
