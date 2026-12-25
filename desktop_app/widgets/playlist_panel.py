"""Playlist sidebar. Displays a PlaylistService and reports user intent as signals."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QProcess, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QStyle, QStyledItemDelegate,
                               QToolButton, QVBoxLayout)

from desktop_app.runtime import find_tool


def format_time(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def dropped_paths(event) -> list[str]:
    return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]


class _List(QListWidget):
    reordered = Signal(list)
    files_dropped = Signal(list)

    def event(self, event):
        # Keep arrow keys for list navigation instead of the volume shortcuts.
        if event.type() == QEvent.Type.ShortcutOverride and event.key() in (
                Qt.Key.Key_Up, Qt.Key.Key_Down):
            event.accept()
            return True
        return super().event(event)

    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.files_dropped.emit(dropped_paths(event))
            return
        super().dropEvent(event)
        self.reordered.emit([self.item(i).data(Qt.ItemDataRole.UserRole)
                             for i in range(self.count())])


PANEL_STYLE = """
QFrame#playlist, QFrame#playlist QLabel { background: #0f0f0f; color: #f1f1f1; }
QFrame#playlist QListWidget { background: #0f0f0f; border: none; padding: 0; }
QFrame#playlist QToolButton { background: #272727; color: #f1f1f1; border: none;
    border-radius: 15px; padding: 0 10px; min-height: 30px; min-width: 12px; font-weight: 600; }
