"""Editor regression tests using real clips made with FFmpeg."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from desktop_app.pages.editor_page import Clip
from desktop_app.runtime import find_tool
from desktop_app.services.export import Settings, build_command, kept_segments, probe
from desktop_app.services.ingest import MediaIngestion
from desktop_app.services.projects import load_slots, save_slot

app = QApplication.instance() or QApplication([])


@unittest.skipUnless(find_tool("ffmpeg") and find_tool("ffprobe"), "FFmpeg needed")
class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        cls.video = cls.folder / "a.mp4"
        subprocess.run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=d=6",
                        "-c:v", "libx264", str(cls.video)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_cut_and_keep(self):
        ranges = [(1, 2), (1.5, 3)]
        self.assertEqual(kept_segments(6, ranges, "cut"), [(0, 1), (3, 6)])
        self.assertEqual(kept_segments(6, ranges, "keep"), [(1, 3)])
        self.assertEqual(kept_segments(6, [], "keep"), [(0.0, 6)])  # nothing marked
        self.assertEqual(kept_segments(6, [(0, 6)], "cut"), [])

    def test_marker_state_restores(self):
        clip = Clip(probe(self.video))
        before = clip.state()
        clip.markers.append(2.0)
        clip.selected.append(True)
        self.assertEqual(clip.ranges[-1][0], 2.0)
        clip.restore(before)
        self.assertEqual((clip.markers, clip.selected), ([], [False]))

    def test_export_two_cuts_has_expected_duration(self):
        info, output = probe(self.video), self.folder / "out.mp4"
        segments = kept_segments(info.duration, [(1, 2), (3, 4)])
        command, total = build_command([(info, segments)], Settings(), output)
        subprocess.run(command, check=True, capture_output=True)
        self.assertAlmostEqual(total, 4, delta=0.1)
        self.assertAlmostEqual(probe(output).duration, 4, delta=0.2)

    def test_empty_export_is_rejected(self):
        with self.assertRaises(ValueError):
            build_command([(probe(self.video), [])], Settings(), self.folder / "x.mp4")

    def test_ingestion_keeps_order_and_reports_errors(self):
        service, loaded, failed = MediaIngestion(), [], []
        service.loaded.connect(lambda path, *_: loaded.append(path.name))
        service.failed.connect(lambda path, _: failed.append(path.name))
        second = self.folder / "b.mp4"
        second.write_bytes(self.video.read_bytes())
        service.add([self.video, self.folder / "missing.mp4", second])
        deadline = time.monotonic() + 20
        while service.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        service.shutdown()
        self.assertEqual((loaded, failed), (["a.mp4", "b.mp4"], ["missing.mp4"]))

    def test_project_slots(self):
        path = self.folder / "projects.json"
        save_slot(path, 1, {"clips": [{"path": "x"}]})
        self.assertEqual(load_slots(path)[1]["clips"][0]["path"], "x")
        save_slot(path, 1, None)
        self.assertIsNone(load_slots(path)[1])
