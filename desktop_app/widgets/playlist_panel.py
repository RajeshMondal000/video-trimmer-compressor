"""Playlist sidebar. Displays a PlaylistService and reports user intent as signals."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)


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


class PlaylistPanel(QFrame):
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
        self.setFixedWidth(290)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        self.title = QLabel("Playlist (0)")
        self.title.setObjectName("sectionTitle")
        layout.addWidget(self.title)

        self.list = _List()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.itemDoubleClicked.connect(
            lambda item: self.play_requested.emit(self.list.row(item)))
        self.list.reordered.connect(self.reorder_requested)
        self.list.files_dropped.connect(self.files_dropped)
        layout.addWidget(self.list, 1)

        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.list)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self._remove_selected)

        grid = QGridLayout()
        buttons = (("Add files", self.add_files_requested.emit),
                   ("Add folder", self.add_folder_requested.emit),
                   ("Load", self.load_requested.emit), ("Save", self.save_requested.emit),
                   ("Remove", self._remove_selected), ("Clear", self.clear_requested.emit))
        for index, (text, slot) in enumerate(buttons):
            button = QPushButton(text)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _=False, run=slot: run())
            grid.addWidget(button, index // 2, index % 2)
        layout.addLayout(grid)

    def _remove_selected(self) -> None:
        rows = [self.list.row(item) for item in self.list.selectedItems()]
        if rows:
            self.remove_requested.emit(rows)

    def refresh(self, items, current: int) -> None:
        scroll = self.list.verticalScrollBar().value()
        self.list.clear()
        for index, item in enumerate(items):
            missing = item.missing
            duration = format_time(item.duration) if item.duration else "--:--:--"
            detail = "Missing file" if missing else f"{item.kind} · {duration}"
            marker = "▶ " if index == current else ""
            row = QListWidgetItem(f"{marker}{item.name}\n{detail}")
            row.setToolTip(str(item.path))
            row.setData(Qt.ItemDataRole.UserRole, index)
            if missing:
                row.setForeground(QBrush(QColor("#e0787d")))
            elif index == current:
                row.setForeground(QBrush(QColor("#78aef3")))
                font = row.font()
                font.setBold(True)
                row.setFont(font)
            self.list.addItem(row)
        self.list.verticalScrollBar().setValue(scroll)
        self.title.setText(f"Playlist ({len(items)})")
