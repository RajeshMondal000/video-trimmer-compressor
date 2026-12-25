"""Live CPU, RAM and GPU usage, sampled only while the tab is visible."""
from __future__ import annotations

import ctypes
import os
from collections import defaultdict, deque

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

try:
    import psutil
except ImportError:  # optional: the rest of the app works without it
    psutil = None


def busiest_engine(items) -> float:
    """Sum each GPU engine over all processes; report the busiest, like Task Manager."""
    totals: dict[str, float] = defaultdict(float)
    for name, value in items:
        totals[name[name.find("luid_"):]] += value
    return min(100.0, max(totals.values(), default=0.0))


class _Value(ctypes.Structure):
    _fields_ = [("status", ctypes.c_ulong), ("number", ctypes.c_double)]


class _Item(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("value", _Value)]


class GpuCounter:
    """Windows performance counters (any GPU vendor)."""

    def __init__(self) -> None:
        self._pdh = None
        if os.name != "nt":
            return
        try:
            pdh = ctypes.WinDLL("pdh")
            self._query, self._counter = ctypes.c_void_p(), ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, None, ctypes.byref(self._query)):
                return
            if pdh.PdhAddEnglishCounterW(
                    self._query, ctypes.c_wchar_p(r"\GPU Engine(*)\Utilization Percentage"),
                    None, ctypes.byref(self._counter)):
                return
            pdh.PdhCollectQueryData(self._query)
            self._pdh = pdh
        except (OSError, AttributeError):
            pass

    def read(self) -> float | None:
        if self._pdh is None or self._pdh.PdhCollectQueryData(self._query):
            return None
        size, count, double = ctypes.c_ulong(0), ctypes.c_ulong(0), 0x200
        get = self._pdh.PdhGetFormattedCounterArrayW
        get(self._counter, double, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value:
            return None
        buffer = ctypes.create_string_buffer(size.value)
        if get(self._counter, double, ctypes.byref(size), ctypes.byref(count), buffer):
            return None
        items = ctypes.cast(buffer, ctypes.POINTER(_Item))
        return busiest_engine((items[i].name, items[i].value.number)
                              for i in range(count.value) if items[i].value.status in (0, 1))


class Graph(QWidget):
    """Task Manager style plot of the last 60 samples (0-100%)."""

    def __init__(self, color: str) -> None:
        super().__init__()
        self.color, self.values = QColor(color), deque(maxlen=60)
        self.setMinimumHeight(90)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width() - 1, self.height() - 1
        painter.setPen(QColor("#2a2f3a"))
        for i in range(1, 4):
            painter.drawLine(0, h * i // 4, w, h * i // 4)
        for i in range(1, 6):
            painter.drawLine(w * i // 6, 0, w * i // 6, h)
        if len(self.values) > 1:
            first = 60 - len(self.values)  # newest sample sits at the right edge
            points = [QPointF(w * (first + i) / 59, h - h * v / 100)
                      for i, v in enumerate(self.values)]
            fill = QColor(self.color)
            fill.setAlpha(60)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawPolygon(QPolygonF(
                [QPointF(points[0].x(), h), *points, QPointF(w, h)]))
            painter.setPen(QPen(self.color, 1.5))
            painter.drawPolyline(QPolygonF(points))
        painter.setPen(self.color)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(0, 0, w, h)


class ResourcePanel(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.bars = {}
        for key, title, color in (("cpu", "CPU (whole computer)", "#4ea7ff"),
                                  ("ram", "RAM (whole computer)", "#b57edc"),
                                  ("gpu", "GPU (busiest engine)", "#2fbf71")):
            label, bar = QLabel(title), Graph(color)
            layout.addWidget(label)
            layout.addWidget(bar)
            self.bars[key] = (title, label, bar)
        self.app_label = QLabel()
        self.app_label.setWordWrap(True)
        layout.addWidget(self.app_label)
        note = QLabel("Export currently encodes on the CPU, so high CPU and low GPU is normal.")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        self._processes: dict = {}
        self._gpu: GpuCounter | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.sample)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._gpu = self._gpu or GpuCounter()
        for _, _, graph in self.bars.values():
            graph.values.clear()  # no samples were taken while hidden
        self.sample()
        self._timer.start(1000)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def _set(self, key: str, percent: float | None, detail: str = "") -> None:
        title, label, bar = self.bars[key]
        label.setText(f"{title}  {percent:.0f}%  {detail}" if percent is not None
                      else f"{title}  not available")
        if percent is not None:
            bar.values.append(min(100.0, percent))
            bar.update()

    def sample(self) -> None:
        self._set("gpu", self._gpu.read() if self._gpu else None)
        if psutil is None:
            self._set("cpu", None)
            self._set("ram", None)
            self.app_label.setText("Install psutil to see CPU and RAM usage.")
            return
        self._set("cpu", psutil.cpu_percent())
        memory = psutil.virtual_memory()
        self._set("ram", memory.percent,
                  f"{(memory.total - memory.available) / 2**30:.1f} of {memory.total / 2**30:.1f} GB")
        cpu = ram = 0.0
        try:
            me = psutil.Process()
            alive = {}
            for process in [me, *me.children(recursive=True)]:  # includes FFmpeg
                process = self._processes.get(process.pid, process)
                alive[process.pid] = process
                try:
                    cpu += process.cpu_percent()
                    ram += process.memory_info().rss
                except psutil.Error:
                    pass
            self._processes = alive
        except psutil.Error:
            return
        self.app_label.setText(f"This app and FFmpeg: CPU {cpu / psutil.cpu_count():.0f}%, "
                               f"RAM {ram / 2**20:.0f} MB")