QFrame#playlist QToolButton:hover { background: #3f3f3f; }
QToolButton::menu-indicator { image: none; }
"""
# Item data roles
NAME, DETAIL, DURATION, CURRENT, THUMB = (Qt.ItemDataRole.UserRole + n for n in range(1, 6))


class _Card(QStyledItemDelegate):
    """One playlist row: thumbnail with duration badge, two-line title and detail."""

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(0, 80)

    def paint(self, p: QPainter, option, index) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        card = option.rect.adjusted(0, 2, -2, -2)
        current = index.data(CURRENT)
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        back = "#2d2d2d" if current or selected else "#1f1f1f" if hover else None
        p.setPen(Qt.PenStyle.NoPen)
        if back:
            p.setBrush(QColor(back))
            p.drawRoundedRect(card, 10, 10)
        if current:
            p.setBrush(QColor("#ff0033"))
            p.drawRoundedRect(QRect(card.left(), card.top() + 14, 3, card.height() - 28), 1, 1)

        box = QRect(card.left() + 8, card.top() + 7, 110, 62)
        clip = QPainterPath()
        clip.addRoundedRect(box, 7, 7)
        p.setClipPath(clip)
        p.fillRect(box, QColor("#272727"))
        image = index.data(THUMB)
        if image is not None and not image.isNull():
            scaled = image.size().scaled(box.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(0, 0, scaled.width(), scaled.height())
            target.moveCenter(box.center())
            p.drawPixmap(target, image)
        else:
            p.setPen(QColor("#717171"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, "▶")
        font = QFont(option.font)
        font.setPointSizeF(8)
        p.setFont(font)
        duration = index.data(DURATION)
        if duration:
            width = p.fontMetrics().horizontalAdvance(duration) + 8
            badge = QRect(box.right() - width - 3, box.bottom() - 18, width, 16)
            p.fillRect(badge, QColor(0, 0, 0, 200))
            p.setPen(QColor("#ffffff"))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, duration)
        p.setClipping(False)

        left = box.right() + 10
        width = card.right() - left - 6
        font.setPointSizeF(9.5)
        font.setBold(True)
        p.setFont(font)
        metrics = p.fontMetrics()
        name, cut = index.data(NAME), 0
        while cut < len(name) and metrics.horizontalAdvance(name[:cut + 1]) <= width:
            cut += 1
        lines = [name[:cut]]
        if cut < len(name):
            lines.append(metrics.elidedText(name[cut:], Qt.TextElideMode.ElideMiddle, width))
        p.setPen(QColor("#f1f1f1"))
        y = card.top() + 8
        for line in lines:
            p.drawText(QRect(left, y, width, 18), Qt.AlignmentFlag.AlignVCenter, line)
            y += 18
        font.setBold(False)
        font.setPointSizeF(8.5)
        p.setFont(font)
        detail = index.data(DETAIL)
        p.setPen(QColor("#ff6b6b" if detail == "Missing file" else "#aaaaaa"))
        p.drawText(QRect(left, y + 2, width, 16), Qt.AlignmentFlag.AlignVCenter, detail)
        p.restore()


class PlaylistPanel(QFrame):
    close_requested = Signal()
    play_requested = Signal(int)
    remove_requested = Signal(list)
    reorder_requested = Signal(list)
    files_dropped = Signal(list)
    add_files_requested = Signal()
    add_folder_requested = Signal()
    load_requested = Signal()
    save_requested = Signal()
    clear_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("playlist")
        self.setStyleSheet(PANEL_STYLE)
        self.setFixedWidth(320)
        self._thumbs: dict[str, QPixmap] = {}
        self._queue: list[str] = []
        self._process: QProcess | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        header = QHBoxLayout()
        layout.addLayout(header)

        def tool(text, tip, row):
            widget = QToolButton()
            widget.setText(text)
            widget.setToolTip(tip)
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(widget)
            return widget

        tool("✕", "Close playlist", header).clicked.connect(lambda _=False: self.close_requested.emit())
        self.title = QLabel("Playlist")
        self.title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        header.addWidget(self.title, 1)
        for text, tip, entries in (
                ("＋ Add", "Add media", (("Add files…", self.add_files_requested.emit),
                                        ("Add folder…", self.add_folder_requested.emit))),
                ("⋯", "Playlist options", (("Load playlist…", self.load_requested.emit),
                                           ("Save playlist…", self.save_requested.emit),
                                           ("Remove selected", self._remove_selected),
                                           ("Clear all", self.clear_requested.emit)))):
            button = tool(text, tip, header)
            button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(button)
            for label, slot in entries:
                menu.addAction(label).triggered.connect(lambda _=False, run=slot: run())
            button.setMenu(menu)

        self.list = _List()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setItemDelegate(_Card(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(
            lambda item: self.play_requested.emit(self.list.row(item)))
        self.list.reordered.connect(self.reorder_requested)
        self.list.files_dropped.connect(self.files_dropped)
        layout.addWidget(self.list, 1)

        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.list)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self._remove_selected)

    def _remove_selected(self) -> None:
        rows = [self.list.row(item) for item in self.list.selectedItems()]
        if rows:
            self.remove_requested.emit(rows)

    def refresh(self, items, current: int) -> None:
        scroll = self.list.verticalScrollBar().value()
        self.list.clear()
        self._queue = []
        for index, item in enumerate(items):
            missing = item.missing
            duration = format_time(item.duration) if item.duration else ""
            row = QListWidgetItem()
            row.setToolTip(str(item.path))
            row.setData(Qt.ItemDataRole.UserRole, index)
            row.setData(NAME, item.name)
            row.setData(DETAIL, "Missing file" if missing
                        else "Now playing" if index == current else item.kind)
            row.setData(DURATION, duration.removeprefix("00:"))
            row.setData(CURRENT, index == current)
            key = str(item.path)
            if key in self._thumbs:
                row.setData(THUMB, self._thumbs[key])
            elif not missing:
                self._queue.append(key)
            self.list.addItem(row)
        self.list.verticalScrollBar().setValue(scroll)
        self.title.setText(f"Playlist · {len(items)}")
        self._next_thumbnail()

    # --- thumbnails, made one at a time in the background ---
    def _next_thumbnail(self, path: str = "", seek: str = "5") -> None:
        ffmpeg = find_tool("ffmpeg")
        if self._process is not None or not ffmpeg or not (path or self._queue):
            return
        path = path or self._queue.pop(0)
        process = self._process = QProcess(self)

        def done(*_):
            image = QPixmap()
            image.loadFromData(bytes(process.readAllStandardOutput()))
            self._process = None
            process.deleteLater()
            if image.isNull() and seek != "0":
                self._next_thumbnail(path, "0")  # shorter than the seek point
                return
            self._thumbs[path] = image
            for row in range(self.list.count()):
                item = self.list.item(row)
                if item.toolTip() == path:
                    item.setData(THUMB, image)
            self._next_thumbnail()

        process.finished.connect(done)
        process.errorOccurred.connect(
            lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        process.start(ffmpeg, ["-v", "error", "-ss", seek, "-i", path, "-frames:v", "1",
                               "-vf", "scale=220:-2", "-f", "image2pipe", "-c:v", "png", "-"])

    def shutdown(self) -> None:
        self._queue = []
        if self._process is not None:
            self._process.blockSignals(True)
            self._process.kill()
            self._process.waitForFinished(1000)
