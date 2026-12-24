"""Tracks the file being watched and writes its position and watch time."""
from __future__ import annotations

import time
from pathlib import Path

RESUME_MARGIN = 10.0  # seconds from either end where resuming is pointless


class WatchTracker:
    def __init__(self, library) -> None:
        self.library = library
        self.path: Path | None = None
        self._session = None
        self.position = self.watched = self.duration = 0.0

    def begin(self, path: Path, duration: float) -> None:
        if path == self.path:
            return
        self.end()
        self.path, self.duration, self.watched = path, duration, 0.0
        self.position = self.library.position(path)
        self._session = self.library.start_session(path, duration, time.time())

    def tick(self, seconds: float = 1.0) -> None:
        if self.path:
            self.watched += seconds
            if int(self.watched) % 5 == 0:
                self.flush()

    def flush(self) -> None:
        if self._session is not None:
            self.library.update_session(self._session, self.position, self.watched)

    def end(self) -> None:
        self.flush()
        self.path = self._session = None

    def resume_point(self, path: Path, duration: float | None = None) -> float:
        """Saved position worth resuming from, or 0."""
        position = self.library.position(path)
        if position < RESUME_MARGIN or (duration and position > duration - RESUME_MARGIN):
            return 0.0
        return position
