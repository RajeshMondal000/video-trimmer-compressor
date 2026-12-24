"""The existing web editor, embedded with Qt WebEngine."""
from __future__ import annotations

import html
import os
import threading
from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)


class EditorPage(QWidget):
    home_requested = Signal()
    player_requested = Signal()
    open_in_player = Signal(str)
    _imported = Signal(str, str)  # url, error (emitted from the copy thread)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._server = None
        self._source: Path | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 8, 8, 0)
        for text, signal in (("Home", self.home_requested), ("Back to Player", self.player_requested)):
            button = QPushButton(text)
            button.setObjectName("secondaryButton")
            button.clicked.connect(signal.emit)
            bar.addWidget(button)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        bar.addWidget(self.status, 1)
        layout.addLayout(bar)
        # Created before the window is shown, so Qt does not rebuild the native
        # window later (which would detach the embedded mpv video).
        self.view = QWebEngineView(self)
        self.view.loadFinished.connect(self._loaded)
        layout.addWidget(self.view, 1)
        QWebEngineProfile.defaultProfile().downloadRequested.connect(self._download)
        self._imported.connect(self._show_imported)

    def _start(self) -> bool:
        if self._server is None:
            try:
                from desktop_app.editor.server import EditorServer
                self._server = EditorServer()
            except Exception as exc:
                self.view.setHtml(f"<h2>The editor could not start</h2><p>{html.escape(str(exc))}</p>")
                return False
        return True

    def activate(self) -> None:
        if self.view.url().isEmpty() and self._start():
            self.view.load(QUrl(self._server.url()))

    def load_file(self, path: Path) -> None:
        path = Path(path)
        if path == self._source or not self._start():
            return  # already open: keep the current edits
        if self._source is not None and QMessageBox.question(
                self, "Replace video?", "Discard the current edit and open this video?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self._source = path
        self.status.setText(f"Loading {path.name}…")

        def work() -> None:
            try:
                self._imported.emit(self._server.import_file(path), "")
            except OSError as exc:
                self._imported.emit("", str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _show_imported(self, url: str, error: str) -> None:
        if error:
            self._source = None
            self.status.setText("")
            QMessageBox.warning(self, "Could not open in editor", error)
            return
        self.status.setText(self._source.name)
        self.view.load(QUrl(url))

    def _loaded(self, ok: bool) -> None:
        if not ok:
            self.status.setText("The editor page failed to load.")

    def hideEvent(self, event) -> None:  # noqa: N802
        self.view.page().runJavaScript("document.querySelectorAll('video').forEach(v => v.pause())")
        super().hideEvent(event)

    def _download(self, item: QWebEngineDownloadRequest) -> None:
        folder = self._source.parent if self._source else Path.home() / "Videos"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save exported video", str(folder / item.downloadFileName()))
        if not chosen:
            item.cancel()
            return
        target = Path(chosen)
        if self._source and target.exists() and self._source.exists() \
                and os.path.samefile(target, self._source):
            item.cancel()
            QMessageBox.warning(self, "Choose another name", "The original file is never overwritten.")
            return
        item.setDownloadDirectory(str(target.parent))
        item.setDownloadFileName(target.name)

        def finished() -> None:
            if not item.isFinished():
                return
            if item.state() != QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
                QMessageBox.warning(self, "Save failed", item.interruptReasonString())
            elif QMessageBox.question(self, "Export saved", "Open it in the Player?") \
                    == QMessageBox.StandardButton.Yes:
                self.open_in_player.emit(str(target))

        item.isFinishedChanged.connect(finished)
        item.accept()

    def shutdown(self) -> None:
        if self._server is not None:
            self._server.stop()
            self._server = None
