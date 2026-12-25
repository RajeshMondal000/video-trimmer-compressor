"""Cut timeline: markers split the video into sections; double-click selects one.

Sections never overlap. Click to seek, drag a marker to move it, wheel to zoom.
"""
from bisect import bisect

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

GAP = 0.1  # seconds between markers


class Timeline(QWidget):
    seek = Signal(float)
    edit_started = Signal()
    edited = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(84)
        self.set_media(0, [], [False], "cut")

    def set_media(self, duration, markers, selected, mode) -> None:
        """markers and selected (one flag per section) are edited in place."""
        self.duration, self.markers, self.selected, self.mode = duration, markers, selected, mode
        self.start, self.span = 0.0, duration or 1.0
        self.position, self._drag, self._moved = 0.0, None, False
        self.update()

    def _x(self, seconds):
        return (seconds - self.start) / self.span * self.width()

    def _time(self, x):
        return max(0.0, min(self.duration, self.start + x / max(1, self.width()) * self.span))

    def _marker_at(self, x):
        near = min(((abs(self._x(t) - x), i) for i, t in enumerate(self.markers)), default=None)
        return near[1] if near and near[0] <= 8 else None

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        bounds = [0.0, *self.markers, self.duration]
        for i, chosen in enumerate(self.selected):
            removed = chosen if self.mode == "cut" else any(self.selected) and not chosen
            box = QRectF(self._x(bounds[i]), 30, self._x(bounds[i + 1]) - self._x(bounds[i]), 22)
            p.fillRect(box, QColor("#5a2a32" if removed else "#2aa7b8"))
            if chosen:
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.drawRect(box.adjusted(2, 1, -2, -1))
        for t in self.markers:
            x = self._x(t)
            p.setPen(QColor("#4ea7ff"))
            p.setBrush(QColor("#f5f8ff"))
            p.drawRoundedRect(QRectF(x - 3, 24, 6, 34), 2, 2)
            minutes, seconds = divmod(t, 60)
            p.setPen(QColor("#e6e6e6"))
            p.drawText(QRectF(max(0, min(self.width() - 64, x - 32)), 4, 64, 16),
                       Qt.AlignmentFlag.AlignCenter, f"{int(minutes):02}:{seconds:04.1f}")
        p.fillRect(QRectF(self._x(self.position) - 1, 24, 2, 34), QColor("#f5c542"))
        p.setPen(QColor("#8b95a5"))
        p.drawText(QRectF(0, 62, self.width(), 18), Qt.AlignmentFlag.AlignCenter,
                   "Double-click a section to select or unselect it")

    def mousePressEvent(self, event) -> None:  # noqa: N802
        x = event.position().x()
        self._drag, self._moved = self._marker_at(x), False
        if self._drag is None:
            self.seek.emit(self._time(x))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        time = self._time(event.position().x())
        if self._drag is not None:
            if not self._moved:
                self._moved = True
                self.edit_started.emit()
            bounds = [0.0, *self.markers, self.duration]
            low, high = bounds[self._drag] + GAP, bounds[self._drag + 2] - GAP
            time = max(low, min(high, time))
            self.markers[self._drag] = time
            self.update()
        self.seek.emit(time)

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        if self._moved:
            self.edited.emit()
        self._drag, self._moved = None, False

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        x = event.position().x()
        if self.duration and self._marker_at(x) is None:
            self.edit_started.emit()
            index = bisect(self.markers, self._time(x))
            self.selected[index] = not self.selected[index]
            self.update()
            self.edited.emit()

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self.duration:
            return
        anchor = self._time(event.position().x())
        ratio = event.position().x() / max(1, self.width())
        factor = 0.8 if event.angleDelta().y() > 0 else 1.25
        self.span = max(min(2.0, self.duration), min(self.duration, self.span * factor))
        self.start = max(0.0, min(self.duration - self.span, anchor - ratio * self.span))
        self.update()
