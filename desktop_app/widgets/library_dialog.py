"""Library window: recent, favorites, bookmarks and saved playlists."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QTabBar, QVBoxLayout)

from desktop_app.widgets.playlist_panel import format_time

RECENT, FAVORITES, BOOKMARKS, PLAYLISTS = range(4)


class LibraryDialog(QDialog):
    def __init__(self, page) -> None:
        super().__init__(page.window())
        self.page, self.library = page, page.library
        self.setWindowTitle("Library")
        self.resize(640, 480)
        layout = QVBoxLayout(self)
        self.tabs = QTabBar()
        for name in ("Recent", "Favorites", "Bookmarks", "Playlists"):
            self.tabs.addTab(name)
        layout.addWidget(self.tabs)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search")
        self.sort = QComboBox()
        for key, text in (("recent", "Recently played"), ("name", "Name"), ("duration", "Duration")):
            self.sort.addItem(text, key)
        top.addWidget(self.search, 1)
        top.addWidget(self.sort)
        layout.addLayout(top)
        self.list = QListWidget()
        self.list.itemActivated.connect(lambda _: self._open())
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.buttons = {}
        for text, slot in (("Open", self._open), ("Rename", self._rename), ("Remove", self._remove),
                           ("Locate…", self._locate), ("Clear history", self._clear),
                           ("Save current playlist…", self._save_playlist)):
            button = self.buttons[text] = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, run=slot: run())
            row.addWidget(button)
        layout.addLayout(row)
        self.tabs.currentChanged.connect(lambda _: self.refresh())
        self.search.textChanged.connect(lambda _: self.refresh())
        self.sort.currentIndexChanged.connect(lambda _: self.refresh())

    def refresh(self) -> None:
        tab, search = self.tabs.currentIndex(), self.search.text().strip()
        self.list.clear()

        def add(text, data, path=None):
            if path is not None and not path.is_file():
                text += "   (missing)"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, data)
            if path is not None:
                item.setToolTip(str(path))
            self.list.addItem(item)

        if tab in (RECENT, FAVORITES):
            for m in self.library.media(search, self.sort.currentData(), tab == FAVORITES):
                played = time.strftime("%Y-%m-%d %H:%M", time.localtime(m.last_opened)) \
                    if m.last_opened else "never played"
                add(f"{m.path.name}\n{played} · at {format_time(m.position)} of "
                    f"{format_time(m.duration)} · watched {format_time(m.watched)}", m, m.path)
        elif tab == BOOKMARKS:
            for mark in self.library.bookmarks(search):
                add(f"{mark.title}\n{format_time(mark.position)} · {mark.path.name}", mark, mark.path)
        else:
            for name, count in self.library.playlists():
                if search.lower() in name.lower():
                    add(f"{name}\n{count} items", name)
        if not self.library.available:
            add("The library database is unavailable. Playback still works.", None)
        media = tab in (RECENT, FAVORITES)
        self.sort.setVisible(media)
        for text, shown in (("Rename", tab == BOOKMARKS), ("Locate…", media),
                            ("Clear history", tab == RECENT),
                            ("Save current playlist…", tab == PLAYLISTS)):
            self.buttons[text].setVisible(shown)

    def _selected(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _open(self) -> None:
        data, tab = self._selected(), self.tabs.currentIndex()
        if data is None:
            return
        if tab == PLAYLISTS:
            self.page.load_saved_playlist(data)
        elif not data.path.is_file():
            QMessageBox.warning(self, "File not found",
                                f"This file was moved or deleted:\n{data.path}")
            return
        elif tab == BOOKMARKS:
            self.page.open_bookmark(data)
        else:
            self.page.open_paths([data.path])
        self.accept()

    def _rename(self) -> None:
        mark = self._selected()
        if mark is not None and self.tabs.currentIndex() == BOOKMARKS:
            title, ok = QInputDialog.getText(self, "Rename bookmark", "Name:", text=mark.title)
            if ok and title.strip():
                self.library.rename_bookmark(mark.id, title.strip())
                self.refresh()

    def _remove(self) -> None:
        data, tab = self._selected(), self.tabs.currentIndex()
        if data is None:
            return
        if tab == RECENT:
            self.library.remove_history(data.path)
        elif tab == FAVORITES:
            self.library.set_favorite(data.path, False)
        elif tab == BOOKMARKS:
            self.library.delete_bookmark(data.id)
        else:
            self.library.delete_playlist(data)
        self.refresh()

    def _locate(self) -> None:
        data = self._selected()
        if data is None:
            return
        path = QFileDialog.getOpenFileName(self, "Locate file", str(Path.home()))[0]
        if path and not self.library.relink(data.path, Path(path)):
            QMessageBox.warning(self, "Locate", "That file is already in the library.")
        self.refresh()

    def _clear(self) -> None:
        if QMessageBox.question(self, "Clear history", "Remove all playback history?") \
                == QMessageBox.StandardButton.Yes:
            self.library.remove_history()
            self.refresh()

    def _save_playlist(self) -> None:
        name, ok = QInputDialog.getText(self, "Save playlist", "Name (same name replaces):")
        if ok and name.strip():
            self.library.save_playlist(
                name.strip(), [i.path for i in self.page.playlist.items], time.time())
            self.refresh()
