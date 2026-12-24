"""Data models and repository. Never raises to callers: playback must not depend on it."""
from __future__ import annotations

import functools
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

# Append new scripts; never edit released ones. PRAGMA user_version tracks progress.
MIGRATIONS = [
    """
    CREATE TABLE media(id INTEGER PRIMARY KEY, file_path TEXT NOT NULL UNIQUE,
        file_name TEXT NOT NULL, duration REAL NOT NULL DEFAULT 0,
        file_size INTEGER NOT NULL DEFAULT 0, last_opened REAL,
        favorite INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE playback_history(id INTEGER PRIMARY KEY,
        media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
        last_position REAL NOT NULL DEFAULT 0, watch_duration REAL NOT NULL DEFAULT 0,
        played_at REAL NOT NULL DEFAULT (unixepoch_now()));
    CREATE INDEX history_media ON playback_history(media_id);
    CREATE TABLE bookmarks(id INTEGER PRIMARY KEY,
        media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
        position REAL NOT NULL, title TEXT NOT NULL);
    CREATE TABLE playlists(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
        created_at REAL NOT NULL);
    CREATE TABLE playlist_items(id INTEGER PRIMARY KEY,
        playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
        media_path TEXT NOT NULL, position INTEGER NOT NULL);
    """.replace(" DEFAULT (unixepoch_now())", ""),
]
SORTS = {"recent": "last_opened DESC", "name": "file_name COLLATE NOCASE",
         "duration": "duration DESC"}


@dataclass
class Media:
    id: int
    path: Path
    duration: float
    last_opened: float
    favorite: bool
    position: float
    watched: float


@dataclass
class Bookmark:
    id: int
    path: Path
    position: float
    title: str


def safe(default):
    def wrap(method):
        @functools.wraps(method)
        def run(self, *args, **kwargs):
            if self._db is not None:
                try:
                    return method(self, *args, **kwargs)
                except (sqlite3.Error, OSError):
                    log.exception("Library operation failed: %s", method.__name__)
            return default() if callable(default) else default
        return run
    return wrap


