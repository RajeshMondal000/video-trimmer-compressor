"""Playlist model: ordering, navigation, shuffle, repeat and M3U. No Qt, no libmpv."""
from __future__ import annotations

import os
import random
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts", ".mts", ".m2ts",
             ".mpg", ".mpeg", ".wmv", ".flv", ".ogv", ".3gp"}
AUDIO_EXT = {".mp3", ".flac", ".wav", ".m4a", ".aac", ".opus", ".ogg", ".wma"}
PLAYLIST_EXT = {".m3u", ".m3u8"}


@dataclass(eq=False)  # identity comparison: each entry is unique
class Item:
    path: Path
    duration: float | None = None

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def kind(self) -> str:
        suffix = self.path.suffix.lower()
        return "Audio" if suffix in AUDIO_EXT else "Video" if suffix in VIDEO_EXT else "Media"

    @property
    def missing(self) -> bool:
        return not self.path.is_file()


def _key(path: Path) -> str:
    return os.path.normcase(str(path))


def scan_folder(folder: str | Path) -> list[Path]:
    """Media files directly inside a folder, sorted by name."""
    found = [p for p in Path(folder).iterdir()
             if p.is_file() and p.suffix.lower() in VIDEO_EXT | AUDIO_EXT]
    return sorted(found, key=lambda p: p.name.casefold())


class PlaylistService:
    REPEAT_MODES = ("off", "all", "one")

    def __init__(self) -> None:
        self.items: list[Item] = []
        self.current: Item | None = None
        self.repeat = "off"
        self.stop_after_current = False
        self._shuffle = False
        self._order: list[Item] = []  # shuffled play order
        self._gap = 0  # where to continue after the current entry was removed

    @property
    def current_index(self) -> int:
        return self.items.index(self.current) if self.current in self.items else -1

    @property
    def shuffle(self) -> bool:
        return self._shuffle

    @shuffle.setter
    def shuffle(self, enabled: bool) -> None:
        self._shuffle = bool(enabled)
        self._order = random.sample(self.items, len(self.items)) if enabled else []
        if enabled and self.current in self._order:
            self._order.remove(self.current)
            self._order.insert(0, self.current)

    def add(self, paths) -> list[Item]:
        """Append files (duplicates are reused). Returns the entries for ``paths``."""
        known = {_key(item.path): item for item in self.items}
        result = []
        for raw in paths:
            path = Path(os.path.abspath(Path(raw).expanduser()))
            item = known.get(_key(path))
            if item is None:
                item = known[_key(path)] = Item(path)
                self.items.append(item)
                if self._shuffle:
                    start = self._order.index(self.current) + 1 if self.current in self._order else 0
                    self._order.insert(random.randint(start, len(self._order)), item)
            result.append(item)
        return result

    def select(self, index: int) -> Item:
        self.current = self.items[index]
        return self.current

    def remove(self, indices) -> None:
        doomed = [self.items[i] for i in set(indices) if 0 <= i < len(self.items)]
        if self.current in doomed:
            position = self.current_index
            self._gap = sum(1 for item in self.items[:position] if item not in doomed)
            self.current = None
        self.items = [item for item in self.items if item not in doomed]
        self._order = [item for item in self._order if item not in doomed]

    def clear(self) -> None:
        self.items, self._order, self.current, self._gap = [], [], None, 0

    def reorder(self, old_indices: list[int]) -> None:
        if sorted(old_indices) == list(range(len(self.items))):
            self.items = [self.items[i] for i in old_indices]

    def next(self, auto: bool = False) -> Item | None:
        """Advance. ``auto`` means the current file finished by itself."""
        if auto:
            if self.stop_after_current:
                return None
            if self.repeat == "one" and self.current and not self.current.missing:
                return self.current
        return self._step(1)

    def previous(self) -> Item | None:
        return self._step(-1)

    def _step(self, direction: int) -> Item | None:
        order = self._order if self._shuffle else self.items
        count = len(order)
        if self.current in order:
            start = order.index(self.current)
        elif self._shuffle:
            start = -1 if direction > 0 else count
        else:
            start = self._gap - 1 if direction > 0 else self._gap
        for offset in range(1, count + 1):
            index = start + direction * offset
            if not 0 <= index < count:
                if self.repeat != "all":
                    return None
                index %= count
            if not order[index].missing:
                self.current = order[index]
                return self.current
        return None

    def save(self, target: str | Path) -> None:
        lines = ["#EXTM3U"]
        for item in self.items:
            seconds = int(item.duration) if item.duration else -1
            lines += [f"#EXTINF:{seconds},{item.path.stem}", str(item.path)]
        Path(target).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def load(self, source: str | Path) -> list[Item]:
        """Append the local entries of an M3U/M3U8 file."""
        source = Path(source)
        data = source.read_bytes()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
        loaded, duration = [], None
        for line in (raw.strip() for raw in text.splitlines()):
            if line.startswith("#EXTINF:"):
                try:
                    duration = float(line[8:].split(",")[0])
                except ValueError:
                    duration = None
            elif line and not line.startswith("#"):
                if line.lower().startswith("file:"):
                    line = url2pathname(unquote(urlparse(line).path))
                if "://" not in line:  # network streams are out of scope
                    path = Path(line)
                    item = self.add([path if path.is_absolute() else source.parent / path])[0]
                    if duration and duration > 0:
                        item.duration = duration
                    loaded.append(item)
                duration = None
        return loaded
