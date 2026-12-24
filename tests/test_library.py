import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from desktop_app.library.database import Library
from desktop_app.library.tracker import WatchTracker
from desktop_app.pages.player_page import PlayerPage
from desktop_app.preferences import Preferences

app = QApplication.instance() or QApplication([])


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.media = self.folder / "vidéo ü.mp4"
        self.media.touch()


class LibraryTests(Base):
    def setUp(self):
        super().setUp()
        self.db = self.folder / "application.db"
        self.library = Library(self.db)
        self.addCleanup(lambda: self.library.close())

    def watch(self, position):
        tracker = WatchTracker(self.library)
        tracker.begin(self.media, 120)
        tracker.position = position
        tracker.tick()
        tracker.end()
        return tracker

    def test_history_survives_restart(self):
        self.watch(40)
        self.watch(50)
        self.library.close()
        self.library = Library(self.db)
        entry = self.library.media("VID")[0]
        self.assertEqual((entry.position, entry.watched), (50, 2))
        self.assertEqual(WatchTracker(self.library).resume_point(self.media, 120), 50)

    def test_no_resume_near_end_and_remove_history(self):
        tracker = self.watch(115)
        self.assertEqual(tracker.resume_point(self.media, 120), 0)
        self.library.set_favorite(self.media, True)
        self.library.remove_history(self.media)
        self.assertEqual(self.library.media(), [])
        self.assertEqual(len(self.library.media(favorites=True)), 1)

    def test_bookmarks(self):
        first = self.library.add_bookmark(self.media, 30, "b")
        self.library.add_bookmark(self.media, 10, "a")
        self.library.rename_bookmark(first, "renamed")
        self.assertEqual([m.title for m in self.library.bookmarks()], ["a", "renamed"])
        self.library.delete_bookmark(first)
        self.assertEqual(len(self.library.bookmarks()), 1)

    def test_playlists_and_relink(self):
        self.library.save_playlist("mix", [self.media, self.media], 1)
        self.library.save_playlist("mix", [self.media], 2)
        self.assertEqual(self.library.playlists(), [("mix", 1)])
        self.watch(20)
        self.assertTrue(self.library.relink(self.media, self.folder / "moved.mp4"))
        self.assertEqual(self.library.media()[0].path.name, "moved.mp4")

    def test_corrupt_database_does_not_raise(self):
        bad = self.folder / "bad.db"
        bad.write_bytes(b"not a database" * 100)
        with self.assertLogs("desktop_app.library.database"):
            library = Library(bad)
        self.assertFalse(library.available)
        self.assertEqual(library.media(), [])
        self.assertIsNone(library.add_bookmark(self.media, 1, "x"))

    def test_schema_version(self):
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
        db.close()


class PreferenceTests(Base):
    def test_persistence_and_duplicate_keys(self):
        path = self.folder / "p.ini"
        first = Preferences(path)
        first.set("volume", 35)
        first.set("subtitles_on", False)
        first.sync()
        second = Preferences(path)
        self.assertEqual((second.get("volume"), second.get("subtitles_on")), (35, False))
        with self.assertRaises(ValueError):
            second.set_shortcuts({"play": "K", "mute": "k"})


class PageStateTests(Base):
    def setUp(self):
        super().setUp()
        self.page = PlayerPage(state_file=self.folder / "last.m3u8")
        self.addCleanup(self.page.shutdown)

    def test_state_transitions(self):
        controller = mock.Mock(is_loaded=True, is_paused=False, duration=100.0, position=0.0)
        self.page.controller = controller
        self.page.current_file = self.media
        self.page._on_file_started()
        self.assertEqual(self.page._state, "Loading")
        self.page._start_at = 30.0
        self.page._on_file_loaded()
        self.assertEqual(self.page._state, "Playing")
        controller.seek.assert_called_once_with(30.0, False, True)
        self.page._on_paused(True)
        self.assertEqual(self.page._state, "Paused")
        self.page._on_position(42.0)
        self.page.tracker.flush()
        self.assertEqual(self.page.library.position(self.media), 42.0)
        self.page._on_file_ended()
        self.assertEqual(self.page.library.position(self.media), 0.0)


if __name__ == "__main__":
    unittest.main()
