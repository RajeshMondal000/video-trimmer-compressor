import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtCore import QCoreApplication

from desktop_app.player import mpv_runtime
from desktop_app.player.mpv_controller import OBSERVED, LibMPVController, PlaybackError

app = QCoreApplication.instance() or QCoreApplication([])


class FakeMPV:
    def __init__(self, **options):
        self.options, self.observers, self.calls = options, {}, []
        self.track_list, self.pause, self.terminated = [], False, 0

    def register_event_callback(self, callback):
        self.callback = callback

    def observe_property(self, name, handler):
        self.observers[name] = handler

    def loadfile(self, path, mode):
        self.calls.append(("loadfile", path, mode))

    def command(self, *args):
        self.calls.append(args)

    def seek(self, *args):
        self.calls.append(("seek", *args))

    def terminate(self):
        self.terminated += 1


FAKE = SimpleNamespace(
    MPV=FakeMPV, MpvEventID=SimpleNamespace(START_FILE=6, END_FILE=7, FILE_LOADED=8))


def event(kind, reason=None):
    return SimpleNamespace(event_id=SimpleNamespace(value=kind),
                           data=SimpleNamespace(reason=reason, error=-13))


def from_thread(function, *args):
    thread = threading.Thread(target=function, args=args)
    thread.start()
    thread.join()


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.player = LibMPVController(1, mpv_module=FAKE)
        self.mpv = self.player._mpv
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.media = Path(folder.name) / "a.mp4"
        self.media.touch()

    def send(self, function, *args):
        from_thread(function, *args)
        app.processEvents()

    def test_observes_properties(self):
        self.assertEqual(set(self.mpv.observers), set(OBSERVED))

    def test_callbacks_are_delivered_on_main_thread(self):
        seen = []
        self.player.position_changed.connect(
            lambda v: seen.append((v, threading.current_thread())))
        from_thread(self.mpv.observers["time-pos"], "time-pos", 2.5)
        self.assertEqual(seen, [])
        app.processEvents()
        self.assertEqual(seen, [(2.5, threading.main_thread())])

    def test_tracks_signal_only_on_change(self):
        seen = []
        self.player.tracks_changed.connect(seen.append)
        self.mpv.track_list = [{"id": 1, "type": "audio"}]
        for _ in range(2):
            self.send(self.mpv.observers["track-list"], "track-list", None)
        self.assertEqual(len(seen), 1)

    def test_error_reported_but_stop_is_not(self):
        errors = []
        self.player.playback_error.connect(errors.append)
        self.send(self.mpv.callback, event(7, reason=2))
        self.send(self.mpv.callback, event(7, reason=4))
        self.assertEqual(len(errors), 1)

    def test_play_after_stop_reopens(self):
        self.player.open(self.media)
        self.player.stop()
        self.player.toggle_pause()
        self.assertEqual(sum(c[0] == "loadfile" for c in self.mpv.calls), 2)

    def test_play_at_end_restarts(self):
        self.player.open(self.media)
        self.send(self.mpv.callback, event(8))
        self.send(self.mpv.observers["eof-reached"], "eof-reached", True)
        self.player.toggle_pause()
        self.assertIn(("seek", 0.0, "absolute"), self.mpv.calls)

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            self.player.open("missing.mp4")

    def test_close_is_idempotent_and_ignores_late_events(self):
        seen = []
        self.player.file_loaded.connect(lambda: seen.append(1))
        from_thread(self.mpv.callback, event(8))
        self.player.close()
        self.player.close()
        app.processEvents()
        self.assertEqual((self.mpv.terminated, seen), (1, []))
        with self.assertRaises(PlaybackError):
            self.player.set_volume(5)


class RuntimeTests(unittest.TestCase):
    def test_mpv_home_is_added_to_path_once(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"MPV_HOME": folder, "PATH": ""}), \
                mock.patch.object(os, "add_dll_directory", create=True):
            (Path(folder) / "libmpv-2.dll").touch()
            mpv_runtime.configure_libmpv_runtime()
            mpv_runtime.configure_libmpv_runtime()
            self.assertEqual(os.environ["PATH"].count(str(Path(folder).resolve())), 1)


if __name__ == "__main__":
    unittest.main()
