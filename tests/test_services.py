import tempfile
import unittest
from pathlib import Path

from desktop_app.services.audio import AudioService
from desktop_app.services.base import load_settings, save_settings
from desktop_app.services.subtitles import SubtitleService


class Backend:
    def __init__(self):
        self.properties, self.commands = {}, []

    def set_property(self, name, value):
        self.properties[name] = value

    def get_property(self, name):
        return [{"name": "auto"}]

    def command(self, *args):
        self.commands.append(args)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.backend = Backend()

    def test_track_selection_is_remembered(self):
        subs = SubtitleService()
        subs.attach(self.backend)
        media = Path("a.mkv")
        subs.select(media, "aid", 2)
        subs.prepare(media)
        self.assertEqual(self.backend.properties["aid"], "auto")
        subs.restore(media)
        self.assertEqual(self.backend.properties["aid"], 2)

    def test_delay(self):
        audio = AudioService()
        audio.attach(self.backend)
        for _ in range(3):
            audio.shift(0.1)
        self.assertEqual(self.backend.properties["audio-delay"], 0.3)

    def test_equalizer(self):
        audio = AudioService()
        audio.attach(self.backend)
        audio.set_preset("Bass Boost")
        self.assertEqual(self.backend.properties["af"], "")  # still disabled
        audio.set("enabled", True)
        self.assertIn("equalizer=f=31:t=o:w=1:g=7", self.backend.properties["af"])
        audio.set_gain(0, 99)
        self.assertEqual((audio.state["gains"][0], audio.state["preset"]), (12, "Custom"))
        audio.reset_equalizer()
        self.assertEqual(self.backend.properties["af"], "")

    def test_settings_persistence_and_missing_device(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s.json"
            save_settings(path, {"audio": {"audio-device": "gone", "enabled": True}})
            audio = AudioService(load_settings(path)["audio"])
            audio.attach(self.backend)
            self.assertTrue(audio.state["enabled"])
            self.assertEqual(self.backend.properties["audio-device"], "auto")


if __name__ == "__main__":
    unittest.main()