class Library:
    def __init__(self, path: str | Path) -> None:
        self._db = None
        db = None
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(path, timeout=2)
            db.execute("PRAGMA foreign_keys=ON")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS[version:], version + 1):
                db.executescript(f"BEGIN;{script};PRAGMA user_version={number};COMMIT;")
            self._db = db
        except (sqlite3.Error, OSError):
            log.exception("Media library unavailable")
            if db is not None:
                db.close()

    @property
    def available(self) -> bool:
        return self._db is not None

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    def _media_id(self, path: Path) -> int:
        self._db.execute("INSERT OR IGNORE INTO media(file_path, file_name) VALUES(?,?)",
                         (str(path), Path(path).name))
        return self._db.execute("SELECT id FROM media WHERE file_path=?",
                                (str(path),)).fetchone()[0]

    # --- history ---
    @safe(None)
    def start_session(self, path: Path, duration: float, now: float) -> int:
        with self._db:
            media = self._media_id(path)
            size = Path(path).stat().st_size if Path(path).is_file() else 0
            self._db.execute(
                "UPDATE media SET duration=?, file_size=?, last_opened=? WHERE id=?",
                (duration, size, now, media))
            return self._db.execute(
                "INSERT INTO playback_history(media_id, last_position, played_at) VALUES(?,?,?)",
                (media, self.position(path), now)).lastrowid

    @safe(None)
    def update_session(self, session: int, position: float, watched: float) -> None:
        with self._db:
            self._db.execute(
                "UPDATE playback_history SET last_position=?, watch_duration=? WHERE id=?",
                (position, watched, session))

    @safe(0.0)
    def position(self, path: Path) -> float:
        row = self._db.execute(
            "SELECT h.last_position FROM playback_history h JOIN media m ON m.id=h.media_id "
            "WHERE m.file_path=? ORDER BY h.id DESC LIMIT 1", (str(path),)).fetchone()
        return row[0] if row else 0.0

    @safe(list)
    def media(self, search: str = "", sort: str = "recent", favorites: bool = False) -> list[Media]:
        keep = "m.favorite=1" if favorites else \
            "EXISTS(SELECT 1 FROM playback_history WHERE media_id=m.id)"
        rows = self._db.execute(
            "SELECT m.id, m.file_path, m.duration, m.last_opened, m.favorite,"
            " (SELECT last_position FROM playback_history WHERE media_id=m.id"
            "  ORDER BY id DESC LIMIT 1),"
            " (SELECT SUM(watch_duration) FROM playback_history WHERE media_id=m.id)"
            f" FROM media m WHERE {keep} AND instr(lower(m.file_name), lower(?))"
            f" + (?='') > 0 ORDER BY {SORTS.get(sort, SORTS['recent'])}", (search, search))
        return [Media(r[0], Path(r[1]), r[2], r[3] or 0, bool(r[4]), r[5] or 0, r[6] or 0)
                for r in rows]

    @safe(None)
    def remove_history(self, path: Path | None = None) -> None:
        """Remove one file's history, or all of it. Favorites and bookmarks stay."""
        with self._db:
            if path is None:
                self._db.execute("DELETE FROM playback_history")
            else:
                self._db.execute("DELETE FROM playback_history WHERE media_id="
                                 "(SELECT id FROM media WHERE file_path=?)", (str(path),))

    @safe(False)
    def relink(self, old: Path, new: Path) -> bool:
        """Point a moved file's records at its new location."""
        with self._db:
            changed = self._db.execute(
                "UPDATE OR IGNORE media SET file_path=?, file_name=? WHERE file_path=?",
                (str(new), Path(new).name, str(old))).rowcount
        return changed == 1

    # --- favorites and bookmarks ---
    @safe(False)
    def is_favorite(self, path: Path) -> bool:
        row = self._db.execute("SELECT favorite FROM media WHERE file_path=?",
                               (str(path),)).fetchone()
        return bool(row and row[0])

    @safe(None)
    def set_favorite(self, path: Path, value: bool) -> None:
        with self._db:
            self._db.execute("UPDATE media SET favorite=? WHERE id=?",
                             (int(value), self._media_id(path)))

    @safe(None)
    def add_bookmark(self, path: Path, position: float, title: str) -> int:
        with self._db:
            return self._db.execute(
                "INSERT INTO bookmarks(media_id, position, title) VALUES(?,?,?)",
                (self._media_id(path), position, title)).lastrowid

    @safe(list)
    def bookmarks(self, search: str = "") -> list[Bookmark]:
        rows = self._db.execute(
            "SELECT b.id, m.file_path, b.position, b.title FROM bookmarks b "
            "JOIN media m ON m.id=b.media_id WHERE ?='' OR instr(lower(m.file_name || ' ' || "
            "b.title), lower(?)) ORDER BY m.file_name, b.position", (search, search))
        return [Bookmark(r[0], Path(r[1]), r[2], r[3]) for r in rows]

    @safe(None)
    def rename_bookmark(self, bookmark: int, title: str) -> None:
        with self._db:
            self._db.execute("UPDATE bookmarks SET title=? WHERE id=?", (title, bookmark))

    @safe(None)
    def delete_bookmark(self, bookmark: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM bookmarks WHERE id=?", (bookmark,))

    # --- saved playlists ---
    @safe(False)
    def save_playlist(self, name: str, paths: list[Path], now: float) -> bool:
        with self._db:
            self._db.execute("DELETE FROM playlists WHERE name=?", (name,))
            key = self._db.execute("INSERT INTO playlists(name, created_at) VALUES(?,?)",
                                   (name, now)).lastrowid
            self._db.executemany(
                "INSERT INTO playlist_items(playlist_id, media_path, position) VALUES(?,?,?)",
                [(key, str(path), index) for index, path in enumerate(paths)])
        return True

    @safe(list)
    def playlists(self) -> list[tuple[str, int]]:
        return self._db.execute(
            "SELECT p.name, COUNT(i.id) FROM playlists p LEFT JOIN playlist_items i "
            "ON i.playlist_id=p.id GROUP BY p.id ORDER BY p.name COLLATE NOCASE").fetchall()

    @safe(list)
    def playlist_paths(self, name: str) -> list[Path]:
        return [Path(r[0]) for r in self._db.execute(
            "SELECT i.media_path FROM playlist_items i JOIN playlists p ON p.id=i.playlist_id "
            "WHERE p.name=? ORDER BY i.position", (name,))]

    @safe(None)
    def delete_playlist(self, name: str) -> None:
        with self._db:
            self._db.execute("DELETE FROM playlists WHERE name=?", (name,))
