import tempfile
import unittest
from pathlib import Path

from desktop_app.playlist.service import PlaylistService


class PlaylistTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.files = [self.folder / f"{n} é ü.mp4" for n in "abc"]
        for file in self.files:
            file.touch()
        self.list = PlaylistService()
        self.a, self.b, self.c = self.list.add(self.files)

    def test_order_reorder_remove(self):
        self.list.select(0)
        self.list.reorder([0, 2, 1])
        self.assertIs(self.list.next(), self.c)
        self.list.remove([self.list.current_index])
        self.assertIs(self.list.next(), self.b)
        self.assertIsNone(self.list.next())

    def test_repeat_and_stop_after(self):
        self.list.select(2)
        self.assertIsNone(self.list.next(auto=True))
        self.list.repeat = "all"
        self.assertIs(self.list.next(auto=True), self.a)
        self.list.repeat = "one"
        self.assertIs(self.list.next(auto=True), self.a)
        self.list.stop_after_current = True
        self.assertIsNone(self.list.next(auto=True))

    def test_shuffle_visits_each_once(self):
        self.list.select(1)
        self.list.shuffle = True
        seen = [self.b, self.list.next(), self.list.next()]
        self.assertEqual(set(seen), {self.a, self.b, self.c})
        self.assertIsNone(self.list.next())

    def test_missing_files_are_skipped(self):
        self.list.select(0)
        self.files[1].unlink()
        self.assertTrue(self.b.missing)
        self.assertIs(self.list.next(), self.c)

    def test_m3u_round_trip_with_unicode(self):
        target = self.folder / "list.m3u8"
        self.list.save(target)
        other = PlaylistService()
        other.load(target)
        self.assertEqual([i.path for i in other.items], self.files)


if __name__ == "__main__":
    unittest.main()
