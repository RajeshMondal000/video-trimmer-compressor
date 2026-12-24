"""Cut timeline: click to seek, drag range edges, mouse wheel to zoom."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget


class Timeline(QWidget):
    seek = Signal(float)
    edit_started = Signal()
    edited = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(72)
        self.set_media(0, [], "cut")

    def set_media(self, duration, ranges, mode) -> None:
        self.duration, self.ranges, self.mode = duration, ranges, mode
        self.start, self.span = 0.0, duration or 1.0
        self.position, self._drag = 0.0, None
        self.update()

    def _x(self, seconds):
        return (seconds - self.start) / self.span * self.width()

    def _time(self, x):
        return max(0.0, min(self.duration, self.start + x / max(1, self.width()) * self.span))

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        keep = self.mode == "keep" and bool(self.ranges)

        def block(a, b, color):
            painter.fillRect(QRectF(self._x(a), 28, self._x(b) - self._x(a), 16), QColor(color))

        block(0, self.duration, "#2a2f3a" if keep else "#2aa7b8")
        for a, b in self.ranges:
            block(a, b, "#2aa7b8" if keep else "#2a2f3a")
            for edge, top in ((a, 4), (b, 52)):
                x = self._x(edge)
                painter.setPen(QColor("#4ea7ff"))
                painter.setBrush(QColor("#202633"))
                painter.drawRoundedRect(QRectF(x - 5, 23, 10, 26), 3, 3)
                painter.setPen(QColor("#e6e6e6"))
                painter.drawText(QRectF(max(0, min(self.width() - 60, x - 30)), top, 60, 16), Qt.AlignmentFlag.AlignCenter, f"{edge:.2f}")
        painter.fillRect(QRectF(self._x(self.position) - 1, 22, 2, 28), QColor("#f5c542"))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        x = event.position().x()
        edges = [(abs(self._x(r[i]) - x), n, i) for n, r in enumerate(self.ranges) for i in (0, 1)]
        nearest = min(edges, default=None)
        if nearest and nearest[0] <= 7:
            self.edit_started.emit()
            self._drag = nearest[1:]
        else:
            self.seek.emit(self._time(x))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        time = self._time(event.position().x())
        if self._drag:
            n, i = self._drag
            other = self.ranges[n][1 - i]
            self.ranges[n][i] = min(time, other - 0.1) if i == 0 else max(time, other + 0.1)
            self.update()
        self.seek.emit(time)

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        if self._drag:
            self._drag = None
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
