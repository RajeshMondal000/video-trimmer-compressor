"""Probe videos and make thumbnails off the UI thread, keeping the order added."""
from __future__ import annotations

import subprocess
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from desktop_app.runtime import find_tool
from desktop_app.services.export import NO_WINDOW, probe


def thumbnail_png(path: Path) -> bytes:
    """First-second frame as PNG bytes; empty if it cannot be made."""
    try:
        return subprocess.run(
            [find_tool("ffmpeg"), "-v", "error", "-ss", "1", "-i", str(path), "-frames:v", "1",
             "-vf", "scale=192:-2", "-f", "image2pipe", "-c:v", "png", "-"],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=10,
            creationflags=NO_WINDOW).stdout
    except (OSError, TypeError, subprocess.SubprocessError):
        return b""


class MediaIngestion(QObject):
    loaded = Signal(object, object, bytes)  # path, MediaInfo, thumbnail
    failed = Signal(object, str)
    progress = Signal(int, int)             # done, total
    idle = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=3)
        self._queue: deque = deque()
        self._cache: dict = {}
        self._done = self._total = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._collect)

    @property
    def busy(self) -> bool:
        return bool(self._queue)

    def pending(self) -> list[Path]:
        return [path for path, _ in self._queue]

    def _read(self, path: Path):
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        if key not in self._cache:
            self._cache[key] = probe(path), thumbnail_png(path)
        return self._cache[key]

    def add(self, paths) -> None:
        for path in paths:
            self._queue.append((path, self._pool.submit(self._read, path)))
            self._total += 1
        if self._queue:
            self.progress.emit(self._done, self._total)
            self._timer.start(40)
        else:
            self.idle.emit()

    def _collect(self) -> None:
        self._timer.stop()  # a slot may open a dialog, which runs the event loop
        while self._queue and self._queue[0][1].done():
            path, future = self._queue.popleft()
            self._done += 1
            try:
                info, image = future.result()
            except Exception as exc:
                self.failed.emit(path, str(exc))
            else:
                self.loaded.emit(path, info, image)
            self.progress.emit(self._done, self._total)
        if self._queue:
            self._timer.start(40)
        elif self._total:
            self._done = self._total = 0
            self.idle.emit()

    def cancel(self) -> None:
        self._timer.stop()
        for _, future in self._queue:
            future.cancel()
        self._queue.clear()
        self._done = self._total = 0

    def shutdown(self) -> None:
        self.cancel()
        self._pool.shutdown(wait=False, cancel_futures=True)
