"""Play generated media with the REAL libmpv and ffmpeg (not part of unit tests).

Run: python -m tests.native_check            (Windows: uses a real window)
     set VTC_HEADLESS=1 for no video/audio output.
"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication, QWidget

from desktop_app.player import mpv_controller
from desktop_app.player.mpv_runtime import load_mpv_module

V = "-f lavfi -i testsrc=d=3:s=640x360:r=25"
A = "-f lavfi -i sine=d=3"
CASES = {
    "h264_aac.mp4": f"{V} {A} -c:v libx264 -pix_fmt yuv420p -c:a aac",
    "h264_aac.mkv": f"{V} {A} -c:v libx264 -pix_fmt yuv420p -c:a aac",
    "hevc.mp4": f"{V} {A} -c:v libx265 -pix_fmt yuv420p -c:a aac",
    "vp9_opus.webm": f"{V} {A} -c:v libvpx-vp9 -c:a libopus",
    "av1.mkv": f"{V} -c:v libaom-av1 -cpu-used 8",
    "clip.mov": f"{V} {A} -c:v libx264 -pix_fmt yuv420p -c:a aac",
    "multi_audio.mkv": f"{V} {A} {A} -map 0 -map 1 -map 2 -c:v libx264 -c:a aac",
    "audio.mp3": A, "audio.flac": A, "audio.wav": A,
    "uhd_4k.mp4": "-f lavfi -i testsrc=d=3:s=3840x2160:r=30 -c:v libx264 -preset ultrafast",
    "long path é 日本 " + "x" * 150 + ".mp4": f"{V} -c:v libx264",
}


def main() -> int:
    app = QApplication(sys.argv)
    module = load_mpv_module()
    if os.environ.get("VTC_HEADLESS"):
        class Headless(module.MPV):
            def __init__(self, **options):
                options.pop("wid")
                options.update(vo="null", ao="null")
                super().__init__(**options)
        module = type("M", (), {"MPV": Headless, "MpvEventID": module.MpvEventID})
    window = QWidget()
    window.resize(640, 360)
    window.show()
    player = mpv_controller.LibMPVController(int(window.winId()), mpv_module=module)
    errors = []
    player.playback_error.connect(errors.append)

    def wait(condition, seconds=15.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if condition():
                return True
            time.sleep(0.005)
        return False

    def playing(target):
        """Ask libmpv itself, so a queued event from the last file cannot pass."""
        try:
            return Path(player.get_property("path")) == target.resolve() \
                and player.get_property("time-pos") > 0.3
        except TypeError:  # not available yet
            return False

    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        made = []
        for name, arguments in CASES.items():
            target = Path(folder) / name
            command = ["ffmpeg", "-y", "-loglevel", "error", *arguments.split(), str(target)]
            if subprocess.run(command, capture_output=True).returncode:
                print(f"UNTESTED  {name[:40]} (ffmpeg could not create it)")
                continue
            errors.clear()
            start = time.monotonic()
            player.open(target)
            ok = wait(lambda: errors or playing(target)) and not errors
            took = time.monotonic() - start
            failed += not ok
            made.append(target)
            print(f"{'PASS' if ok else 'FAIL'}      {name[:40]}  playing 0.3s of media after {took:.2f}s")

        corrupt = Path(folder) / "corrupt.mp4"
        corrupt.write_bytes(os.urandom(4096))
        errors.clear()
        player.open(corrupt)
        ok = wait(lambda: errors)
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}      corrupted file reports an error")

        threads = threading.active_count()
        for index in range(100):
            player.open(made[index % len(made)])
            app.processEvents()
        ok = wait(lambda: playing(made[99 % len(made)])) and threading.active_count() <= threads
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}      100 rapid file switches, threads stable")
        player.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
